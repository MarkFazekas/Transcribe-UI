"""Following a multi-queue run without a claim (plans/secure-gpus.md §5a "No claim").

No pod owns the run (none has claimed yet, or the last claimant released it). The run follows any
pod of it that may live (the one it followed, a live one under its name, the pod a queued pod
deployed and the list does not show yet), but is never ended by that pod being gone while a
recorded queued pod still waits or another pod of it may live: it follows that one instead, or
goes back to `queued`. Only when nothing of it is left does it end: after a release `failed`
(`worker_failed`, not `queue_ended`, also when its queued pods then expire) with the last
release's status (by claim time) as its worker's report; else as today.
"""

from transcribe_ui.runs.constants import PER_POD_RESET
from transcribe_ui.runs.ending import end_changes, end_run
from transcribe_ui.runs.following import sighting
from transcribe_ui.runs.handoff_base import HandoffRefresh, undecided
from transcribe_ui.runs.payloads import RunPayload
from transcribe_ui.runs.queue_records import pod_may_live, run_pod_may_live, waiting
from transcribe_ui.runs.records import update_run
from transcribe_ui.runs.refreshed import Refreshed, read_report
from transcribe_ui.runs.released import last_release, unfollow
from transcribe_ui.runs.settling import live_pod_named, other_pod_changes
from transcribe_ui.runs.worker import WorkerReport


def follow_unclaimed(refresh: HandoffRefresh, run_id: str) -> Refreshed:
    """Follow a run without a claim: any pod of it, else its waiting queued pods; end it once nothing is left.

    Raises:
        DomainError: A Runpod read by id failed.
    """
    if refresh.payload(run_id).claimed_pod_id is not None:
        # The claim was released (by its worker) since the last refresh.
        failure = refresh.record_releases(run_id)
        if failure is not None:
            return undecided(refresh, run_id, failure)
        unfollow(refresh.state, run_id, refresh.now())
    if _follow_any(refresh, run_id):
        return undecided(refresh, run_id)
    payload = refresh.payload(run_id)
    if waiting(payload.queued_pods):
        update_run(refresh.state, run_id, refresh.now(), "queued")
        return undecided(refresh, run_id)
    # A released pod is never followed, but while it may live (test mode keeps it, or its
    # terminate failed) the run stays open: it may still bill. Its deadline stops it.
    of_run = (refresh.name(run_id), frozenset[str]())
    if run_pod_may_live(payload, refresh.listed.pods, of_run, refresh.now()):
        return undecided(refresh, run_id)
    return _end_unclaimed(refresh, run_id)


def _follow_any(refresh: HandoffRefresh, run_id: str) -> bool:
    """Follow a pod of the run that may live; return whether one is followed. A released pod is never followed again.

    Raises:
        DomainError: A Runpod read by id failed.
    """
    now = refresh.now()
    payload = refresh.payload(run_id)
    gone = {entry.pod_id for entry in payload.released}
    followed = payload.pod_id
    if followed is not None:
        if followed not in gone and not _gone(refresh, run_id):
            return True
        gone.add(followed)
        update_run(refresh.state, run_id, now, "queued", {**PER_POD_RESET, "pod_id": None})
    other = live_pod_named(refresh.listed, refresh.name(run_id), frozenset(gone))
    if other is not None:
        changes = {**PER_POD_RESET, **other_pod_changes(other)}
        switched = refresh.payload(run_id).model_copy(update=changes)
        changes.update(sighting(switched, other, now))
        update_run(refresh.state, run_id, now, "running", changes)
        return True
    listed = refresh.listed.pods
    deployed = [entry for entry in payload.queued_pods if pod_may_live(entry, listed, gone, now)]
    if not deployed:
        return False
    first = deployed[0]
    changes = {**PER_POD_RESET, "pod_id": first.pod_id, "pod_deployed_at": first.deployed_at}
    update_run(refresh.state, run_id, now, "running", changes)
    return True


def _gone(refresh: HandoffRefresh, run_id: str) -> bool:
    """Read the followed pod (recording the sighting); return whether it is gone."""
    return refresh.follow(run_id).gone


def _end_unclaimed(refresh: HandoffRefresh, run_id: str) -> Refreshed:
    """End a run with nothing of it left: after a release `failed` with the last release's report, else as today."""
    worker, failure = read_report(refresh.store, run_id)
    if failure is None:
        failure = refresh.record_releases(run_id)
    if failure is not None:
        return undecided(refresh, run_id, failure)
    payload = refresh.payload(run_id)
    now = refresh.now()
    last = last_release(payload)
    if last is not None:
        report = WorkerReport(last.status)
        update_run(refresh.state, run_id, now, "failed", end_changes("worker_failed", report, now))
        return Refreshed(run_id, report, read=True)
    if worker is None and not _had_pod(payload):
        update_run(refresh.state, run_id, now, "failed", {"ended_at": now, "end_reason": "queue_ended"})
        return Refreshed(run_id, None, read=True)
    end_run(refresh.state, run_id, worker, now)
    return Refreshed(run_id, worker, read=True)


def _had_pod(payload: RunPayload) -> bool:
    """Return whether any pod of the run is known to have existed (else its queued pods ended without one).

    The run recorded a pod once (`pod_recorded_at` is never cleared), a queued pod named one, or a loser was seen.
    """
    queued = [entry.pod_id for entry in payload.queued_pods if entry.pod_id is not None]
    return payload.pod_recorded_at is not None or bool(queued) or bool(payload.losers)
