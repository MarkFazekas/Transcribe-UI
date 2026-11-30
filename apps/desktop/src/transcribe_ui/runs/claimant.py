"""Following the claimant of a multi-queue run (plans/secure-gpus.md §5a "The claim step").

A claim names the pod that owns the run. The run follows it only when the pod is one of the run's
(a recorded queued pod's, listed under the run's name, or read by id with that name); switching to
it resets every per-pod field and makes no other decision in that refresh. Once the claimant is
settled (its own `status.json` shows `engine_ready` or a final state) everything else of the run
is stopped. Once it is gone (`KnownPod` rules): before it was settled, with a recorded queued pod
still waiting, the desktop releases the run (`runs/claims.py`); otherwise the run ends as today,
after everything else of it is stopped (verified).
"""

import logging

from transcribe_contracts.claims import RunClaim
from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.runs.claims import DeadClaimant, release_dead_claimant
from transcribe_ui.runs.constants import PER_POD_RESET, UNKNOWN_GPU_TEXT
from transcribe_ui.runs.ending import end_run
from transcribe_ui.runs.following import sighting
from transcribe_ui.runs.handoff_base import HandoffRefresh, deadline_checked, undecided
from transcribe_ui.runs.losing import stop_rest
from transcribe_ui.runs.queue_records import is_run_pod, run_pod_may_live, waiting
from transcribe_ui.runs.records import update_run
from transcribe_ui.runs.refreshed import Refreshed, read_report
from transcribe_ui.runs.released import unfollow
from transcribe_ui.runs.settling import live_pod_named
from transcribe_ui.runs.worker import WorkerReport, settled, status_of_pod

logger = logging.getLogger(__name__)


def follow_claimant(refresh: HandoffRefresh, run_id: str, claim: RunClaim) -> Refreshed:
    """Follow the claimant: switch to it, stop the rest once it is settled, release or end the run once it is gone.

    Raises:
        DomainError: A Runpod read by id failed.
    """
    payload = refresh.payload(run_id)
    claimant = claim.pod_id
    following = payload.claimed_pod_id == claimant and payload.pod_id == claimant
    if not following:
        name = refresh.name(run_id)
        if is_run_pod(refresh.pods, payload, refresh.listed.pods, name, claimant):
            _switch(refresh, run_id, claim)
        else:
            logger.warning("Run %s: its claim names pod %s, which is not one of its pods; ignored", run_id, claimant)
        return undecided(refresh, run_id)
    followed = refresh.follow(run_id)
    worker, failure = read_report(refresh.store, run_id)
    status = status_of_pod(worker, claimant)
    if not followed.gone:
        if failure is None and settled(status):
            _stop_losers(refresh, run_id, claimant)
        return deadline_checked(refresh, run_id, (worker, failure), read=failure is None)
    if failure is not None:
        return undecided(refresh, run_id, failure)  # the end needs the report: fail closed
    if not settled(status) and _successor_may_claim(refresh, run_id, claimant):
        return _release(refresh, run_id, DeadClaimant(claim, status, payload.name_deadline))
    return _end(refresh, run_id, worker, claimant)


def _successor_may_claim(refresh: HandoffRefresh, run_id: str, claimant: str) -> bool:
    """Return whether another pod of the run may still claim it once the dead claimant releases it.

    A recorded queued pod still waiting, or another pod of the run that may live and has not
    released the run: one that deployed while the claimant held the claim and is still starting
    (its claim answer is still to come), which the release lets take over instead of losing.
    """
    payload = refresh.payload(run_id)
    if waiting(payload.queued_pods):
        return True
    gone = {claimant, *(entry.pod_id for entry in payload.released)}
    of_run = (refresh.name(run_id), frozenset(gone))
    return run_pod_may_live(payload, refresh.listed.pods, of_run, refresh.now())


def _switch(refresh: HandoffRefresh, run_id: str, claim: RunClaim) -> None:
    """Make the run follow its claimant: every per-pod field reset, then the claimant's read (if listed) recorded."""
    now = refresh.now()
    payload = refresh.payload(run_id)
    pod_id = claim.pod_id
    deployed = [entry.deployed_at for entry in payload.queued_pods if entry.pod_id == pod_id]
    claimed = {"claimed_pod_id": pod_id, "claimed_gpu": claim.gpu_name, "claimed_at": claim.claimed_at}
    changes: dict[str, object] = {**PER_POD_RESET, **claimed, "pod_id": pod_id}
    changes["pod_deployed_at"] = deployed[0] if deployed else None
    listed = [pod for pod in refresh.listed.pods if pod.pod_id == pod_id]
    if listed:
        switched = payload.model_copy(update=changes)
        changes.update(sighting(switched, listed[0], now))
    update_run(refresh.state, run_id, now, "running", changes)
    logger.info("Run %s: follows its claimant, pod %s (%s)", run_id, pod_id, claim.gpu_name or UNKNOWN_GPU_TEXT)
    refresh.record_releases(run_id)


def _stop_losers(refresh: HandoffRefresh, run_id: str, claimant: str) -> None:
    """Stop every other queued pod and pod of the run once the claimant is settled (logged; tried again next refresh)."""
    payload = refresh.payload(run_id)
    entries = [entry for entry in payload.queued_pods if entry.pod_id != claimant]
    stoppable = [entry for entry in entries if not entry.ended]
    kept = frozenset((claimant,))
    other = live_pod_named(refresh.listed, refresh.name(run_id), kept)
    if not stoppable and other is None:
        return
    try:
        stop_rest(refresh.state, refresh.pods, run_id, refresh.context.ports.clock, claimant)
    except CancelledError:
        raise
    except DomainError as error:
        logger.info("Run %s: the stop of its other pods does not show yet (%s); tried again", run_id, error.code)


def _release(refresh: HandoffRefresh, run_id: str, dead: DeadClaimant) -> Refreshed:
    """Release the run for its claimant, verified gone before it was ready, so a waiting queued pod can claim it."""
    try:
        release_dead_claimant(refresh.store.get(), dead, refresh.now())
    except CancelledError:
        raise
    except DomainError as error:
        return undecided(refresh, run_id, error)  # each step is idempotent: continued at the next refresh
    failure = refresh.record_releases(run_id)
    if failure is not None:
        return undecided(refresh, run_id, failure)  # the claim is gone: the next refresh lists them
    unfollow(refresh.state, run_id, refresh.now())
    return Refreshed(run_id, None, read=True)


def _end(refresh: HandoffRefresh, run_id: str, worker: WorkerReport | None, claimant: str) -> Refreshed:
    """End the run as today once everything else of it is stopped (verified); an unverified stop keeps it open."""
    try:
        stop_rest(refresh.state, refresh.pods, run_id, refresh.context.ports.clock, claimant)
    except CancelledError:
        raise
    except DomainError as error:
        logger.info("Run %s: kept open until its other pods are stopped (%s)", run_id, error.code)
        return Refreshed(run_id, worker, stop_error=error.code, read=True)
    end_run(refresh.state, run_id, worker, refresh.now())
    return Refreshed(run_id, worker, read=True)
