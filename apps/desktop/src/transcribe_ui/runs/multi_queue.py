"""Following a multi-queue run in `refresh_status` (plans/secure-gpus.md §5a "The desktop").

A multi-queue run (`multi_queue`) has several queued pods. Each pod that deploys starts its engine
and runs its GPU self-test before it claims the run; the first to pass claims it
(`runs/<run_id>/claim.json`) and works, and cancels the run's other queued pods itself. A pod whose
GPU fails writes only its own `failed-<pod_id>.json` and `.log` and exits; the other queued pods
keep waiting. One refresh of such a run, in order:

1. The pod reads: every recorded queued pod as the list (else a read by id) shows it (one
   Runpod no longer knows ends by the settle rule, `queue_records.vanished_entry`), every queued
   pod listed under the run's name adopted; the failed GPU reports listed and recorded.
2. The claim, read after the pod reads:
   - unreadable (R2, or an invalid object): nothing is decided for the run now;
   - naming a pod of the run (followed before, a recorded queued pod's, or listed under the run's
     exact name): the run follows that pod as it follows a single pod today (its `status.json`
     is the run's report; its per-pod fields reset when the run switches to it); once that pod
     is gone the run ends as today, and the rest of it is stopped, best effort;
   - naming another pod: ignored (treated as unreadable);
   - none: the run waits (`runs/multi_queue_unclaimed.py`) and ends `failed` once no pod of it
     may still live or deploy.
3. The deadline last: the name deadline until a claimant is recorded, then the claimant's.

A Runpod read by id that fails (of a queued pod or a pod) leaves the rest undecided for this
refresh: only the deadline applies, and the error is raised once every run was handled.
"""

import logging

from transcribe_contracts.claims import RunClaim
from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runs.claims import read_claim_once
from transcribe_ui.runs.constants import FINAL_RUN_STATUSES, PER_POD_RESET
from transcribe_ui.runs.ending import end_run
from transcribe_ui.runs.following import sighting
from transcribe_ui.runs.losing import stop_leftovers
from transcribe_ui.runs.multi_queue_base import Cloud, MultiQueueRefresh, deadline_checked, undecided
from transcribe_ui.runs.multi_queue_unclaimed import follow_unclaimed
from transcribe_ui.runs.queue_records import (
    is_run_pod,
    merged_by_name,
    refreshed_records,
    with_deploy_times,
    with_pods_seen,
)
from transcribe_ui.runs.records import read_run, update_run
from transcribe_ui.runs.refreshed import Refreshed, read_report
from transcribe_ui.runs.settling import resolve_launching

logger = logging.getLogger(__name__)


def refresh_multi_queue(context: RequestContext, cloud: Cloud, run_id: str) -> Refreshed:
    """Follow a multi-queue run once: its queued pods, its failed GPUs, its claim and claimant; end it when due.

    `cloud`: the pods API, R2 and the Runpod lists read once for this refresh.

    A Runpod read by id that fails (what was recorded before it stays), R2 failures and a failed
    deadline stop are returned in `Refreshed.failure`, after the deadline was checked.

    Raises:
        CancelledError: The request was cancelled.
    """
    pods, store, listed = cloud
    refresh = MultiQueueRefresh(context, pods, store, listed)
    run = read_run(refresh.state, run_id)
    if run.status == "launching":
        run = resolve_launching(refresh.state, run_id, refresh.listed, refresh.now())
    if run.status in FINAL_RUN_STATUSES or run.status == "launching":
        return Refreshed(run_id, None)
    try:
        return _refresh_open(refresh, run_id)
    except CancelledError:
        raise
    except DomainError as error:
        return undecided(refresh, run_id, error)


def _refresh_open(refresh: MultiQueueRefresh, run_id: str) -> Refreshed:
    """Follow an open run: its reads, its failed GPUs, its claim and claimant.

    Raises:
        DomainError: A Runpod read by id failed (what was recorded before stays).
    """
    _record_reads(refresh, run_id)
    # A failed listing (logged) only puts the recording of failed pods off to the next refresh.
    refresh.record_failed(run_id)
    found, failure = read_claim_once(refresh.store, run_id)
    if failure is not None or not found.readable:
        return undecided(refresh, run_id, failure)
    claim = found.claim
    if claim is None:
        return follow_unclaimed(refresh, run_id)
    payload = refresh.payload(run_id)
    name = refresh.name(run_id)
    if not is_run_pod(payload, refresh.listed.pods, name, claim.pod_id):
        logger.warning("Run %s: its claim names pod %s, which is not one of its pods; ignored", run_id, claim.pod_id)
        return undecided(refresh, run_id)
    return _follow_claimant(refresh, run_id, claim)


def _record_reads(refresh: MultiQueueRefresh, run_id: str) -> None:
    """Record the queued pods as read now (the recorded ones, and any other listed under the run's name).

    Raises:
        DomainError: A read by id failed.
    """
    now = refresh.now()
    payload = refresh.payload(run_id)
    queued = refresh.listed.queued
    records = refreshed_records(refresh.pods, payload, queued, now)
    records = merged_by_name(records, queued, refresh.name(run_id))
    records = with_pods_seen(records, (pod.pod_id for pod in refresh.listed.pods))
    records = with_deploy_times(records, now)
    changes: dict[str, object] = {"queued_pods": records}
    if payload.queued_pod_id is None and records:
        changes["queued_pod_id"] = records[0].queued_pod_id
    update_run(refresh.state, run_id, now, changes=changes)


def _follow_claimant(refresh: MultiQueueRefresh, run_id: str, claim: RunClaim) -> Refreshed:
    """Follow the claimant as a single pod is followed; once it is gone, end the run as today and stop the rest.

    Raises:
        DomainError: A Runpod read by id failed.
    """
    payload = refresh.payload(run_id)
    claimant = claim.pod_id
    if payload.claimed_pod_id != claimant or payload.pod_id != claimant:
        _switch(refresh, run_id, claim)
    followed = refresh.follow(run_id)
    worker, failure = read_report(refresh.store, run_id)
    if not followed.gone:
        return deadline_checked(refresh, run_id, (worker, failure), read=failure is None)
    if failure is not None:
        return undecided(refresh, run_id, failure)  # the end needs the report: fail closed
    stop_leftovers(refresh.state, refresh.pods, run_id, refresh.context.ports.clock, claimant)
    end_run(refresh.state, run_id, worker, refresh.now())
    return Refreshed(run_id, worker, read=True)


def _switch(refresh: MultiQueueRefresh, run_id: str, claim: RunClaim) -> None:
    """Make the run follow its claimant and record it as such.

    When the run followed another pod, every per-pod field is reset first, then the claimant's
    read (if listed) recorded; when it followed the claimant already (before its claim), its
    fields are kept.
    """
    now = refresh.now()
    payload = refresh.payload(run_id)
    pod_id = claim.pod_id
    changes: dict[str, object] = {"claimed_pod_id": pod_id}
    if payload.pod_id == pod_id:
        update_run(refresh.state, run_id, now, "running", changes)
        logger.info("Run %s: follows its claimant, pod %s", run_id, pod_id)
        return
    deployed = [entry.deployed_at for entry in payload.queued_pods if entry.pod_id == pod_id]
    changes.update({**PER_POD_RESET, "pod_id": pod_id})
    changes["pod_deployed_at"] = deployed[0] if deployed else None
    listed = [pod for pod in refresh.listed.pods if pod.pod_id == pod_id]
    if listed:
        switched = payload.model_copy(update=changes)
        changes.update(sighting(switched, listed[0], now))
    update_run(refresh.state, run_id, now, "running", changes)
    logger.info("Run %s: follows its claimant, pod %s", run_id, pod_id)
