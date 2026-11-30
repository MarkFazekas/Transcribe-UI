"""Requesting a recorded run's pod: the launch sequence (plan m5 §1 "Create calls are never re-sent", plans/secure-gpus.md §5, §5a).

The run row is committed before any `POST /pods`, so a lost answer never loses the run (the run's
lease is written in between, `runs/starting.py`). A create takes one GPU type, so the launch makes
one create per checked GPU, all with the run's pod name, in the plan's order (cheapest first):

1. round 1: each checked GPU without `queue` (an immediate try); skipped with only the cheapest checked;
2. round 2, when round 1 placed nothing: one create with `queue` (the launch's `expiresAt`) per
   checked GPU whose immediate step was not refused access (403), else the cheapest alone; each
   deploys at once when it can. With more than one (a multi-queue run) every body carries
   `TRANSCRIBE_HANDOFF=true`, and `handoff` is recorded with the first one's `sending_at`, before
   it is sent. Each attempt's body is built when it is sent: one sent with less than
   `QUEUE_MIN_LEFT_S` of the wait left (after 429 retries) goes without `queue`.

Each step's answer:

- a pod (`201`) ends the sequence (`pod`); queued pods round 2 made before it stay recorded (the
  refresh stops them once the claimant is settled);
- a queued pod (`202`) is recorded on the run (its id and GPU in `queued_pods`, the first also as
  `queued_pod_id`; the run is `queued` from then on), and round 2 goes on;
- an immediate step's `400` or `403` goes on to the next step; its `429` (still there after the
  client's retries) skips the remaining immediate steps and goes to round 2; any other refusal
  (401, 402, 409, a failed connection ...) ends the run `launch_failed`, mapped as before
  (`runs/errors.py` `launch_refusal`);
- a round-2 create's `400` or `403` goes on to the next; any other refusal stops round 2;
- once round 2 ended or stopped (or the budget no longer allows a create), the run is `queued` on
  the queued pods made, if any; otherwise the last refusal ends the run `launch_failed`, mapped as
  the last step's;
- an ambiguous one (timeout, 5xx, a drop after sending) is never re-sent and stops the sequence
  (a second create could make two pods): the name is looked up once in both lists and what is
  found is adopted (every queued pod under the name); otherwise the run stays as it is for
  `refresh_status` and `reconcile_cloud` to resolve (`runs/settling.py`);
- a cancel before a step's attempt (the client checks the token before every attempt) ends the
  run `launch_failed` when only refusals came before, so nothing exists; after a `202` the run
  stays `queued`. A step cancelled during the client's retries is kept with the last refusal it
  retried (a 429).

The budget starts just before the lease write: no step starts more than
`LAUNCH_SEQUENCE_BUDGET_S` after it, no immediate step more than `IMMEDIATE_STEPS_BUDGET_S`. A step
the budget no longer allows is not sent; when round 2 made no queued pod, the last answer is
mapped as the last step's, or, when nothing was sent at all, `launch_too_slow`.

A request that was sent is kept in the run's `launch_attempts`, in the same write as its outcome
(so nothing between the answer and the recorded pod id can lose a pod), then logged (`launch
step:`) with the price and speed the plan used and Runpod's status (`runs/pricing.py`); a pod
answer records the machine's facts it carries.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.runpod.bodies import CreatePod
from transcribe_ui.runpod.errors import AmbiguousCreateError, RunpodApiError
from transcribe_ui.runpod.wire import Pod, QueuedPod
from transcribe_ui.runs.adopting import Launched, look_up
from transcribe_ui.runs.errors import LaunchTooSlowError, launch_refusal
from transcribe_ui.runs.launch_walk import Checked, Launching, LaunchWalk, Refusal, Step, immediate_steps
from transcribe_ui.runs.pod_body import NewRun, create_body
from transcribe_ui.runs.pricing import LaunchStep, answer_status, pod_facts
from transcribe_ui.runs.queue_records import QueuedMade, record_queued
from transcribe_ui.runs.records import PayloadChanges, read_run, update_run
from transcribe_ui.state.store import LocalState

# What one POST gave: the pod, the queued pod, or the error (never re-sent).
type Sent = Pod | QueuedPod | RunpodApiError | CancelledError
# Gives the body of each attempt of a step as it is sent.
type BodyOf = Callable[[], CreatePod]


def request_pod(launching: Launching, run: NewRun, checked: Checked, started_at: datetime) -> Launched:
    """Send the recorded run's pod requests in order until one creates a pod or round 2 is over, and record each.

    `checked`: the checked GPUs in the plan's order; `started_at`: when the budget started. The
    time recorded as `posted_at` is read after each POST ended, so it is no earlier than the
    moment the request was sent (the settle time counts from it).

    Raises:
        LaunchRefusedError: Runpod refused the request that ended the sequence (the run is `launch_failed`).
        LaunchTooSlowError: The budget was spent before the first request (the run is `launch_failed`).
        DomainError: The key was rejected, lacks a scope, or Runpod could not be reached before
            anything was sent (the run is `launch_failed`).
        CancelledError: Cancelled before a request was sent and before any queued pod was made
            (the run is `launch_failed`; after a `202` the answer is `queued` instead).
    """
    walk = LaunchWalk(run.run_id, started_at)
    launched = _round_one(launching, run, walk, checked)
    if launched is None:
        launched = _round_two(launching, run, walk, checked)
    if launched is not None:
        return launched
    if walk.queued_pods:
        return Launched("queued", adopted=False, run=read_run(launching.state, run.run_id))
    raise _budget_spent(launching, walk)


def _round_one(launching: Launching, run: NewRun, walk: LaunchWalk, checked: Checked) -> Launched | None:
    """Send the immediate steps the budget allows until one ends the sequence; None when round 2 follows."""
    for step in immediate_steps(checked):
        if walk.allows(step, launching.clock.now()):
            launched = _request_step(launching, run, walk, step)
            if launched is not None:
                return launched
    return None


def _round_two(launching: Launching, run: NewRun, walk: LaunchWalk, checked: Checked) -> Launched | None:
    """Send the queued creates until one ends the sequence (None: round 2 is over, stopped, or out of budget)."""
    for step in walk.queued_steps(checked):
        if not walk.allows(step, launching.clock.now()):
            return None
        launched = _request_step(launching, run, walk, step)
        if launched is not None or walk.round_two_stopped:
            return launched
    return None


def end_launch_failed(state: LocalState, run_id: str, now: datetime, recorded: PayloadChanges | None = None) -> None:
    """End the run as `launch_failed`: nothing was created (`recorded`: what its ended pod request records with it)."""
    changes: dict[str, object] = {**(recorded or {}), "ended_at": now, "end_reason": "launch_failed"}
    update_run(state, run_id, now, "launch_failed", changes)


def _request_step(launching: Launching, run: NewRun, walk: LaunchWalk, step: Step) -> Launched | None:
    """Send one step and record its outcome; None when the sequence goes on (a refusal that allows it, a queued pod).

    Raises:
        CancelledError, DomainError: The step ended the launch without a pod (see `request_pod`).
    """
    option = step.option
    planned = LaunchStep.plan(run.run_id, walk.attempts, option, queued=step.queued)
    sent = _send(launching, StepBody(launching, run, walk, step, planned))
    now = launching.clock.now()
    # A cancel during the client's retries keeps the last refusal it retried (None before any attempt).
    status = planned.retried_status if isinstance(sent, CancelledError) else answer_status(sent)
    planned.answered(sent)
    walk.attempts = planned.attempts(status)
    recorded: dict[str, object] = {"launch_attempts": walk.attempts}
    if planned.sent:
        recorded["posted_at"] = now
    if isinstance(sent, CancelledError):
        logged = (planned, status)
        return _cancelled(launching.state, walk, (now, recorded), sent, logged)
    if isinstance(sent, RunpodApiError) and not isinstance(sent, AmbiguousCreateError):
        ended = _refused(launching.state, Refusal(step, sent, now), walk, recorded)
        planned.log(status)
        if ended is not None:
            raise ended
        return None
    if isinstance(sent, QueuedPod):
        made = QueuedMade(sent, step.option.gpu_type_id)
        record_queued(launching.state, (run.run_id, now), made, recorded)
        walk.queued_pods += 1
        planned.log(status)
        return None
    launched = _created(launching, (run.run_id, now), sent, recorded)
    planned.log(status)
    return launched


def _cancelled(
    state: LocalState,
    walk: LaunchWalk,
    answered: tuple[datetime, PayloadChanges],
    cancel: CancelledError,
    logged: tuple[LaunchStep, int | None],
) -> Launched:
    """Record (then log, `logged`: the step and its status) a step cancelled before its next attempt; return the launch when the run waits on queued pods.

    After a `202` the launch partly succeeded: those queued pods exist and wait (a cancelled request
    can send nothing more, so it cannot cancel them), so the run is `queued` on them and the answer
    says so; the user stops it like any other run. Before a queued pod only refusals (a 429 or a
    failed connection on this step) came: nothing exists, the run ends `launch_failed` and the
    cancel is raised.

    Raises:
        CancelledError: Nothing was created.
    """
    now, recorded = answered
    planned, status = logged
    if walk.queued_pods:
        waiting = update_run(state, walk.run_id, now, changes=recorded)
        planned.log(status)
        return Launched("queued", adopted=False, run=waiting)
    end_launch_failed(state, walk.run_id, now, recorded)
    planned.log(status)
    raise cancel


def _refused(state: LocalState, refusal: Refusal, walk: LaunchWalk, recorded: PayloadChanges) -> DomainError | None:
    """Record a refused step: the run stays as it is when the sequence goes on (None), else it ends.

    Returns the error to raise once the step is logged when the refusal ends the launch
    (`launch_refusal`; the run is then `launch_failed`). A round-2 refusal never ends it here:
    `request_pod` decides by the queued pods made once round 2 is over.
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
    sent: Pod | AmbiguousCreateError,
    recorded: PayloadChanges,
) -> Launched:
    """Record a step that created a pod, or may have made a pod or queued pod (looked up by name); the sequence ends.

    `answered`: the run id, and when the answer (or failure) arrived. Queued pods made before stay recorded.
    """
    state = launching.state
    run_id, now = answered
    if isinstance(sent, Pod):
        changes = {**recorded, "pod_id": sent.pod_id, "pod_seen": True, **pod_facts(None, sent)}
        started = update_run(state, run_id, now, "running", changes)
        return Launched("pod", adopted=False, run=started)
    update_run(state, run_id, now, changes=recorded)
    return look_up(state, launching.pods, run_id, now)


def _budget_spent(launching: Launching, walk: LaunchWalk) -> DomainError:
    """End a launch that made nothing: round 2 refused, or the budget no longer allowed a step; return its error.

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
        handoff = self.step.handoff
        return create_body(self.run, self.launching.setup, option, queued=queued, handoff=handoff)

    def record_sending(self) -> None:
        """Record that an attempt of the pod request is about to be sent (the settle time counts from the latest).

        A multi-queue run's round-2 attempt records `handoff` in the same write, so the run says so
        before any body carrying `TRANSCRIBE_HANDOFF` can have been sent.
        """
        launching = self.launching
        now = launching.clock.now()
        changes: dict[str, object] = {"sending_at": now}
        if self.step.handoff:
            changes["handoff"] = True
        update_run(launching.state, self.planned.run_id, now, changes=changes)
        self.planned.sent = True


def _send(launching: Launching, body: StepBody) -> Sent:
    """Send the step's request (the client retries a 429 or a failed connection); return its outcome."""
    try:
        return launching.pods.create(body, body.record_sending, body.planned.retrying)
    except (RunpodApiError, CancelledError) as error:
        return error
