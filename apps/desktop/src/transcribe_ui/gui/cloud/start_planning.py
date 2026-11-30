"""The start dialog's planning: open it, read the GPUs of the last start, plan (§3.1 "GUI"; plans/secure-gpus.md §7).

Qt-free. Opening the dialog reads the GPUs checked at the last start (`get_recent_gpus`; the
cheapest only if that fails), then plans with them (`plan_launch`). Both go on one latest-wins
channel, so a plan sent meanwhile (test mode, a GPU's box, Retry, a deleted job) wins. The
launch and its answers are `start.py`'s.
"""

import logging

from transcribe_ui.api.classes import ErrorResponse, Response
from transcribe_ui.api.constants import ERROR_CANCELLED
from transcribe_ui.gui.cloud.constants import PLAN_KEY, StartPhase, StartStep
from transcribe_ui.gui.cloud.start_form import StartForm
from transcribe_ui.gui.executor import Executor, LatestChannel
from transcribe_ui.gui.feedback import ErrorView, error_view
from transcribe_ui.gui.viewmodel import ViewModel
from transcribe_ui.runs.classes import GetRecentGpusRequest
from transcribe_ui.runs.responses import GetRecentGpusResponse, PlanLaunchResponse

logger = logging.getLogger(__name__)

# The phases in which the dialog plans again on a change (not while starting, not once closed).
_PLANNING_PHASES: frozenset[StartPhase] = frozenset(("planning", "ready"))


class StartPlanning(ViewModel):
    """The start dialog's state and its plan: what the dialog shows and the user chose, the phase, the error."""

    def __init__(self, executor: Executor) -> None:
        """Plan through `executor`; the dialog starts closed."""
        super().__init__(executor)
        self._plans = LatestChannel(executor)
        self.phase: StartPhase = "closed"
        self.form = StartForm()
        self.error: ErrorView | None = None
        # A note about a Start sent from an earlier opening of the dialog, or "".
        self.notice = ""
        # Whether the model opened the dialog itself (a Start answered with a changed plan after a close).
        self.reopened = False
        # Which request failed last (Retry sends it again), or None.
        self._failed: StartStep | None = None

    def show_dialog(self) -> None:
        """Open the dialog fresh (no test mode, the default wait), read the GPUs checked last time, then plan."""
        self.form = StartForm()
        self.error = None
        self.reopened = False
        self.phase = "planning"
        self._plans.send(PLAN_KEY, GetRecentGpusRequest(action="get_recent_gpus"), self._recalled)
        self.changed()

    def close(self) -> None:
        """Close the dialog (a question it asked goes with it); a launch in flight still reaches the run list."""
        self.phase = "closed"
        self.form.cost_question = None
        self.changed()

    def plan_again(self, *, test_mode: bool | None = None) -> None:
        """Plan again while the dialog is open and not starting: test mode changed, a job deleted, Retry."""
        same_mode = test_mode is not None and test_mode == self.form.test_mode
        if same_mode or self.phase not in _PLANNING_PHASES:
            return
        if test_mode is not None:
            self.form.test_mode = test_mode
        self._send_plan()

    def choose_gpu(self, gpu_type_id: str, *, checked: bool) -> None:
        """Check or uncheck a GPU while the dialog is open and not starting, and plan again with the new set."""
        if self.phase not in _PLANNING_PHASES:
            return
        self.form.choose_gpu(gpu_type_id, checked=checked)
        self._send_plan()

    def _send_plan(self) -> None:
        self.error = None
        self._failed = None
        self.phase = "planning"
        self._plans.send(PLAN_KEY, self.form.plan_request(), self._planned)
        self.changed()

    def _recalled(self, response: Response) -> None:
        if self.phase != "planning":
            # Closed meanwhile: nothing is planned.
            return
        if isinstance(response, GetRecentGpusResponse):
            self.form.gpu_types = response.gpu_types
        elif isinstance(response, ErrorResponse) and response.error.code != ERROR_CANCELLED:
            # The cheapest only (plans/secure-gpus.md §7): the start still works.
            logger.warning("The GPUs of the last start could not be read: %s", response.error.code)
        self._send_plan()

    def _planned(self, response: Response) -> None:
        if self.phase != "planning":
            # Closed meanwhile: this plan is not shown.
            return
        self.phase = "ready"
        if isinstance(response, PlanLaunchResponse):
            plan = response.plan
            self.form.show(plan, plan.fingerprint, changed=False)
        elif isinstance(response, ErrorResponse) and response.error.code != ERROR_CANCELLED:
            self.error = error_view(response)
            self._failed = "plan"
        self.changed()
