"""Stopping the rest of a multi-queue run (plans/secure-gpus.md §5a "Stopping the rest", A39 (d), (e)).

When the run is stopped (`cancel_worker`, the deadline) or ends after its claimant, everything of
the run but the pod kept is stopped, verified: each recorded queued pod is cancelled (`cancel_losing_queue`), the pod it
deployed terminated unless it is the claimant, and every other live pod under the run's name
terminated (`stopping.stop_named_pods`). Only the run's own: its recorded queued pods and the pods
carrying its name (which holds the run id); never another pod or queued pod of the account.
Nothing is re-pointed: the run follows its claimant only. Every stop is logged and recorded on
the run's entry; every one is tried and the first error raised afterwards.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.api.ports import Clock
from transcribe_ui.runpod.pods import PodsApi
from transcribe_ui.runs.constants import QUEUED_POD_KIND
from transcribe_ui.runs.errors import StopUnverifiedError, runpod_call
from transcribe_ui.runs.payloads import QueuedPodRecord
from transcribe_ui.runs.queue_records import known_pod, merged_by_name, read_entry, vanished_entry, with_entry
from transcribe_ui.runs.records import read_payload, read_run, update_run
from transcribe_ui.runs.stopping import PodIds, stop_named_pods, stop_pod
from transcribe_ui.state.store import LocalState

logger = logging.getLogger(__name__)

# Told a queued pod's entry as a stop left it (to record it on the run).
type OnUpdate = Callable[[QueuedPodRecord], None]
# The pod never to stop (the claimant), or None.
type Keep = str | None


@dataclass(frozen=True)
class LosingQueue:
    """A queued pod of a multi-queue run to stop, the pod never to stop (the claimant), and the run's queue end."""

    entry: QueuedPodRecord
    keep: str | None
    expires_at: datetime


def cancel_losing_queue(pods: PodsApi, losing: LosingQueue, clock: Clock, on_update: OnUpdate) -> QueuedPodRecord:
    """Cancel a queued pod that lost (verified) and terminate the pod it deployed, unless that is the claimant.

    Unlike `halting.cancel_waiting_queue` it never re-points the run. Returns the entry as it ended
    (`ended`, or the claimant's queued pod kept). A queued pod gone after the cancel counts as
    ended once a pod it deployed before would be listed (`queue_settled_from`); such a pod carries
    the run's name and is stopped by name. `on_update` is told the entry with the cancel's
    acknowledgement first.

    Raises:
        StopUnverifiedError: It still waits, reads deployed without its pod, is gone too early,
            or the stop of its pod does not show.
        DomainError: A Runpod call failed.
    """
    entry = losing.entry
    if entry.pod_id is None:
        entry = _cancel_losing(pods, losing, clock, on_update)
    deployed = known_pod(entry)
    if deployed is None or deployed.pod_id == losing.keep:
        return entry
    stop_pod(pods, deployed, clock, None)
    return entry.model_copy(update={"ended": True})


def _cancel_losing(pods: PodsApi, losing: LosingQueue, clock: Clock, on_update: OnUpdate) -> QueuedPodRecord:
    entry = losing.entry
    queued_pod_id = entry.queued_pod_id
    acknowledged = runpod_call(lambda: pods.cancel_queued(queued_pod_id))
    if acknowledged and entry.cancel_acknowledged_at is None:
        entry = entry.model_copy(update={"cancel_acknowledged_at": clock.now()})
        on_update(entry)
    found = runpod_call(lambda: pods.get_queued_pod(queued_pod_id))
    if found is None:
        entry = vanished_entry(entry, losing.expires_at, clock.now())
        if entry.ended:
            return entry
        on_update(entry)
        raise StopUnverifiedError(QUEUED_POD_KIND, queued_pod_id)
    entry = read_entry(entry, found)
    if entry.pod_id is None and not entry.ended:
        raise StopUnverifiedError(QUEUED_POD_KIND, queued_pod_id)  # QUEUED, or DEPLOYED without its pod
    return entry


def stop_rest(state: LocalState, pods: PodsApi, run_id: str, clock: Clock, keep: Keep) -> PodIds:
    """Stop everything of a multi-queue run but `keep` (its claimant), verified; return the pods terminated by name.

    Raises:
        StopUnverifiedError: A stop was sent but does not show yet.
        DomainError: A Runpod call failed.
    """
    name = read_run(state, run_id).pod_name
    errors = _adopt_named_queues(state, pods, run_id, clock)
    errors.extend(_cancel_queues(state, pods, run_id, clock, keep))
    skip = frozenset(() if keep is None else (keep,))
    stopped: PodIds = ()
    try:
        stopped = stop_named_pods(pods, name, skip, clock, None)
    except CancelledError:
        raise
    except DomainError as error:
        errors.append(error)
    for pod_id in stopped:
        logger.info("Run %s: terminated its other pod %s", run_id, pod_id)
    if errors:
        raise errors[0]
    return stopped


def stop_leftovers(state: LocalState, pods: PodsApi, run_id: str, clock: Clock, keep: Keep) -> None:
    """Stop what is left of a run as it ends after its claimant (best effort, logged): its other queued pods and pods.

    The claimant's own cancel normally did it; what this misses stays a straggler of the ended run.
    """
    try:
        stop_rest(state, pods, run_id, clock, keep)
    except CancelledError:
        raise
    except DomainError as error:
        logger.info("Run %s: what is left of it is not stopped yet (%s); a straggler now", run_id, error.code)


def _adopt_named_queues(state: LocalState, pods: PodsApi, run_id: str, clock: Clock) -> list[DomainError]:
    """Record every queued pod listed under the run's name (one whose create answer was lost), so it is stopped too.

    Returns the error that kept the list from being read (the recorded ones are stopped anyway).
    """
    try:
        listed = runpod_call(pods.list_queued_pods)
    except CancelledError:
        raise
    except DomainError as error:
        return [error]
    payload = read_payload(state, run_id)
    records = merged_by_name(payload.queued_pods, listed, read_run(state, run_id).pod_name)
    if records != payload.queued_pods:
        update_run(state, run_id, clock.now(), changes={"queued_pods": records})
    return []


def _cancel_queues(state: LocalState, pods: PodsApi, run_id: str, clock: Clock, keep: Keep) -> list[DomainError]:
    """Cancel every recorded queued pod not ended but the claimant's; return the errors of those not verified."""
    payload = read_payload(state, run_id)
    on_update = partial(_record_entry, state, run_id, clock)
    errors: list[DomainError] = []
    for entry in payload.queued_pods:
        claimants = keep is not None and entry.pod_id == keep
        if entry.ended or claimants:
            continue
        losing = LosingQueue(entry, keep, payload.queue_expires_at)
        error = _cancel_one(pods, (run_id, losing), clock, on_update)
        if error is not None:
            errors.append(error)
    return errors


def _cancel_one(
    pods: PodsApi, of_run: tuple[str, LosingQueue], clock: Clock, on_update: OnUpdate
) -> DomainError | None:
    """Cancel one losing queued pod of the run (logged); return the error that kept its stop from showing."""
    run_id, losing = of_run
    queued_pod_id = losing.entry.queued_pod_id
    try:
        on_update(cancel_losing_queue(pods, losing, clock, on_update))
    except CancelledError:
        raise
    except DomainError as error:
        logger.info("Run %s: its losing queued pod %s is not stopped yet (%s)", run_id, queued_pod_id, error.code)
        return error
    logger.info("Run %s: cancelled its losing queued pod %s", run_id, queued_pod_id)
    return None


def _record_entry(state: LocalState, run_id: str, clock: Clock, entry: QueuedPodRecord) -> None:
    """Record a queued pod's entry on its run as a stop left it."""
    payload = read_payload(state, run_id)
    records = with_entry(payload.queued_pods, entry)
    update_run(state, run_id, clock.now(), changes={"queued_pods": records})
