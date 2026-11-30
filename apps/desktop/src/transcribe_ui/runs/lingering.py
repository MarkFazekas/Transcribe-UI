"""Whether a straggler still carries a final run's name in Runpod (collection waits for it).

A final run's own pod and queued pod were verified gone (or never existed), so an entry with the
run's name and another id is a straggler that may still write `runs/<run_id>/`. It counts while
it is live by the run-activity check's rules (`runs/pods.py`): a pod in any status but
`TERMINATED`, or a queued pod `queued_pod_active` keeps (a `DEPLOYED` one is judged by its pod,
looked up by id when the list does not show it, until its name deadline).

The run's own recorded ids are left out (its pod; its queued pod, or a multi-queue run's queued
pods that can no longer deploy: read ended, or deployed): this refresh may have stopped them
after the lists were read. A multi-queue run's queued pod that deployed counts by its pod instead
(`queue_records.pod_may_live`): live while listed live, or, while the list does not show it yet,
until its deploy settled. Collection is housekeeping: with no open run, lists that cannot be read
only put it off (logged), and a failed lookup counts as a straggler for that run; only open runs
make a Runpod failure fail `refresh_status`.
"""

import logging
from datetime import datetime
from functools import partial

from transcribe_ui.runpod.access import api_failure
from transcribe_ui.runpod.errors import RunpodApiError
from transcribe_ui.runpod.pods import PodsApi
from transcribe_ui.runs.cloud import CloudAccess
from transcribe_ui.runs.collect import StragglerCheck, collect_run_objects
from transcribe_ui.runs.errors import runpod_call
from transcribe_ui.runs.payloads import QueuedPodRecord, RunPayload
from transcribe_ui.runs.pods import queued_pod_active
from transcribe_ui.runs.queue_records import run_pod_may_live
from transcribe_ui.runs.records import has_uncollected, open_runs
from transcribe_ui.runs.settling import Listed, RefreshLists
from transcribe_ui.state.store import LocalState

logger = logging.getLogger(__name__)


def straggler_listed(name: str, payload: RunPayload, listed: Listed, pods: PodsApi, now: datetime) -> bool:
    """Return whether a live pod or queued pod other than the run's own carries its name.

    Raises:
        RunpodApiError: The lookup of a deployed queued pod's pod failed.
    """
    own = frozenset(() if payload.pod_id is None else (payload.pod_id,))
    # A live pod under its name, or a pod one of its queued pods deployed that may live.
    if run_pod_may_live(payload, listed.pods, (name, own), now):
        return True
    by_id = {pod.pod_id: pod for pod in listed.pods}
    queued = [entry for entry in listed.queued if entry.name == name]
    # A single run's queued pod was verified stopped by the run's end. Of a multi-queue run's, only
    # one that may still deploy counts here: not read ended and without a pod (one that deployed
    # counts by its pod, above); its end stops the rest best effort only.
    ended: set[str | None] = {entry.queued_pod_id for entry in payload.queued_pods if _done(entry)}
    if not payload.multi_queue:
        ended.add(payload.queued_pod_id)
    other_entries = [entry for entry in queued if entry.queued_pod_id not in ended]
    return any(queued_pod_active(entry, by_id, pods, now) for entry in other_entries)


def _done(entry: QueuedPodRecord) -> bool:
    """Return whether a recorded queued pod can no longer deploy: read ended, or it deployed its pod."""
    return entry.ended or entry.pod_id is not None


def read_lists(state: LocalState, pods: PodsApi) -> RefreshLists:
    """Read the Runpod lists once, when a run is open or a final run's objects wait for collection.

    Without lists nothing is collected this time. Collection is housekeeping: with no open run, a
    failed read is logged and marked (`failed`, so the leases do not read them again), and the
    refresh goes on without it.

    Raises:
        DomainError: The lists could not be read while a run is open (nothing was changed).
    """
    if open_runs(state):
        return RefreshLists(runpod_call(lambda: Listed.read(pods)))
    if not has_uncollected(state):
        return RefreshLists()
    try:
        return RefreshLists(Listed.read(pods))
    except RunpodApiError as error:
        failure = api_failure(error).code
    logger.warning("The Runpod lists could not be read (%s); run objects are collected later", failure)
    return RefreshLists(failed=True)


def straggler_check(listed: Listed, pods: PodsApi, now: datetime) -> StragglerCheck:
    """Return the check whether a live straggler carries a final run's name."""
    return partial(_straggler_listed, listed, pods, now)


def _straggler_listed(listed: Listed, pods: PodsApi, now: datetime, name: str, payload: RunPayload) -> bool:
    """Run the check; a failed lookup counts as a straggler (logged), so that run is collected later."""
    try:
        return straggler_listed(name, payload, listed, pods, now)
    except RunpodApiError as error:
        failure = api_failure(error).code
    logger.warning("A straggler lookup failed (%s); the run's objects are collected later", failure)
    return True


def collect_settled(state: LocalState, cloud: CloudAccess, listed: Listed | None, now: datetime) -> None:
    """Collect the objects of the final runs no live straggler carries the name of (nothing without lists).

    Without lists no final run waits for collection, or they could not be read (logged): either
    way nothing is collected this time.
    """
    if listed is None:
        return
    collect_run_objects(state, cloud.store, now, straggler_check(listed, cloud.pods, now))
