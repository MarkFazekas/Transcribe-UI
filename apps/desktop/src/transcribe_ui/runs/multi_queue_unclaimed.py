"""Following a multi-queue run without a claim (plans/secure-gpus.md §5a): it waits, or ends once nothing is left.

No pod has passed its GPU self-test yet. The run follows a pod of it that may live (the one it
followed, a live one under its name, the pod a queued pod deployed that the list does not show
yet; a pod whose GPU failed is not followed), so it shows `starting`; else it waits (`queued`)
while a recorded queued pod may still deploy. It ends `failed` only once no queued pod of it may
deploy and no pod of it may still live (a failed one included: it may still bill): with the
failed GPUs recorded `worker_failed`, else as today (`pod_gone` after a pod, `queue_ended`
without one).
"""

from transcribe_ui.runs.constants import PER_POD_RESET
from transcribe_ui.runs.ending import end_changes, end_run
from transcribe_ui.runs.following import sighting
from transcribe_ui.runs.multi_queue_base import MultiQueueRefresh, undecided
from transcribe_ui.runs.payloads import RunPayload
from transcribe_ui.runs.queue_records import pod_may_live, run_pod_may_live, waiting
from transcribe_ui.runs.records import update_run
from transcribe_ui.runs.refreshed import Refreshed, read_report
from transcribe_ui.runs.settling import live_pod_named, other_pod_changes


def follow_unclaimed(refresh: MultiQueueRefresh, run_id: str) -> Refreshed:
    """Follow a run without a claim: a pod of it that may live, else its waiting queued pods; end it once nothing is left.

    Raises:
        DomainError: A Runpod read by id failed.
    """
    if _follow_any(refresh, run_id):
        return undecided(refresh, run_id)
    payload = refresh.payload(run_id)
    if waiting(payload.queued_pods):
        update_run(refresh.state, run_id, refresh.now(), "queued")
        return undecided(refresh, run_id)
    of_run = (refresh.name(run_id), frozenset[str]())
    if run_pod_may_live(payload, refresh.listed.pods, of_run, refresh.now()):
        return undecided(refresh, run_id)
    return _end_unclaimed(refresh, run_id)


def _follow_any(refresh: MultiQueueRefresh, run_id: str) -> bool:
    """Follow a pod of the run that may live and whose GPU did not fail; return whether one is followed.

    Raises:
        DomainError: A Runpod read by id failed.
    """
    now = refresh.now()
    payload = refresh.payload(run_id)
    failed = {entry.pod_id for entry in payload.failed_pods}
    followed = payload.pod_id
    if followed is not None:
        if followed not in failed and not refresh.follow(run_id).gone:
            return True
        failed.add(followed)
        update_run(refresh.state, run_id, now, "queued", {**PER_POD_RESET, "pod_id": None})
    other = live_pod_named(refresh.listed, refresh.name(run_id), frozenset(failed))
    if other is not None:
        changes = {**PER_POD_RESET, **other_pod_changes(other)}
        switched = refresh.payload(run_id).model_copy(update=changes)
        changes.update(sighting(switched, other, now))
        update_run(refresh.state, run_id, now, "running", changes)
        return True
    listed = refresh.listed.pods
    deployed = [entry for entry in payload.queued_pods if pod_may_live(entry, listed, failed, now)]
    if not deployed:
        return False
    first = deployed[0]
    changes = {**PER_POD_RESET, "pod_id": first.pod_id, "pod_deployed_at": first.deployed_at}
    update_run(refresh.state, run_id, now, "running", changes)
    return True


def _end_unclaimed(refresh: MultiQueueRefresh, run_id: str) -> Refreshed:
    """End a run with nothing of it left: `worker_failed` after failed GPUs, else as today."""
    worker, failure = read_report(refresh.store, run_id)
    if failure is not None:
        return undecided(refresh, run_id, failure)
    payload = refresh.payload(run_id)
    now = refresh.now()
    if payload.failed_pods:
        update_run(refresh.state, run_id, now, "failed", end_changes("worker_failed", worker, now))
        return Refreshed(run_id, worker, read=True)
    if worker is None and not _had_pod(payload):
        update_run(refresh.state, run_id, now, "failed", {"ended_at": now, "end_reason": "queue_ended"})
        return Refreshed(run_id, None, read=True)
    end_run(refresh.state, run_id, worker, now)
    return Refreshed(run_id, worker, read=True)


def _had_pod(payload: RunPayload) -> bool:
    """Return whether any pod of the run is known to have existed (else its queued pods ended without one).

    The run recorded a pod once (`pod_recorded_at` is never cleared), or a queued pod named one.
    """
    queued = [entry.pod_id for entry in payload.queued_pods if entry.pod_id is not None]
    return payload.pod_recorded_at is not None or bool(queued)
