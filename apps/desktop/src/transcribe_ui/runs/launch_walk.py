"""The launch sequence's steps and budget (plans/secure-gpus.md §5, §5a): which pod request comes next, and whether it may start.

Round 1: each checked GPU without `queue` (an immediate try; none with only the cheapest checked).
Round 2, when round 1 placed nothing: one create with `queue` per checked GPU, in the plan's order,
leaving out those whose immediate step was refused access (403: the account may not use that
GPU's pool), so a pool the key cannot use is never one the run waits for; with every one refused
so, the cheapest alone. With more than one queued create planned the run is a multi-queue run
(`handoff`): every round-2 body carries `TRANSCRIBE_HANDOFF=true` and the first pod to start claims
the run. The budget starts just before the lease write: no step starts more than
`LAUNCH_SEQUENCE_BUDGET_S` after it, no immediate step more than `IMMEDIATE_STEPS_BUDGET_S` (so slow
refusals of the dearer GPUs never use up the time of round 2, the only one that waits). An
immediate step's `400` or `403` goes on to the next step; its `429` (after the client's retries)
skips the remaining immediate steps; any other refusal ends the sequence. A round-2 create's `400`
or `403` goes on to the next; any other refusal (a full queue's `409`, a lasting `429` ...) ends
round 2 (`runs/creating.py` sends and records the steps).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from transcribe_ui.api.ports import Clock
from transcribe_ui.runpod.constants import HTTP_FORBIDDEN, HTTP_TOO_MANY_REQUESTS
from transcribe_ui.runpod.errors import RunpodApiError
from transcribe_ui.runpod.inventory import CloudSetup
from transcribe_ui.runpod.pods import PodsApi
from transcribe_ui.runs.classes import GpuOption
from transcribe_ui.runs.constants import (
    IMMEDIATE_STEPS_BUDGET_S,
    LAUNCH_SEQUENCE_BUDGET_S,
    QUEUE_MIN_LEFT_S,
    STEP_REFUSALS_GOING_ON,
)
from transcribe_ui.runs.payloads import LaunchAttempt
from transcribe_ui.state.store import LocalState

# The checked GPUs of a launch in the plan's order (the cheapest first).
type Checked = Sequence[GpuOption]


@dataclass(frozen=True)
class Launching:
    """Where a run's pod requests go and how they are recorded: the state, the pods API, the setup and the clock."""

    state: LocalState
    pods: PodsApi
    setup: CloudSetup
    clock: Clock


@dataclass(frozen=True)
class Step:
    """One pod request of the sequence: a checked GPU, as an immediate try (round 1) or a queued create (round 2)."""

    option: GpuOption
    # A round-2 create (with `queue` while enough of the wait is left).
    queued: bool
    # A round-2 create of a multi-queue run: its body carries `TRANSCRIBE_HANDOFF=true`.
    handoff: bool = False


def immediate_steps(checked: Sequence[GpuOption]) -> tuple[Step, ...]:
    """Return round 1: each checked GPU immediately; none with only the cheapest checked (round 2 tries it first anyway)."""
    if len(checked) == 1:
        return ()
    return tuple(Step(option, queued=False) for option in checked)


@dataclass
class LaunchWalk:
    """How far the sequence of one launch got: its kept steps, the last refusal, whether immediate steps may go on."""

    run_id: str
    # Just before the lease write: the budgets count from it.
    started_at: datetime
    attempts: tuple[LaunchAttempt, ...] = ()
    refused: RunpodApiError | None = None
    immediate_open: bool = True
    # The GPU type ids whose immediate step was refused access (403).
    forbidden: set[str] = field(default_factory=set)
    # Queued pods round 2 made so far (each `202`): with one, the run is `queued` whatever follows.
    queued_pods: int = 0
    # Round 2 stopped before its last create (a refusal other than 400 or 403).
    round_two_stopped: bool = False

    def queued_steps(self, checked: Sequence[GpuOption]) -> tuple[Step, ...]:
        """Return round 2: a queued create per checked GPU not refused access, in the plan's order.

        With every checked GPU refused access, the cheapest alone (its 403 then gives the key code).
        More than one create makes the run a multi-queue run (`Step.handoff`).
        """
        allowed = [option for option in checked if option.gpu_type_id not in self.forbidden]
        options = allowed or list(checked[:1])
        handoff = len(options) > 1
        return tuple(Step(option, queued=True, handoff=handoff) for option in options)

    def allows(self, step: Step, now: datetime) -> bool:
        """Return whether the budget lets this step start now."""
        elapsed_s = (now - self.started_at).total_seconds()
        if elapsed_s > LAUNCH_SEQUENCE_BUDGET_S:
            return False
        return step.queued or (self.immediate_open and elapsed_s <= IMMEDIATE_STEPS_BUDGET_S)

    def queues(self, step: Step, expires_at: datetime, now: datetime) -> bool:
        """Return whether an attempt of this step carries `queue`: a round-2 create's, while `QUEUE_MIN_LEFT_S` is left.

        Asked before every attempt (a 429 retry builds its body again), so with less of the wait left
        an attempt goes without (an immediate try only) and `expiresAt` is never sent in the past.
        """
        return step.queued and (expires_at - now).total_seconds() >= QUEUE_MIN_LEFT_S

    def goes_on(self, step: Step, error: RunpodApiError) -> bool:
        """Return whether the sequence goes on after this refusal.

        Round 1: a 400 or 403 goes on, a 429 closes the remaining immediate steps (round 2 follows),
        anything else ends the launch. Round 2: a 400 or 403 goes on to the next create; anything
        else stops round 2 (`round_two_stopped`), and the caller decides by the queued pods made so far.
        """
        self.refused = error
        status = error.status
        if step.queued:
            if status not in STEP_REFUSALS_GOING_ON:
                self.round_two_stopped = True
            return True
        if status == HTTP_FORBIDDEN:
            self.forbidden.add(step.option.gpu_type_id)
        if status == HTTP_TOO_MANY_REQUESTS:
            self.immediate_open = False
            return True
        return status in STEP_REFUSALS_GOING_ON


@dataclass(frozen=True)
class Refusal:
    """A step Runpod refused (nothing was created), and when its answer arrived."""

    step: Step
    error: RunpodApiError
    answered_at: datetime
