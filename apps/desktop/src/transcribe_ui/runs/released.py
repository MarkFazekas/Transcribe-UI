"""The releases a multi-queue run recorded (plans/secure-gpus.md §5a "The released GPUs and the GPU report").

The payload's `released` list is the single source of truth: one entry per release report
(`runs/<run_id>/released-<pod_id>.json`) the desktop listed, in claim order. Listings are merged
by pod id, never replace the list: a report listed once stays recorded even when a later listing
(a collection retried after its delete loop began) no longer shows it.
"""

import logging
from collections.abc import Iterable
from datetime import datetime

from transcribe_contracts.claims import RunRelease
from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.runs.claims import Keys, read_releases
from transcribe_ui.runs.cloud import LazyStore
from transcribe_ui.runs.constants import PER_POD_RESET
from transcribe_ui.runs.payloads import ReleasedRecord, RunPayload
from transcribe_ui.runs.records import read_payload, update_run
from transcribe_ui.state.store import LocalState
from transcribe_ui.storage.r2 import ObjectStore

logger = logging.getLogger(__name__)


def record_releases(state: LocalState, run_id: str, releases: Iterable[RunRelease], now: datetime) -> RunPayload:
    """Add the releases the run has not recorded yet (by pod id), keep the list in claim order; return the payload."""
    payload = read_payload(state, run_id)
    known = {entry.pod_id for entry in payload.released}
    new = [release for release in releases if release.claim.pod_id not in known]
    added = [released_record(payload, release) for release in new]
    # A GPU type learnt since (the queued pod's read naming the released pod) fills an earlier entry.
    kept = [_typed(payload, entry) for entry in payload.released]
    merged = tuple(sorted((*kept, *added), key=release_order))
    if merged == payload.released:
        return payload
    update_run(state, run_id, now, changes={"released": merged})
    return read_payload(state, run_id)


def _typed(payload: RunPayload, entry: ReleasedRecord) -> ReleasedRecord:
    if entry.gpu_type_id is not None:
        return entry
    gpu_type_id = payload.pod_gpu_type_id(entry.pod_id)
    return entry if gpu_type_id is None else entry.model_copy(update={"gpu_type_id": gpu_type_id})


def released_record(payload: RunPayload, release: RunRelease) -> ReleasedRecord:
    """Return how the run keeps a release: the pod, its GPU type (as created) and name (as the worker read it), why, its status."""
    claim = release.claim
    return ReleasedRecord(
        pod_id=claim.pod_id,
        gpu_type_id=payload.pod_gpu_type_id(claim.pod_id),
        gpu_name=claim.gpu_name,
        reason=release.reason,
        claimed_at=claim.claimed_at,
        status=release.status,
    )


def release_order(entry: ReleasedRecord) -> tuple[datetime, str]:
    """Return a release's place among the run's: its claim time, then its pod id (claims follow one another)."""
    return entry.claimed_at, entry.pod_id


def last_release(payload: RunPayload) -> ReleasedRecord | None:
    """Return the run's last release by claim time (None without one); never by a clock of the reader."""
    return max(payload.released, key=release_order, default=None)


def record_listed_keys(store: ObjectStore, state: LocalState, listed: tuple[str, Keys], now: datetime) -> RunPayload:
    """Record the release reports among the run's listed object keys (`listed`: the run id and its keys); return the payload.

    Raises:
        StorageError: R2 could not be read.
    """
    run_id, keys = listed
    return record_releases(state, run_id, read_releases(store, run_id, keys), now)


def record_listed(store: LazyStore, state: LocalState, run_id: str, now: datetime) -> DomainError | None:
    """List the run's release reports and record the new ones; return the R2 error that kept them from being read.

    Raises:
        CancelledError: The request was cancelled.
    """
    try:
        releases = read_releases(store.get(), run_id, None)
    except CancelledError:
        raise
    except DomainError as error:
        logger.warning("Run %s: its release reports could not be listed (%s)", run_id, error.code)
        return error
    record_releases(state, run_id, releases, now)
    return None


def unfollow(state: LocalState, run_id: str, now: datetime) -> None:
    """Make the run follow no pod and no claimant (after a release): it waits for its queued pods again."""
    claim = {"claimed_pod_id": None, "claimed_gpu": None, "claimed_at": None}
    changes = {**PER_POD_RESET, **claim, "pod_id": None, "worker": None}
    update_run(state, run_id, now, "queued", changes)
