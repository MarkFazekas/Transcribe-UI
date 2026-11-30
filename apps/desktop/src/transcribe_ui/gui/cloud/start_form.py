"""What the start dialog shows and the user chose: the plan, the GPUs, test mode, the wait (Qt-free).

A changed plan comes back inside the launch's `needs_confirmation`: its details hold the plan,
and its `set_to` the fingerprint the next Start confirms. A checked GPU more than 30% above the
cheapest comes back as the cost question (`launch_gpu_cost` alone), whose `set_to` Start anyway
sends as `confirm_gpu_cost` (plans/secure-gpus.md §7).
"""

import logging
from dataclasses import dataclass

from pydantic import ValidationError

from transcribe_ui.api.classes import Confirmation, NeedsConfirmation
from transcribe_ui.gui.cloud.constants import PLAN_DETAIL, WAIT_STEP_S
from transcribe_ui.gui.cloud.gpu_display import hours_of, wait_hours
from transcribe_ui.gui.cloud.plan_display import PlanView, plan_view
from transcribe_ui.i18n.texts import code_text
from transcribe_ui.runs.classes import LaunchPlan, LaunchWorkerRequest, PlanLaunchRequest, WaitBounds
from transcribe_ui.runs.constants import (
    CONFIRM_FINGERPRINT_FIELD,
    CONFIRM_GPU_COST_FIELD,
    CONFIRMATION_GPU_COST,
    WAIT_DEFAULT_S,
)

logger = logging.getLogger(__name__)


def asked_plan(response: NeedsConfirmation) -> tuple[LaunchPlan, str] | None:
    """Return the plan a launch confirmation asks for and its fingerprint (None, logged, if it has none)."""
    for asked in response.confirmations:
        if asked.field == CONFIRM_FINGERPRINT_FIELD and isinstance(asked.set_to, str):
            return _plan_of(asked)
    logger.error("The launch confirmation names no fingerprint")
    return None


@dataclass(frozen=True)
class CostQuestion:
    """The cost question of a Start: its text, and the value Start anyway confirms it with."""

    message: str
    confirm: str


def cost_question(response: NeedsConfirmation) -> CostQuestion | None:
    """Return the cost question when it is the only thing a launch asks (else None: the plan changed too)."""
    asked = response.confirmations
    if len(asked) != 1:
        return None
    question = asked[0]
    confirm = question.set_to
    if (
        question.code != CONFIRMATION_GPU_COST
        or question.field != CONFIRM_GPU_COST_FIELD
        or not isinstance(confirm, str)
    ):
        return None
    message = code_text("confirmation", question.code, question.details, question.message)
    return CostQuestion(message, confirm)


def _plan_of(asked: Confirmation) -> tuple[LaunchPlan, str] | None:
    try:
        plan = LaunchPlan.model_validate(asked.details.get(PLAN_DETAIL))
    except ValidationError:
        logger.exception("The launch confirmation does not hold a plan")
        return None
    return plan, str(asked.set_to)


@dataclass
class StartForm:
    """What the start dialog shows and the user chose: the plan, test mode, the wait for a machine."""

    plan: LaunchPlan | None = None
    view: PlanView | None = None
    test_mode: bool = False
    # The GPU type ids checked (the cheapest included once a plan is shown), in the plan's order.
    gpu_types: tuple[str, ...] = ()
    wait_s: int = WAIT_DEFAULT_S
    # Whether the shown plan replaced the one the user saw at the last Start.
    plan_changed: bool = False
    # The fingerprint Start confirms: the plan's, or the `set_to` of the confirmation of a changed plan.
    fingerprint: str | None = None
    # Whether the user chose the wait (else the default the backend names applies).
    wait_chosen: bool = False
    # The cost question of the last Start while the dialog asks it, else None.
    cost_question: CostQuestion | None = None

    @property
    def wait_bounds(self) -> WaitBounds:
        """Return the bounds of the wait for a machine (the backend's, from the plan)."""
        return WaitBounds() if self.plan is None else self.plan.wait

    def wait_hours(self) -> tuple[int, int]:
        """Return the least and the most whole hours of waiting the dialog offers."""
        return wait_hours(self.wait_bounds)

    @property
    def hours(self) -> int:
        """Return the chosen wait for a machine in whole hours."""
        return hours_of(self.wait_s, self.wait_bounds)

    def choose_hours(self, hours: int) -> None:
        """Choose how many whole hours Runpod may wait for a free machine."""
        self.wait_s = hours * WAIT_STEP_S
        self.wait_chosen = True

    def choose_gpu(self, gpu_type_id: str, *, checked: bool) -> None:
        """Check or uncheck a GPU (kept in the plan's order; the plan request then asks for the new set)."""
        chosen = set(self.gpu_types)
        if checked:
            chosen.add(gpu_type_id)
        else:
            chosen.discard(gpu_type_id)
        options = () if self.plan is None else self.plan.gpu_options
        order = [option.gpu_type_id for option in options]
        self.gpu_types = tuple(gpu for gpu in order if gpu in chosen)

    def plan_request(self) -> PlanLaunchRequest:
        """Return the plan request as the dialog is set now."""
        return PlanLaunchRequest(action="plan_launch", test_mode=self.test_mode, gpu_types=self.gpu_types)

    def launch_request(self, confirm_gpu_cost: str | None = None) -> LaunchWorkerRequest:
        """Return the launch request as the dialog is set now (confirming the plan shown; the cost question too)."""
        return LaunchWorkerRequest(
            action="launch_worker",
            wait_s=self.wait_s,
            test_mode=self.test_mode,
            gpu_types=self.gpu_types,
            remember=True,
            confirm_fingerprint=self.fingerprint,
            confirm_gpu_cost=confirm_gpu_cost,
        )

    def show(self, plan: LaunchPlan, fingerprint: str, *, changed: bool) -> None:
        """Show a plan (`changed`: it replaces the one confirmed); keep the chosen wait while it fits."""
        self.plan = plan
        self.view = plan_view(plan)
        self.test_mode = plan.test_mode
        checked = [option for option in plan.gpu_options if option.checked]
        self.gpu_types = tuple(option.gpu_type_id for option in checked)
        self.fingerprint = fingerprint
        self.plan_changed = changed
        bounds = plan.wait
        if not self.wait_chosen or not bounds.min_s <= self.wait_s <= bounds.max_s:
            self.wait_s = hours_of(bounds.default_s, bounds) * WAIT_STEP_S
