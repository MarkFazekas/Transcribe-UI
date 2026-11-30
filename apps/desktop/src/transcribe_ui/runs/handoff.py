"""Following a multi-queue run in `refresh_status` (plans/secure-gpus.md §5a "The desktop").

A multi-queue run (`handoff`) has several queued pods, and the first pod to start claims the run
(`runs/<run_id>/claim.json`); only the claimant works. One refresh of such a run, in order:

1. The pod reads: every recorded queued pod as the list (else a read by id) shows it, every
   queued pod listed under the run's name adopted, the losers seen (`runs/losers.py`).
2. The claim step: the claim is read after the pod reads. A release deletes the claim before its
   pod ends, so a claim that still names a pod this refresh saw gone was not released.
   - A claim that cannot be read (R2, or an unreadable object): no gone, end or release decision.
   - A claim naming a pod: the run follows it (`runs/claimant.py`).
   - No claim: the run follows any pod of it, or waits, and ends once nothing of it is left
     (`runs/unclaimed.py`).
3. The deadline last (after the claim step): the name deadline until a claimant is recorded,
   then the claimant's (`ending.desktop_deadline`).

The run never becomes final while a recorded queued pod may still deploy or a live pod carries
its name.
"""

import logging

from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runpod.pods import PodsApi
from transcribe_ui.runs.claimant import follow_claimant
from transcribe_ui.runs.claims import ClaimRead, read_claim
from transcribe_ui.runs.cloud import LazyStore
from transcribe_ui.runs.constants import FINAL_RUN_STATUSES
from transcribe_ui.runs.handoff_base import HandoffRefresh, undecided
from transcribe_ui.runs.losers import note_losers
from transcribe_ui.runs.queue_records import merged_by_name, refreshed_records, with_pods_seen
from transcribe_ui.runs.records import read_run, update_run
from transcribe_ui.runs.refreshed import Refreshed
from transcribe_ui.runs.settling import Listed, resolve_launching
from transcribe_ui.runs.unclaimed import follow_unclaimed

logger = logging.getLogger(__name__)


def refresh_handoff(context: RequestContext, cloud: tuple[PodsApi, LazyStore, Listed], run_id: str) -> Refreshed:
    """Follow a multi-queue run once: its pods and queued pods, its claim, its claimant; end or release it when due.

    `cloud`: the pods API, R2 and the Runpod lists read once for this refresh.

    Raises:
        DomainError: A Runpod read by id failed (what was recorded before stays). R2 failures and
            a failed deadline stop are returned in `Refreshed.failure` instead.
    """
    pods, store, listed = cloud
    refresh = HandoffRefresh(context, pods, store, listed)
    run = read_run(refresh.state, run_id)
    if run.status == "launching":
        run = resolve_launching(refresh.state, run_id, refresh.listed, refresh.now())
    if run.status in FINAL_RUN_STATUSES or run.status == "launching":
        return Refreshed(run_id, None)
    _record_reads(refresh, run_id)
    found, failure = _read_claim(refresh, run_id)
    if failure is not None or not found.readable:
        return undecided(refresh, run_id, failure)
    # After the claim read, so the claimant is never taken for a loser.
    claimant = None if found.claim is None else found.claim.pod_id
    note_losers(refresh.state, run_id, refresh.listed, refresh.now(), claimant)
    if found.claim is None:
        return follow_unclaimed(refresh, run_id)
    return follow_claimant(refresh, run_id, found.claim)


def _record_reads(refresh: HandoffRefresh, run_id: str) -> None:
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
    changes: dict[str, object] = {"queued_pods": records}
    if payload.queued_pod_id is None and records:
        changes["queued_pod_id"] = records[0].queued_pod_id
    update_run(refresh.state, run_id, now, changes=changes)


def _read_claim(refresh: HandoffRefresh, run_id: str) -> tuple[ClaimRead, DomainError | None]:
    """Return the run's claim, or (unreadable) the R2 error that kept it from being read (logged).

    Raises:
        CancelledError: The request was cancelled.
    """
    try:
        return read_claim(refresh.store.get(), run_id), None
    except CancelledError:
        raise
    except DomainError as error:
        logger.warning("Run %s: its claim could not be read (%s); nothing is decided for it now", run_id, error.code)
        return ClaimRead(None, readable=False), error
