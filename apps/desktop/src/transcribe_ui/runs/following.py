"""Following a run's queued pod and pod in Runpod (`refresh_status`, architecture §3.7).

A `launching` run is resolved by its name first (`runs/settling.py`). A run without a pod id
follows its queued pod: a pod listed under the run's name is adopted (seen); otherwise the queued
pod (listed, else read by id) decides: still waiting, deployed (its pod recorded as not seen),
or ended without a pod (the run fails; a queued pod Runpod no longer knows counts as ended only
`DEPLOY_SETTLE_S` after the earlier of the queue's `expiresAt` and an acknowledged cancel, when a
pod deployed just before would be listed, and after two empty lookups at least
`LAUNCH_LOOKUP_GAP_S` apart: `stopping.vanish_verdict`). A run with a pod id follows that pod
(listed, else read by id): a read records the sighting, its status and price, the first
`RUNNING` read (the desktop deadline counts from it) and the machine's facts it carries that are
not recorded yet (`runs/pricing.py`). A list item may lack the host's facts, so a `running` run
whose `RUNNING` listed pod lacks one that is not recorded either reads the pod by id, at most
`POD_FACT_READS_MAX` times (a failed read is logged, never fails the refresh). The pod is gone when it reads
`TERMINATED`, or is missing after it was seen or after its deploy settled (`KnownPod`; without
`resolvedAt`, after the run recorded it); a missing pod that was never seen may be list lag and is
followed.
"""

from dataclasses import dataclass
from datetime import datetime

from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.runpod.constants import POD_RUNNING, POD_TERMINATED
from transcribe_ui.runpod.pods import PodsApi
from transcribe_ui.runpod.wire import Pod
from transcribe_ui.runs.constants import FINAL_RUN_STATUSES
from transcribe_ui.runs.errors import runpod_call
from transcribe_ui.runs.payloads import RunPayload
from transcribe_ui.runs.pricing import facts_missing, pod_facts, read_pod_facts
from transcribe_ui.runs.records import PayloadChanges, read_payload, read_run, update_run
from transcribe_ui.runs.responses import RunInfo
from transcribe_ui.runs.settling import Adoption, Listed, find_by_name, resolve_launching
from transcribe_ui.runs.stopping import queue_settled_from, vanish_verdict
from transcribe_ui.state.store import LocalState


@dataclass(frozen=True)
class Followed:
    """A run after following it once, and its pod as read now."""

    run: RunInfo
    # The pod as read now (list or lookup); None when no pod is known or it was not found.
    pod: Pod | None = None
    # Whether the pod is gone for sure: it reads `TERMINATED`, or is missing after it was seen or
    # after its deploy settled.
    gone: bool = False
    # A lookup by id that failed (`run` is then as recorded before it).
    failure: DomainError | None = None


def follow_run(state: LocalState, pods: PodsApi, run_id: str, listed: Listed, now: datetime) -> Followed:
    """Bring a run that is not final up to date with the lists (read once) and lookups by id.

    A lookup by id that fails (`cloud_unreachable` or a key error) is returned in
    `Followed.failure`; what was recorded before it stays. It happens only for a run that is
    neither final nor `launching`.

    Raises:
        CancelledError: The request was cancelled.
    """
    try:
        return _follow_run(state, pods, run_id, listed, now)
    except CancelledError:
        raise
    except DomainError as error:
        return Followed(read_run(state, run_id), failure=error)


def _follow_run(state: LocalState, pods: PodsApi, run_id: str, listed: Listed, now: datetime) -> Followed:
    """Follow the run (`follow_run`).

    Raises:
        DomainError: A lookup by id failed.
    """
    run = read_run(state, run_id)
    if run.status == "launching":
        run = resolve_launching(state, run_id, listed, now)
    if _settled(run):
        return Followed(run)
    if read_payload(state, run_id).pod_id is None:
        run = _follow_queued(state, pods, run, listed, now)
    if _settled(run):
        return Followed(run)
    return follow_pod(state, pods, run, listed, now)


def _settled(run: RunInfo) -> bool:
    """Return whether there is nothing to follow: the run is final, or its pod request still unresolved."""
    return run.status in FINAL_RUN_STATUSES or run.status == "launching"


def _follow_queued(state: LocalState, pods: PodsApi, run: RunInfo, listed: Listed, now: datetime) -> RunInfo:
    payload = read_payload(state, run.run_id)
    found = find_by_name(run.pod_name, listed)
    queued_pod_id = payload.queued_pod_id
    if found is None and queued_pod_id is not None:
        entry = runpod_call(lambda: pods.get_queued_pod(queued_pod_id))
        if entry is None:
            return _queue_vanished(state, run, payload, now)
        found = find_by_name(run.pod_name, Listed((), (entry,)))
    if found is None:
        return run
    return update_run(state, run.run_id, now, found.status, _adopted(found, now))


def _adopted(found: Adoption, now: datetime) -> PayloadChanges:
    """Return the payload fields of an adoption, with the end of a queued pod that ended without a pod.

    The queued pod (or its pod) was found, so an empty lookup recorded before no longer counts,
    and one still waiting voids an acknowledged cancel.
    """
    changes = {**found.changes(), "first_empty_lookup_at": None}
    if found.status == "queued":
        # Still waiting: a cancel acknowledged before did not take effect and bounds nothing.
        changes["cancel_acknowledged_at"] = None
    if found.status in FINAL_RUN_STATUSES:
        changes.update({"ended_at": now, "end_reason": "queue_ended"})
    return changes


def _queue_vanished(state: LocalState, run: RunInfo, payload: RunPayload, now: datetime) -> RunInfo:
    """Fail a run whose queued pod Runpod no longer knows, once no pod of it can still show up.

    The rule a cancel uses too (`stopping.vanish_verdict`): only `DEPLOY_SETTLE_S` after the
    earlier of the queue's `expiresAt` and an acknowledged cancel, and only when two lookups after
    that, at least `LAUNCH_LOOKUP_GAP_S` apart, found neither the queued pod nor a pod under the
    run's name (one empty answer may be lag or a glitch).
    """
    settled_from = queue_settled_from(payload.queue_expires_at, payload.cancel_acknowledged_at)
    verdict = vanish_verdict(settled_from, payload.first_empty_lookup_at, now)
    if verdict == "record":
        return update_run(state, run.run_id, now, changes={"first_empty_lookup_at": now})
    if verdict == "wait":
        return run
    return update_run(state, run.run_id, now, "failed", {"ended_at": now, "end_reason": "queue_ended"})


def follow_pod(state: LocalState, pods: PodsApi, run: RunInfo, listed: Listed, now: datetime) -> Followed:
    """Follow the pod the run recorded (listed, else read by id): record the sighting; whether it is gone.

    Raises:
        DomainError: A lookup by id failed.
    """
    payload = read_payload(state, run.run_id)
    known = payload.known_pod()
    if known is None:
        return Followed(run)
    pod_id = known.pod_id
    pod = _listed_pod(listed, pod_id)
    running = run.status == "running"
    fact_read = running and pod is not None and facts_missing(payload, pod)
    if pod is None:
        pod = runpod_call(lambda: pods.get_pod(pod_id))
    elif fact_read:
        pod = read_pod_facts(pods, pod)
    if pod is None:
        return Followed(run, gone=known.gone_when_missing(now))
    changes = sighting(payload, pod, now)
    if fact_read:
        changes["pod_fact_reads"] = payload.pod_fact_reads + 1
    followed = update_run(state, run.run_id, now, changes=changes)
    return Followed(followed, pod, gone=pod.status == POD_TERMINATED)


def _listed_pod(listed: Listed, pod_id: str) -> Pod | None:
    found = [pod for pod in listed.pods if pod.pod_id == pod_id]
    return found[0] if found else None


def sighting(payload: RunPayload, pod: Pod, now: datetime) -> dict[str, object]:
    """Return what a pod read records: the sighting, the status and price, the first `RUNNING` read, new facts.

    With the first `RUNNING` read it records the refresh before it, which bounds when the pod
    started running.
    """
    changes: dict[str, object] = {"pod_seen": True, "pod_status": pod.status, **pod_facts(payload, pod)}
    if pod.cost is not None and pod.cost >= 0:
        changes["price_per_hour_usd"] = pod.cost
    if payload.pod_created_at is None:
        changes["pod_created_at"] = pod.created_at or now
    if pod.status == POD_RUNNING and payload.first_running_at is None:
        changes.update(first_running_at=now, refreshed_before_running_at=payload.refreshed_at)
    return changes
