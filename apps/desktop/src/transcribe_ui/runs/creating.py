"""Requesting a recorded run's pod: the launch sequence (plan m5 §1 "Create calls are never re-sent", plans/secure-gpus.md §5).

The run row is committed before any `POST /pods`, so a lost answer never loses the run (the run's
lease is written in between, `runs/starting.py`). A create takes one GPU type, so the launch makes
one create per checked GPU, all with the run's pod name, in the plan's order (cheapest first):

1. each checked GPU without `queue` (an immediate try); skipped with only the cheapest checked;
2. last, with `queue` (the launch's `expiresAt`), the first checked GPU whose immediate step was
   not refused access (403), else the cheapest; it deploys at once when it can. Each attempt's
   body is built when it is sent: one sent with less than `QUEUE_MIN_LEFT_S` of the wait left
   (after 429 retries) goes without `queue`.

Each step's answer:

- a pod (`201`) or a queued pod (`202`) ends the sequence;
- an immediate step's `400` or `403` goes on to the next step; its `429` (still there after the
  client's retries) skips the remaining immediate steps and goes to the queued step;
- the last step's refusal, and any other refusal (401, 402, 409, a failed connection ...), ends
  the run `launch_failed` and is mapped as before (`runs/errors.py` `launch_refusal`);
- an ambiguous one (timeout, 5xx, a drop after sending) is never re-sent and stops the sequence
  (a second create could make two pods): the name is looked up once in both lists and what is
  found is adopted; otherwise the run stays `launching` for `refresh_status` and `reconcile_cloud`
  to resolve (`runs/settling.py`);
- a cancel before a step's attempt (the client checks the token before every attempt) ends the
  run `launch_failed`: only refusals came before, so nothing exists. A step cancelled during the
  client's retries is kept with the refusal it retried last (a 429).

The budget starts just before the lease write: no step starts more than
`LAUNCH_SEQUENCE_BUDGET_S` after it, no immediate step more than `IMMEDIATE_STEPS_BUDGET_S`. A step
the budget no longer allows is not sent; once the queued step is not allowed either, the last
answer is mapped as the last step's, or, when nothing was sent at all, `launch_too_slow`.

A request that was sent is kept in the run's `launch_attempts`, in the same write as its outcome
(so nothing between the answer and the recorded pod id can lose a pod), then logged (`launch
step:`) with the price and speed the plan used and Runpod's status (`runs/pricing.py`); a pod
answer records the machine's facts it carries.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.runpod.bodies import CreatePod
from transcribe_ui.runpod.errors import AmbiguousCreateError, RunpodApiError
from transcribe_ui.runpod.wire import Pod, QueuedPod
from transcribe_ui.runs.adopting import Launched, look_up
from transcribe_ui.runs.errors import LaunchTooSlowError, launch_refusal
from transcribe_ui.runs.launch_walk import Launching, LaunchWalk, Refusal, Step
from transcribe_ui.runs.pod_body import NewRun, create_body
from transcribe_ui.runs.pricing import LaunchStep, answer_status, pod_facts
from transcribe_ui.runs.records import PayloadChanges, update_run
from transcribe_ui.state.store import LocalState

# What one POST gave: the pod, the queued pod, or the error (never re-sent).
type Sent = Pod | QueuedPod | RunpodApiError | CancelledError
# Gives the body of each attempt of a step as it is sent.
type BodyOf = Callable[[], CreatePod]


def request_pod(launching: Launching, run: NewRun, steps: tuple[Step, ...], started_at: datetime) -> Launched:
    """Send the recorded run's pod requests in order until one creates a pod or a queued pod, and record each.

    `steps`: the sequence (`runs/launch_walk.py` `launch_steps`); `started_at`: when the budget
    started. The time recorded as `posted_at` is read after each POST ended, so it is
    no earlier than the moment the request was sent (the settle time counts from it).

    Raises:
        LaunchRefusedError: Runpod refused the request that ended the sequence (the run is `launch_failed`).
        LaunchTooSlowError: The budget was spent before the first request (the run is `launch_failed`).
        DomainError: The key was rejected, lacks a scope, or Runpod could not be reached before
            anything was sent (the run is `launch_failed`).
        CancelledError: Cancelled before a request was sent (the run is `launch_failed`).
    """
    walk = LaunchWalk(run.run_id, started_at)
    for step in steps:
        if walk.allows(step, launching.clock.now()):
            launched = _request_step(launching, run, walk, step)
            if launched is not None:
                return launched
    raise _budget_spent(launching, walk)


def end_launch_failed(state: LocalState, run_id: str, now: datetime, recorded: PayloadChanges | None = None) -> None:
    """End the run as `launch_failed`: nothing was created (`recorded`: what its ended pod request records with it)."""
    changes: dict[str, object] = {**(recorded or {}), "ended_at": now, "end_reason": "launch_failed"}
    update_run(state, run_id, now, "launch_failed", changes)


def _request_step(launching: Launching, run: NewRun, walk: LaunchWalk, step: Step) -> Launched | None:
    """Send one step and record its outcome; None when the sequence goes on (a refusal that allows it).

    Raises:
        CancelledError, DomainError: The step ended the launch without a pod (see `request_pod`).
    """
    option = walk.option(step)
    planned = LaunchStep.plan(run.run_id, walk.attempts, option, queued=step.last)
    body = StepBody(launching, run, walk, step, planned)
    sent = _send(launching, body, planned)
    now = launching.clock.now()
    # A cancel during the client's retries keeps the refusal it retried last (None before any attempt).
    status = planned.retried_status if isinstance(sent, CancelledError) else answer_status(sent)
    walk.attempts = planned.attempts(status)
    recorded: dict[str, object] = {"launch_attempts": walk.attempts}
    if planned.sent:
        recorded["posted_at"] = now
    if isinstance(sent, CancelledError):
        # Only refusals (a 429 or a failed connection on this step) came before: nothing exists.
        end_launch_failed(launching.state, run.run_id, now, recorded)
        planned.log(status)
        raise sent
    if isinstance(sent, RunpodApiError) and not isinstance(sent, AmbiguousCreateError):
        ended = _refused(launching.state, Refusal(step, sent, now), walk, recorded)
        planned.log(status)
        if ended is not None:
            raise ended
        return None
    launched = _created(launching, (run.run_id, now), sent, recorded)
    planned.log(status)
    return launched


def _refused(state: LocalState, refusal: Refusal, walk: LaunchWalk, recorded: PayloadChanges) -> DomainError | None:
    """Record a refused step: the run stays `launching` when the sequence goes on (None), else it ends.

    Returns the error to raise once the step is logged when the refusal ends the launch
    (`launch_refusal`; the run is then `launch_failed`).
    """
    now = refusal.answered_at
    if walk.goes_on(refusal.step, refusal.error):
        update_run(state, walk.run_id, now, changes=recorded)
        return None
    end_launch_failed(state, walk.run_id, now, recorded)
    return launch_refusal(walk.run_id, refusal.error)


def _created(
    launching: Launching,
    answered: tuple[str, datetime],
    sent: Pod | QueuedPod | AmbiguousCreateError,
    recorded: PayloadChanges,
) -> Launched:
    """Record a step that created a pod or a queued pod, or may have (looked up by name); the sequence ends.

    `answered`: the run id, and when the answer (or failure) arrived.
    """
    state = launching.state
    run_id, now = answered
    if isinstance(sent, Pod):
        changes = {**recorded, "pod_id": sent.pod_id, "pod_seen": True, **pod_facts(None, sent)}
        started = update_run(state, run_id, now, "running", changes)
        return Launched("pod", adopted=False, run=started)
    if isinstance(sent, QueuedPod):
        changes = {**recorded, "queued_pod_id": sent.queued_pod_id}
        changes.update({"pod_id": sent.pod_id, "pod_deployed_at": sent.resolved_at})
        waiting = update_run(state, run_id, now, "queued", changes)
        return Launched("queued", adopted=False, run=waiting)
    update_run(state, run_id, now, changes=recorded)
    return look_up(state, launching.pods, run_id, now)


def _budget_spent(launching: Launching, walk: LaunchWalk) -> DomainError:
    """End a launch whose budget no longer allowed its last step; return its error to raise.

    The last answer is mapped as the last step's (`launch_refusal`); `launch_too_slow` when nothing
    was sent (the budget was spent before the first step).
    """
    end_launch_failed(launching.state, walk.run_id, launching.clock.now())
    if walk.refused is None:
        return LaunchTooSlowError(walk.run_id)
    return launch_refusal(walk.run_id, walk.refused)


@dataclass(frozen=True)
class StepBody:
    """The body of each attempt of a step, built as it is sent (its `queue` depends on the wait left then)."""

    launching: Launching
    run: NewRun
    walk: LaunchWalk
    step: Step
    planned: LaunchStep

    def __call__(self) -> CreatePod:
        """Return this attempt's body, and keep in the step's record whether it carries `queue`."""
        now = self.launching.clock.now()
        queued = self.walk.queues(self.step, self.run.payload.queue_expires_at, now)
        self.planned.carries_queue(queued=queued)
        option = self.planned.planned.gpu_type_id
        return create_body(self.run, self.launching.setup, option, queued=queued)


def _send(launching: Launching, body: BodyOf, step: LaunchStep) -> Sent:
    """Send the step's request (the client retries a 429 or a failed connection); return its outcome."""
    before_attempt = partial(_record_sending, launching, step)
    try:
        return launching.pods.create(body, before_attempt, step.retrying)
    except (RunpodApiError, CancelledError) as error:
        return error


def _record_sending(launching: Launching, step: LaunchStep) -> None:
    """Record that an attempt of the pod request is about to be sent (the settle time counts from the latest)."""
    now = launching.clock.now()
    update_run(launching.state, step.run_id, now, changes={"sending_at": now})
    step.sent = True
