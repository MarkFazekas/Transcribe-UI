"""The queued pods a multi-queue run recorded (plans/secure-gpus.md §5a), brought up to date with Runpod's reads.

A multi-queue run keeps every queued pod of it in `queued_pods` (the launch records each `202`;
a lookup by the run's name adopts the ones whose answer was lost). Each read updates an entry:
its status, the pod it deployed (`podId`, `resolvedAt`) and whether it can still deploy. A queued
pod Runpod no longer knows (404) can still have deployed a pod not listed yet until its queue's
`expiresAt` (or an acknowledged cancel) plus `DEPLOY_SETTLE_S` (`stopping.queue_settled_from`);
after that it has ended. The list of every refresh is read once; an entry the list does not show
is read by id.
"""

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import NamedTuple

from transcribe_ui.runpod.pods import PodsApi
from transcribe_ui.runpod.wire import Pod, QueuedPod
from transcribe_ui.runs.constants import IGNORED_QUEUED_POD_STATUSES
from transcribe_ui.runs.errors import runpod_call
from transcribe_ui.runs.payloads import QueuedPodRecord, RunPayload
from transcribe_ui.runs.records import read_payload, update_run
from transcribe_ui.runs.stopping import KnownPod, queue_settled_from
from transcribe_ui.state.store import LocalState

# The queued pods of a run as recorded.
type Records = tuple[QueuedPodRecord, ...]


def read_entry(entry: QueuedPodRecord, found: QueuedPod) -> QueuedPodRecord:
    """Return the entry as this read shows it: its status, the pod it deployed, whether it ended without one."""
    pod_id = found.pod_id
    ended = pod_id is None and found.status in IGNORED_QUEUED_POD_STATUSES
    changes: dict[str, object] = {"status": found.status, "ended": entry.ended or ended}
    if pod_id is not None:
        deployed_at = found.resolved_at or entry.deployed_at
        changes.update({"pod_id": pod_id, "deployed_at": deployed_at})
    return entry.model_copy(update=changes)


def merged_by_name(records: Records, listed: Iterable[QueuedPod], name: str) -> Records:
    """Return the records with every listed queued pod under the run's name added (adopted: its GPU unknown).

    A queued pod whose create answer was lost (or a crash took it) still carries the run's name.
    The recorded ones keep their order (the plan's); the adopted ones follow in list order.
    """
    known = {entry.queued_pod_id for entry in records}
    named = [found for found in listed if found.name == name]
    unknown = [found for found in named if found.queued_pod_id not in known]
    adopted = [_adopted(found) for found in unknown]
    return (*records, *adopted)


def _adopted(found: QueuedPod) -> QueuedPodRecord:
    return read_entry(QueuedPodRecord(queued_pod_id=found.queued_pod_id), found)


def refreshed_records(pods: PodsApi, payload: RunPayload, listed: Iterable[QueuedPod], now: datetime) -> Records:
    """Return the run's queued pods as the list (or, for one it does not show, a read by id) shows them now.

    An entry that ended is not read again.

    Raises:
        DomainError: A read by id failed (`cloud_unreachable` or a key error).
    """
    by_id = {found.queued_pod_id: found for found in listed}
    reads = [(entry, by_id.get(entry.queued_pod_id)) for entry in payload.queued_pods]
    refreshed = [_refreshed(pods, payload, read, now) for read in reads]
    return tuple(refreshed)


def _refreshed(
    pods: PodsApi,
    payload: RunPayload,
    read: tuple[QueuedPodRecord, QueuedPod | None],
    now: datetime,
) -> QueuedPodRecord:
    entry, listed = read
    if entry.ended or entry.pod_id is not None:
        return entry if listed is None else read_entry(entry, listed)
    queued_pod_id = entry.queued_pod_id
    found = listed or runpod_call(lambda: pods.get_queued_pod(queued_pod_id))
    if found is not None:
        return read_entry(entry, found)
    settled_from = queue_settled_from(payload.queue_expires_at, entry.cancel_acknowledged_at)
    if settled_from is not None and now >= settled_from:
        # Gone, and a pod it deployed before would be listed by now (the caller looks by the run's name).
        return entry.model_copy(update={"ended": True})
    return entry


def waiting(records: Iterable[QueuedPodRecord]) -> tuple[QueuedPodRecord, ...]:
    """Return the entries that may still deploy: not ended and without a pod (a status this version does not know included)."""
    open_entries = [entry for entry in records if not entry.ended]
    return tuple(entry for entry in open_entries if entry.pod_id is None)


def with_pods_seen(records: Records, listed: Iterable[str]) -> Records:
    """Return the records with each deployed pod the pod list shows (`listed`: its ids) marked seen."""
    shown = set(listed)
    return tuple(_seen(entry, shown) for entry in records)


def _seen(entry: QueuedPodRecord, shown: set[str]) -> QueuedPodRecord:
    if entry.pod_seen or entry.pod_id not in shown:
        return entry
    return entry.model_copy(update={"pod_seen": True})


def known_pod(entry: QueuedPodRecord) -> KnownPod | None:
    """Return the pod the queued pod deployed, as far as it was seen (None before it deployed one)."""
    if entry.pod_id is None:
        return None
    return KnownPod(entry.pod_id, seen=entry.pod_seen, deployed_at=entry.deployed_at)


def with_entry(records: Records, updated: QueuedPodRecord) -> Records:
    """Return the records with this entry replaced (by its queued-pod id)."""
    replaced = updated.queued_pod_id
    return tuple(updated if entry.queued_pod_id == replaced else entry for entry in records)


def is_run_pod(pods: PodsApi, payload: RunPayload, listed: Iterable[Pod], name: str, pod_id: str) -> bool:
    """Return whether a claim's pod is one of the run's (only such a claimant is followed).

    Followed as its claimant before, a recorded queued pod's, listed under the run's name, or read
    by id with the run's name.

    Raises:
        DomainError: The read by id failed.
    """
    queued = {entry.pod_id for entry in payload.queued_pods}
    queued.add(payload.claimed_pod_id)
    if pod_id in queued:
        return True
    named = {pod.pod_id for pod in listed if pod.name == name}
    if pod_id in named:
        return True
    found = runpod_call(lambda: pods.get_pod(pod_id))
    return found is not None and found.name == name


class QueuedMade(NamedTuple):
    """A queued pod round 2 made (`202`), and the GPU type its create asked for."""

    sent: QueuedPod
    gpu_type_id: str


def record_queued(
    state: LocalState,
    answered: tuple[str, datetime],
    made: QueuedMade,
    recorded: Mapping[str, object],
) -> None:
    """Record a queued pod round 2 made with its GPU, in one write with its step (`recorded`); the run is `queued`.

    The first one is also the run's `queued_pod_id`. A queued pod that names a pod at once (it
    deployed) gives the run that pod to follow, unless it follows one already.
    """
    run_id, now = answered
    sent = made.sent
    payload = read_payload(state, run_id)
    entry = QueuedPodRecord(
        queued_pod_id=sent.queued_pod_id,
        gpu_type_id=made.gpu_type_id,
        pod_id=sent.pod_id,
        deployed_at=sent.resolved_at,
        status=sent.status,
    )
    changes: dict[str, object] = {**recorded, "queued_pods": (*payload.queued_pods, entry)}
    if payload.queued_pod_id is None:
        changes["queued_pod_id"] = sent.queued_pod_id
    if payload.pod_id is None and sent.pod_id is not None:
        changes.update({"pod_id": sent.pod_id, "pod_deployed_at": sent.resolved_at})
    update_run(state, run_id, now, "queued", changes)
