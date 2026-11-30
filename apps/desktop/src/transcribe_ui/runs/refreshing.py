"""Following every run that is not final, once per `refresh_status` (architecture §3.7).

Each run is followed in Runpod (`runs/following.py`); whether its pod is gone and whether its
desktop deadline has passed are decided from Runpod data alone. Then its worker report is read
from R2. A run whose pod is gone ends, which needs the report (`finished` or `failed`): when R2
cannot be read, the run stays as it is (fail closed). A run past its deadline gets its pod
stopped, verified, and fails (`runs/ending.py`) even when R2 cannot be read, so an R2 outage or
missing R2 credentials never keep a billing pod alive; the R2 error is then raised after every
run was handled, and so is a deadline stop whose Runpod call failed (recorded as the run's
`stop_error`; the next refresh tries again). A Runpod lookup by id that fails leaves the run as
recorded, stopped at its deadline all the same, and is raised the same way, so it never keeps
the runs after it from their deadline. The Runpod lists are read once per refresh
(`runs/monitor.py`).
"""

from datetime import datetime

from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runpod.pods import PodsApi
from transcribe_ui.runs.cloud import LazyStore
from transcribe_ui.runs.constants import FINAL_RUN_STATUSES
from transcribe_ui.runs.deadline_stop import stop_past_deadline
from transcribe_ui.runs.ending import desktop_deadline, end_gone_pod_run
from transcribe_ui.runs.errors import runpod_call
from transcribe_ui.runs.following import Followed, follow_run
from transcribe_ui.runs.multi_queue import refresh_multi_queue
from transcribe_ui.runs.records import open_runs, read_payload, update_run
from transcribe_ui.runs.refreshed import Refreshed, read_report
from transcribe_ui.runs.settling import (
    Listed,
    deployed_pod_changes,
    live_pod_named,
    other_pod_changes,
    queue_pod,
    queue_waiting,
)
from transcribe_ui.runs.worker import stored_report
from transcribe_ui.state.store import LocalState

# Every open run after its refresh, oldest first.
type RunsRefreshed = list[Refreshed]


def refresh_runs(context: RequestContext, pods: PodsApi, store: LazyStore, listed: Listed | None) -> RunsRefreshed:
    """Follow every run that is not final, oldest first, by the lists read once; end or stop those whose time came.

    `listed` is None only when no run was open when the caller looked.

    Raises:
        DomainError: The Runpod lists could not be read (nothing was followed). A failed lookup
            by id, R2 failures and a failed deadline stop are returned in `Refreshed.failure`
            instead (the stop's error code also in `stop_error`).
    """
    before = open_runs(context.ports.state)
    if not before:
        return []
    if listed is None:
        listed = runpod_call(lambda: Listed.read(pods))
    refreshed = []
    for run in before:
        each = _refresh_run(context, pods, store, run.run_id, listed)
        _record(context.ports.state, each, context.ports.clock.now())
        refreshed.append(each)
    return refreshed


def _record(state: LocalState, refreshed: Refreshed, now: datetime) -> None:
    """Store what the refresh saw of the run: when, the deadline stop's error, the worker report if read.

    `list_runs` shows these after a restart; a report not read this time keeps the last one. The
    remaining time and finish of the last refresh are cleared: the refresh computes them again
    once the results are recorded (`runs/remaining.py`), and a refresh that fails before leaves
    them unknown rather than stale next to the new refresh time.
    """
    changes: dict[str, object] = {"refreshed_at": now, "stop_error": refreshed.stop_error}
    changes.update(remaining_estimate_s=None, estimated_finish_at=None)
    if refreshed.read:
        worker = refreshed.worker
        changes["worker"] = None if worker is None else stored_report(state, worker)
    update_run(state, refreshed.run_id, now, changes=changes)


def refresh_open_runs(context: RequestContext, pods: PodsApi, store: LazyStore, listed: Listed | None) -> RunsRefreshed:
    """Follow the open runs (`refresh_runs`); raise the first failure kept per run once every run was handled.

    Raises:
        DomainError: Runpod or R2 (or the R2 credentials) failed.
    """
    refreshed = refresh_runs(context, pods, store, listed)
    failures = [each.failure for each in refreshed if each.failure is not None]
    if failures:
        raise failures[0]
    return refreshed


def _refresh_run(context: RequestContext, pods: PodsApi, store: LazyStore, run_id: str, listed: Listed) -> Refreshed:
    state = context.ports.state
    if read_payload(state, run_id).multi_queue:
        return refresh_multi_queue(context, (pods, store, listed), run_id)
    followed = follow_run(state, pods, run_id, listed, context.ports.clock.now())
    if followed.failure is not None:
        return _not_followed(context, pods, followed)
    return _refresh_followed(context, pods, store, followed, listed)


def _refresh_followed(
    context: RequestContext, pods: PodsApi, store: LazyStore, followed: Followed, listed: Listed
) -> Refreshed:
    """Read the followed run's report; end it when its pod is gone, stop it past its deadline."""
    state = context.ports.state
    now = context.ports.clock.now()
    run_id = followed.run.run_id
    if followed.run.status in FINAL_RUN_STATUSES or followed.run.status == "launching":
        return Refreshed(run_id, None)
    past_deadline = now >= desktop_deadline(read_payload(state, run_id))
    worker, failure = read_report(store, run_id)
    read = failure is None
    if followed.gone and not _follow_other_pod(state, followed, listed, now):
        if read:
            failure = end_gone_pod_run(store, state, (run_id, worker), now)
        return Refreshed(run_id, worker, failure=failure, read=read)
    # Kept open (another pod under its name, or its queued pod) or still running: stopped at the
    # deadline all the same, which also cancels its queued pod again.
    if not past_deadline:
        return Refreshed(run_id, worker, failure=failure, read=read)
    stop_error, stop_failure = stop_past_deadline(context, pods, run_id, worker)
    return Refreshed(run_id, worker, stop_error, stop_failure or failure, read=read)


def _not_followed(context: RequestContext, pods: PodsApi, followed: Followed) -> Refreshed:
    """Return the refresh of a run whose lookup by id failed: as recorded, stopped past its deadline."""
    run_id = followed.run.run_id
    error = followed.failure
    payload = read_payload(context.ports.state, run_id)
    if context.ports.clock.now() < desktop_deadline(payload):
        return Refreshed(run_id, None, failure=error)
    stop_error, stop_failure = stop_past_deadline(context, pods, run_id, None)
    return Refreshed(run_id, None, stop_error, stop_failure or error)


def _follow_other_pod(state: LocalState, followed: Followed, listed: Listed, now: datetime) -> bool:
    """Keep a run whose pod is gone open while something of it may still bill; return whether it stays open.

    A run never becomes final while a pod carrying its name may still bill (a queued pod that
    deployed more than one, a stop cut short between pods): it follows such a pod until it too
    is gone, or stopped at the deadline. Nor while its queued pod names a pod that may still
    bill (one the pod list does not show yet: followed as not seen, so `KnownPod` settles it), or
    still waits (`QUEUED`, it may still deploy): the run then stays as it is, and a pod it
    deploys is adopted by its name. Following another pod drops the machine's facts recorded
    for the old one (`settling.other_pod_changes`, `pod_price_per_hour_usd` among them); the
    times and the cost's price (`price_per_hour_usd`) stay the first pod's
    (`runs/pricing_summary.py`).
    """
    run = followed.run
    gone = frozenset(() if run.pod_id is None else (run.pod_id,))
    other = live_pod_named(listed, run.pod_name, gone)
    if other is not None:
        update_run(state, run.run_id, now, "running", other_pod_changes(other))
        return True
    deployed = queue_pod(listed, run.queued_pod_id, gone)
    if deployed is not None:
        update_run(state, run.run_id, now, "running", deployed_pod_changes(deployed))
        return True
    return queue_waiting(listed, run.queued_pod_id)
