"""The run's claim and its release (plans/secure-gpus.md §5a "The worker", "The release").

Every pod of a run claims it before it writes anything: first the lease (a missing one means
the run is over, so the pod writes nothing), then a conditional put of `claim.json`. Only the
pod the claim names works; the others end themselves (`EXIT_CLAIM_LOST`) without writing to
R2 or the backup folder. A claimant of a multi-queue run that fails on its GPU before it is
ready gives the run back (the release), so another queued pod can claim it.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from transcribe_contracts import claim_layout, layout
from transcribe_contracts.claims import RunClaim, RunRelease
from transcribe_contracts.constants import JSON_SUFFIX, UNKNOWN_GPU_NAME
from transcribe_contracts.errors import ContractError
from transcribe_contracts.reading import read_run_claim, read_run_release
from transcribe_worker.pipeline.config import WorkerConfig
from transcribe_worker.pipeline.constants import (
    CLAIM_BUDGET_S,
    CLAIM_RETRY_INITIAL_S,
    CLAIM_RETRY_MAX_S,
    EXIT_CLAIM_LOST,
    EXIT_FAILED,
    JSON_CONTENT_TYPE,
    LOG_CONTENT_TYPE,
    RELEASE_ATTEMPTS,
    RELEASE_RETRY_S,
    UNKNOWN_GPU_TEXT,
)
from transcribe_worker.pipeline.ports import WorkerPorts
from transcribe_worker.pipeline.storage import ObjectStore

logger = logging.getLogger(__name__)

# Waits the given number of seconds.
type Sleep = Callable[[float], None]


@dataclass(frozen=True)
class Claimed:
    """The claim's outcome: this pod's claim, or the exit code of a pod that must not work."""

    claim: RunClaim | None
    exit_code: int


def gpu_text(claim: RunClaim) -> str:
    """Return the claim's GPU for the log: its NVML name, or "an unknown GPU"."""
    return claim.gpu_name or UNKNOWN_GPU_TEXT


def claim_run(config: WorkerConfig, ports: WorkerPorts) -> Claimed:
    """Claim the run for this pod; retry with backoff while R2 fails, no attempt starting after `CLAIM_BUDGET_S`.

    The waits are cut to the budget, so the last attempt starts at its end at the latest; an
    attempt's R2 calls are bounded by the R2 client's own retries and timeouts, not by the budget.
    Returns this pod's claim, or an exit code: `EXIT_CLAIM_LOST` when the run is over or another
    pod owns it, `EXIT_FAILED` when the pod id cannot claim or R2 stayed unreachable. Only a
    claim lets the run write anything.
    """
    try:
        claim = RunClaim(
            run_id=config.run_id,
            pod_id=config.pod_id,
            gpu=ports.gpu_name() or UNKNOWN_GPU_NAME,
            claimed_at=ports.now(),
        )
    except ValidationError:
        logger.critical("could not claim run %s: the pod id is not letters and digits only", config.run_id)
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

    Returns None to try again (R2 failed, or the claim was just deleted).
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
        # Just released, or the run collected: back to the lease.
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


def log_releases(store: ObjectStore, run_id: str) -> None:
    """Log one line per earlier release of the run, in claim order, so this pod's log tells the whole story."""
    try:
        keys = store.list_keys(claim_layout.released_prefix(run_id))
        releases = [_release(store, key) for key in keys if _is_report(key)]
    except Exception:
        logger.warning("could not list the earlier releases of run %s", run_id, exc_info=True)
        return
    readable = [release for release in releases if release is not None]
    for release in sorted(readable, key=_claim_order):
        claim = release.claim
        logger.info("run %s was released by pod %s on %s: %s", run_id, claim.pod_id, gpu_text(claim), release.reason)


def _claim_order(release: RunRelease) -> tuple[datetime, str]:
    """Claims follow one another (each exists only after the last was deleted); equal times fall back to the pod id."""
    return release.claim.claimed_at, release.claim.pod_id


def _is_report(key: str) -> bool:
    parts = claim_layout.parse_released_key(key)
    return parts is not None and parts.suffix == JSON_SUFFIX


def _release(store: ObjectStore, key: str) -> RunRelease | None:
    body = store.read(key)
    if body is None:
        return None
    try:
        return read_run_release(key, body)
    except ContractError:
        logger.warning("skipping the unreadable release report %s", key)
        return None


def release_run(store: ObjectStore, report: RunRelease, log_file: Path, sleep: Sleep) -> bool:
    """Give the run back: the report and log, `status.json` and `worker.log` deleted, this pod's claim deleted last.

    Every step is idempotent (the copies are conditional puts; deleting a missing object does
    nothing), so an attempt cut short is continued by the next one. Returns whether it completed.
    """
    for attempt in range(1, RELEASE_ATTEMPTS + 1):
        try:
            _release_steps(store, report, log_file)
        except Exception:
            logger.warning("release attempt %d of %d failed", attempt, RELEASE_ATTEMPTS, exc_info=True)
        else:
            return True
        if attempt < RELEASE_ATTEMPTS:
            sleep(RELEASE_RETRY_S)
    return False


def _release_steps(store: ObjectStore, report: RunRelease, log_file: Path) -> None:
    claim = report.claim
    run_id = claim.run_id
    report_key = claim_layout.released_report_key(run_id, claim.pod_id)
    store.write_new(report_key, report.model_dump_json().encode(), JSON_CONTENT_TYPE)
    if log_file.exists():
        log_key = claim_layout.released_log_key(run_id, claim.pod_id)
        store.write_new(log_key, log_file.read_bytes(), LOG_CONTENT_TYPE)
    # Without them the run looks queued and not started; the next claimant writes both anew.
    store.delete(layout.run_status_key(run_id))
    store.delete(layout.run_log_key(run_id))
    _delete_own_claim(store, claim)


def _delete_own_claim(store: ObjectStore, claim: RunClaim) -> None:
    """Delete the claim only while it names this pod (it can only be created, so nobody else wrote it).

    A read, then a delete: R2's `DeleteObject` honours no `If-Match` (its conditional headers
    cover puts and copies only), so the delete cannot be made conditional. Between the two, only
    another releaser could delete this pod's claim and let a new pod claim the run; the desktop
    therefore releases only a claimant verified gone, which can no longer reach this point.
    """
    key = claim_layout.run_claim_key(claim.run_id)
    body = store.read(key)
    if body is None:
        return
    try:
        stored = read_run_claim(key, body)
    except ContractError:
        logger.warning("the claim of run %s is unreadable; left in place", claim.run_id)
        return
    if stored.pod_id == claim.pod_id:
        store.delete(key)
    else:
        logger.warning("the claim of run %s names pod %s, not this pod; left in place", claim.run_id, stored.pod_id)
