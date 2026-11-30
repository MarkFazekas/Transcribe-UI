"""The run's claim (plans/secure-gpus.md §5a "The worker").

A pod claims its run only once its engine started and passed its GPU self-test: first the lease
(a missing one means the run is over, so the pod writes nothing), then a conditional put of
`claim.json`. Only the pod the claim names works; the others end themselves
(`EXIT_CLAIM_LOST`) without writing to R2 or the backup folder. Before its claim a pod writes
nothing to the run's shared objects; a pod whose engine fails writes only its own
`failed-<pod_id>` report (`pipeline/pod_failure.py`).
"""

import logging
import re
from dataclasses import dataclass

from pydantic import ValidationError

from transcribe_contracts import claim_layout, layout
from transcribe_contracts.claims import RunClaim
from transcribe_contracts.constants import POD_ID_PATTERN, UNKNOWN_GPU_NAME
from transcribe_contracts.errors import ContractError
from transcribe_contracts.reading import read_run_claim
from transcribe_worker.pipeline.config import WorkerConfig
from transcribe_worker.pipeline.constants import (
    CLAIM_BUDGET_S,
    CLAIM_RETRY_INITIAL_S,
    CLAIM_RETRY_MAX_S,
    EXIT_CLAIM_LOST,
    EXIT_FAILED,
    JSON_CONTENT_TYPE,
    UNKNOWN_GPU_TEXT,
)
from transcribe_worker.pipeline.ports import WorkerPorts
from transcribe_worker.pipeline.storage import ObjectStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Claimed:
    """The claim's outcome: this pod's claim, or the exit code of a pod that must not work."""

    claim: RunClaim | None
    exit_code: int


def gpu_text(claim: RunClaim) -> str:
    """Return the claim's GPU for the log: its NVML name, or "an unknown GPU"."""
    return claim.gpu_name or UNKNOWN_GPU_TEXT


def has_usable_pod_id(config: WorkerConfig) -> bool:
    """Return whether the pod id can claim the run and name its keys (letters and digits only); logged when not."""
    if re.fullmatch(POD_ID_PATTERN, config.pod_id) is not None:
        return True
    logger.critical("run %s cannot be worked on: the pod id is not letters and digits only", config.run_id)
    return False


def claim_run(config: WorkerConfig, ports: WorkerPorts) -> Claimed:
    """Claim the run for this pod; retry with backoff while R2 fails, no attempt starting after `CLAIM_BUDGET_S`.

    The waits are cut to the budget, so the last attempt starts at its end at the latest; an
    attempt's R2 calls are bounded by the R2 client's own retries and timeouts, not by the budget.
    Returns this pod's claim, or an exit code: `EXIT_CLAIM_LOST` when the run is over or another
    pod owns it, `EXIT_FAILED` when no valid claim can be built or R2 stayed unreachable. Only a
    claim lets the run write to its shared objects.
    """
    try:
        claim = RunClaim(
            run_id=config.run_id,
            pod_id=config.pod_id,
            gpu=ports.gpu_name() or UNKNOWN_GPU_NAME,
            claimed_at=ports.now(),
        )
    except ValidationError:
        logger.critical("could not claim run %s: the pod id or the GPU name does not fit a claim", config.run_id)
        return Claimed(None, EXIT_FAILED)
    deadline = ports.monotonic() + CLAIM_BUDGET_S
    delay_s = CLAIM_RETRY_INITIAL_S
    while True:
        claimed = _attempt(ports.store, claim)
        if claimed is not None:
            return claimed
        remaining_s = deadline - ports.monotonic()
        if remaining_s <= 0:
            logger.critical("could not claim run %s: R2 is unreachable", config.run_id)
            return Claimed(None, EXIT_FAILED)
        ports.sleep(min(delay_s, remaining_s))
        delay_s = min(delay_s * 2, CLAIM_RETRY_MAX_S)


def _attempt(store: ObjectStore, claim: RunClaim) -> Claimed | None:
    """Read the lease, then put the claim; on 412 or an ambiguous answer read the claim back.

    Returns None to try again (R2 failed, or no claim was found after an ambiguous put).
    """
    run_id = claim.run_id
    try:
        lease = store.read(layout.run_lease_key(run_id))
    except Exception:
        logger.warning("could not read the lease of run %s; retrying", run_id, exc_info=True)
        return None
    if lease is None:
        logger.warning("run %s is over: this pod ends itself", run_id)
        return Claimed(None, EXIT_CLAIM_LOST)
    key = claim_layout.run_claim_key(run_id)
    try:
        created = store.write_new(key, claim.model_dump_json().encode(), JSON_CONTENT_TYPE)
    except Exception:
        # Ambiguous: the put may have landed (its answer lost); the claim read below decides.
        logger.warning("the claim of run %s got no clear answer; reading it", run_id, exc_info=True)
        created = False
    if created:
        logger.info("claimed run %s on %s", run_id, gpu_text(claim))
        return Claimed(claim, 0)
    return _read_back(store, claim)


def _read_back(store: ObjectStore, claim: RunClaim) -> Claimed | None:
    """Decide from the stored claim: this pod's means it owns the run, another pod's (or an unreadable one) that it lost."""
    run_id = claim.run_id
    key = claim_layout.run_claim_key(run_id)
    try:
        body = store.read(key)
    except Exception:
        logger.warning("could not read the claim of run %s; retrying", run_id, exc_info=True)
        return None
    if body is None:
        # An ambiguous put that did not land, or the run collected meanwhile: back to the lease.
        return None
    try:
        stored = read_run_claim(key, body)
    except ContractError as error:
        logger.warning("run %s has an unreadable claim (%s): this pod (%s) ends itself", run_id, error, gpu_text(claim))
        return Claimed(None, EXIT_CLAIM_LOST)
    if stored.pod_id == claim.pod_id:
        # A put whose first answer was lost, or this pod's container restarted.
        logger.info("run %s is already claimed by this pod, on %s", run_id, gpu_text(stored))
        return Claimed(stored, 0)
    logger.warning(
        "run %s is claimed by pod %s (%s) since %s; this pod (%s) ends itself",
        run_id,
        stored.pod_id,
        gpu_text(stored),
        stored.claimed_at.isoformat(),
        gpu_text(claim),
    )
    return Claimed(None, EXIT_CLAIM_LOST)
