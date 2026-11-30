"""The launch sequence's steps and budget (plans/secure-gpus.md §5): which pod request comes next, and whether it may start.

The steps: each checked GPU without `queue` (an immediate try; none with only the cheapest
checked), then one with `queue`: the first checked GPU whose immediate step was not refused
access (403: the account may not use that GPU's pool), so a pool the key cannot use is not the one
the run waits for; with every one refused so, the cheapest. The budget starts just before the lease write: no
step starts more than `LAUNCH_SEQUENCE_BUDGET_S` after it, no immediate step more than
`IMMEDIATE_STEPS_BUDGET_S` (so slow refusals of the dearer GPUs never use up the time of the queued
step, the only one that waits). An immediate step's `400` or `403` goes on to the next step; its
`429` (after the client's retries) skips the remaining immediate steps; any other refusal, and the
last step's, ends the sequence (`runs/creating.py` sends and records the steps).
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


@dataclass(frozen=True)
class Launching:
    """Where a run's pod requests go and how they are recorded: the state, the pods API, the setup and the clock."""

    state: LocalState
    pods: PodsApi
    setup: CloudSetup
    clock: Clock


@dataclass(frozen=True)
class Step:
    """One pod request of the sequence: a checked GPU, as an immediate try or as the last (queued) step."""

    # The GPU of an immediate step; the cheapest for the last step.
    option: GpuOption
    last: bool
    # The last step's candidates in the plan's order (the checked GPUs); empty for an immediate step.
    candidates: tuple[GpuOption, ...] = ()


def launch_steps(checked: Sequence[GpuOption]) -> tuple[Step, ...]:
    """Return the sequence: each checked GPU immediately (with more than one checked), then the queued step."""
    immediate = [Step(option, last=False) for option in checked]
    if len(immediate) == 1:  # only the cheapest: the queued step tries it first anyway
        immediate.clear()
    queued = Step(checked[0], last=True, candidates=tuple(checked))
    return (*immediate, queued)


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

    def option(self, step: Step) -> GpuOption:
        """Return the GPU the step asks for: its own; for the last step the first checked one not refused access.

        With every checked GPU refused access, the cheapest (its 403 then gives the key code).
        """
        allowed = [option for option in step.candidates if option.gpu_type_id not in self.forbidden]
        return allowed[0] if allowed else step.option

    def allows(self, step: Step, now: datetime) -> bool:
        """Return whether the budget lets this step start now."""
        elapsed_s = (now - self.started_at).total_seconds()
        if elapsed_s > LAUNCH_SEQUENCE_BUDGET_S:
            return False
        return step.last or (self.immediate_open and elapsed_s <= IMMEDIATE_STEPS_BUDGET_S)

    def queues(self, step: Step, expires_at: datetime, now: datetime) -> bool:
        """Return whether an attempt of this step carries `queue`: the last step's, while `QUEUE_MIN_LEFT_S` is left.

        Asked before every attempt (a 429 retry builds its body again), so with less of the wait left
        an attempt goes without (an immediate try only) and `expiresAt` is never sent in the past.
        """
        return step.last and (expires_at - now).total_seconds() >= QUEUE_MIN_LEFT_S

    def goes_on(self, step: Step, error: RunpodApiError) -> bool:
        """Return whether the sequence goes on after this refusal (a 429 closes the remaining immediate steps)."""
        self.refused = error
        if step.last:
            return False
        if error.status == HTTP_FORBIDDEN:
            self.forbidden.add(step.option.gpu_type_id)
        if error.status == HTTP_TOO_MANY_REQUESTS:
            self.immediate_open = False
            return True
        return error.status in STEP_REFUSALS_GOING_ON


@dataclass(frozen=True)
class Refusal:
    """A step Runpod refused (nothing was created), and when its answer arrived."""

    step: Step
    error: RunpodApiError
    answered_at: datetime
