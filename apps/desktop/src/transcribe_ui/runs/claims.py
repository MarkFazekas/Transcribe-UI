"""A multi-queue run's claim and releases in R2, as the desktop reads and writes them (plans/secure-gpus.md §5a).

The claim (`runs/<run_id>/claim.json`) names the pod that owns the run; only a conditional put
creates it, so while it exists no other pod can claim. A release gives the run back: the
release report and log (`released-<pod_id>.json`, `.log`, conditional puts, never overwritten),
then `status.json` and `worker.log` deleted, then the claim deleted last, only while a read shows
it still names the released pod. Every step is idempotent, so a release cut short is run again
and continues where it stopped.

The desktop releases only a claimant it has verified gone (`KnownPod` rules: read `TERMINATED`,
or missing after it was seen or after its deploy settled). That is what makes its read-then-
delete of the claim safe: a gone pod writes nothing, so between the read and the delete nobody
can delete the claim and nobody can create a new one (a claim can only be created while none
exists). A live claimant could release itself in that gap (its own release is read-then-delete
too, `transcribe_worker.pipeline.claim`), after which another pod could claim, and the desktop's
delete would remove that new claim: two workers. So the desktop never releases a claimant that
may still run.
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from transcribe_contracts.claim_layout import (
    parse_released_key,
    released_log_key,
    released_prefix,
    released_report_key,
    run_claim_key,
)
from transcribe_contracts.claims import RunClaim, RunRelease
from transcribe_contracts.classes import RunStatus as WorkerStatus
from transcribe_contracts.constants import JSON_SUFFIX
from transcribe_contracts.errors import ContractError
from transcribe_contracts.layout import run_log_key, run_status_key
from transcribe_contracts.reading import read_run_claim, read_run_release
from transcribe_ui.runs.constants import (
    MIN_STATUS_SPAN_S,
    RELEASE_DIED,
    RELEASE_DIED_ERROR,
    RELEASE_LOG_CONTENT_TYPE,
    RELEASE_REPORT_CONTENT_TYPE,
)
from transcribe_ui.storage.r2 import ObjectStore

logger = logging.getLogger(__name__)

# The object keys of a run already listed, or None to list its release keys.
type Keys = Iterable[str] | None


@dataclass(frozen=True)
class ClaimRead:
    """The run's claim as read: the claim (None: there is none), or unreadable (invalid, another major, another run)."""

    claim: RunClaim | None
    readable: bool = True


def read_claim(store: ObjectStore, run_id: str) -> ClaimRead:
    """Return the run's claim as stored.

    Raises:
        StorageError: R2 could not be read.
    """
    key = run_claim_key(run_id)
    body = store.read(key)
    if body is None:
        return ClaimRead(None)
    try:
        return ClaimRead(read_run_claim(key, body))
    except ContractError as error:
        # The error's text quotes worker-written values: only its type is logged.
        logger.warning("Run %s: its claim cannot be read (%s)", run_id, type(error).__name__)
        return ClaimRead(None, readable=False)


def read_releases(store: ObjectStore, run_id: str, keys: Keys) -> tuple[RunRelease, ...]:
    """Return the run's release reports in claim order (`keys`: the run's object keys if listed already, else None).

    A report is kept only when its key's pod id, its claim's and its status's agree (the contract
    checks the last two, the reader the key); a malformed key or an unreadable report is skipped
    and logged. Claims follow one another (one exists only after the last was deleted), so the
    claim times order them; equal times fall back to the pod id.

    Raises:
        StorageError: R2 could not be read.
    """
    prefix = released_prefix(run_id)
    if keys is None:
        keys = [found.key for found in store.list_objects(prefix)]
    reports = [key for key in keys if key.startswith(prefix)]
    found = [_release(store, run_id, key) for key in reports]
    kept = [release for release in found if release is not None]
    return tuple(sorted(kept, key=claim_order))


def claim_order(release: RunRelease) -> tuple[datetime, str]:
    """Return the order of a release among the run's: its claim time, then its pod id."""
    return release.claim.claimed_at, release.claim.pod_id


def _release(store: ObjectStore, run_id: str, key: str) -> RunRelease | None:
    parts = parse_released_key(key)
    if parts is None or parts.run_id != run_id:
        logger.warning("Run %s: skipping the release object %r (not a release key of the run)", run_id, key)
        return None
    if parts.suffix != JSON_SUFFIX:
        return None  # a released log, kept by the collection
    body = store.read(key)
    if body is None:
        return None
    try:
        return read_run_release(key, body)
    except ContractError as error:
        logger.warning("Run %s: skipping the unreadable release report %r (%s)", run_id, key, type(error).__name__)
        return None


@dataclass(frozen=True)
class DeadClaimant:
    """A claimant the desktop verified gone, and what is known of it to build its release report."""

    claim: RunClaim
    # Its last `status.json` (None without one, or when the one there is another pod's).
    status: WorkerStatus | None
    # The run's name deadline (a built status's deadline).
    name_deadline: datetime


def release_dead_claimant(store: ObjectStore, dead: DeadClaimant, now: datetime) -> RunRelease:
    """Release the run for a claimant verified gone (`reason` `died`); return the report written (or kept).

    Only for a claimant verified gone (see the module docstring): the claim's read-then-delete
    is safe only then.

    Raises:
        StorageError: R2 failed; the release is continued at the next refresh (each step is idempotent).
    """
    claim = dead.claim
    run_id = claim.run_id
    report = RunRelease(claim=claim, reason=RELEASE_DIED, status=died_status(dead, now))
    report_key = released_report_key(run_id, claim.pod_id)
    store.write_new(report_key, report.model_dump_json().encode(), RELEASE_REPORT_CONTENT_TYPE)
    log = store.read(run_log_key(run_id))
    if log is not None:
        store.write_new(released_log_key(run_id, claim.pod_id), log, RELEASE_LOG_CONTENT_TYPE)
    # Without them the run looks queued and not started; the next claimant writes both anew.
    store.delete(run_status_key(run_id))
    store.delete(run_log_key(run_id))
    _delete_claim_of(store, claim)
    logger.info("Run %s: released for the gone claimant %s (%s)", run_id, claim.pod_id, RELEASE_DIED_ERROR)
    return report


def died_status(dead: DeadClaimant, now: datetime) -> WorkerStatus:
    """Return the `failed` status of a claimant that died before it was ready.

    Its last `status.json` marked failed with no current job, else one built from the claim (no jobs
    done); either way `updated_at` is the desktop's now, never before the start.
    """
    claim = dead.claim
    status = dead.status
    if status is not None and status.pod_id == claim.pod_id:
        fields = status.model_dump()
        fields.update(
            state="failed",
            error=RELEASE_DIED_ERROR,
            current=None,
            diagnostic=None,
            updated_at=max(now, status.started_at),
        )
        return WorkerStatus.model_validate(fields)
    started = claim.claimed_at
    return WorkerStatus(
        run_id=claim.run_id,
        pod_id=claim.pod_id,
        state="failed",
        started_at=started,
        updated_at=max(now, started),
        deadline_at=max(dead.name_deadline, started + timedelta(seconds=MIN_STATUS_SPAN_S)),
        done_jobs=0,
        total_jobs=0,
        error=RELEASE_DIED_ERROR,
    )


def _delete_claim_of(store: ObjectStore, claim: RunClaim) -> None:
    """Delete the claim only while a read shows it names this (gone) claimant; a missing one needs nothing.

    Raises:
        StorageError: R2 failed.
    """
    key = run_claim_key(claim.run_id)
    body = store.read(key)
    if body is None:
        return
    try:
        stored = read_run_claim(key, body)
    except ContractError:
        logger.warning("Run %s: its claim is unreadable; left in place", claim.run_id)
        return
    if stored.pod_id == claim.pod_id:
        store.delete(key)
    else:
        logger.warning(
            "Run %s: its claim names pod %s, not %s; left in place", claim.run_id, stored.pod_id, claim.pod_id
        )
