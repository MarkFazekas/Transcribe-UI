"""Recording a run and requesting its pod (plan m5 §1 "Create calls are never re-sent", "Pod create body").

The run row is committed before `POST /pods`, so a lost answer never loses the run (the run's
lease is written in between, `runs/starting.py`). The POST is
sent once: a refusal (Runpod answered, nothing was created) makes the run `launch_failed`; an
ambiguous failure (timeout, 5xx, connection drop after sending) is never re-sent. Instead the
name is looked up once in both lists and what is found is adopted; otherwise the run stays
`launching` for `refresh_status` and `reconcile_cloud` to resolve (`runs/settling.py`).

A request that was sent is kept in the run's `launch_attempts`, in the same write as its outcome
(so nothing between the answer and the recorded pod id can lose a pod), then logged
(`launch step:`) with the price and speed the plan used and Runpod's status (`runs/pricing.py`);
a pod answer records the machine's facts it carries.
"""

from collections.abc import Callable
from datetime import datetime
from functools import partial

from transcribe_ui.api.errors import CancelledError
from transcribe_ui.api.ports import Clock
from transcribe_ui.runpod.bodies import CreatePod
from transcribe_ui.runpod.errors import AmbiguousCreateError, RunpodApiError
from transcribe_ui.runpod.pods import PodsApi
from transcribe_ui.runpod.wire import Pod, QueuedPod
from transcribe_ui.runs.adopting import Launched, look_up
from transcribe_ui.runs.errors import launch_refusal
from transcribe_ui.runs.pod_body import NewRun
from transcribe_ui.runs.pricing import LaunchStep, answer_status, pod_facts
from transcribe_ui.runs.records import PayloadChanges, update_run
from transcribe_ui.state.store import LocalState

# What the single POST gave: the pod, the queued pod, or the error (never re-sent).
type Sent = Pod | QueuedPod | RunpodApiError | CancelledError


def request_pod(state: LocalState, pods: PodsApi, run: NewRun, body: CreatePod, clock: Clock) -> Launched:
    """Send the one `POST /pods` of the recorded run and record its outcome.

    The time recorded as `posted_at` is read after the POST ended, so it is no earlier than the
    moment the request was sent (the settle time counts from it).

    Raises:
        LaunchRefusedError: Runpod refused the request (the run is `launch_failed`).
        DomainError: The key was rejected, lacks a scope, or Runpod could not be reached before
            anything was sent (the run is `launch_failed`).
        CancelledError: Cancelled before the request was sent (the run is `launch_failed`).
    """
    run_id = run.run_id
    step = LaunchStep.plan(run_id, run.payload)
    sent = _send(pods, body, partial(_record_sending, state, step, clock))
    now = clock.now()
    status = answer_status(sent)
    recorded: dict[str, object] = {"posted_at": now, "launch_attempts": step.attempts(status)}
    if isinstance(sent, Pod):
        changes = {**recorded, "pod_id": sent.pod_id, "pod_seen": True, **pod_facts(None, sent)}
        started = update_run(state, run_id, now, "running", changes)
        step.log(status)
        return Launched("pod", adopted=False, run=started)
    if isinstance(sent, QueuedPod):
        changes = {**recorded, "queued_pod_id": sent.queued_pod_id}
        changes.update({"pod_id": sent.pod_id, "pod_deployed_at": sent.resolved_at})
        waiting = update_run(state, run_id, now, "queued", changes)
        step.log(status)
        return Launched("queued", adopted=False, run=waiting)
    if isinstance(sent, AmbiguousCreateError):
        update_run(state, run_id, now, changes=recorded)
        step.log(status)
        return look_up(state, pods, run_id, now)
    end_launch_failed(state, run_id, now, recorded)
    step.log(status)
    # Cancelled before an attempt: only a 429 or a failed connection came before, so nothing exists.
    raise sent if isinstance(sent, CancelledError) else launch_refusal(run_id, sent)


def end_launch_failed(state: LocalState, run_id: str, now: datetime, recorded: PayloadChanges | None = None) -> None:
    """End the run as `launch_failed`: nothing was created (`recorded`: what its ended pod request records with it)."""
    changes: dict[str, object] = {**(recorded or {}), "ended_at": now, "end_reason": "launch_failed"}
    update_run(state, run_id, now, "launch_failed", changes)


def _send(pods: PodsApi, body: CreatePod, before_attempt: Callable[[], None]) -> Sent:
    try:
        return pods.create(body, before_attempt)
    except (RunpodApiError, CancelledError) as error:
        return error


def _record_sending(state: LocalState, step: LaunchStep, clock: Clock) -> None:
    """Record that an attempt of the pod request is about to be sent (the settle time counts from the latest)."""
    now = clock.now()
    update_run(state, step.run_id, now, changes={"sending_at": now})
    step.sent = True
