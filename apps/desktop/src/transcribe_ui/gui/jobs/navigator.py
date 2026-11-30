"""Which step of the open job the job page shows, and what Back, the primary and the step titles do (plan m8 §M8.14).

Qt-free. Every way to a step goes through `open_step` (the bus signal `open_step`; `open_job`
is the job's current step, `open_review` its check): the step bar's titles, the sidebar's steps,
Back, Next and the primaries. A step asked for before the job's summary has loaded opens once it
has; a step that cannot be opened (`gui/steps/flow.py`) gives way to the job's current step.
Opening the step already shown changes nothing, unless the user left the job page meanwhile:
then it is an entry again (entering the check checks the files again, T6).

After the upload (`run_upload` answered), the page moves on by itself only while the user still
looks at that job's step 3 (requirements Q41): to the job's current step by the summary loaded
after the answer (step 4 when it is ready, 5 when it only extracted subtitles, 2 when files went
back to review). A load that fails gives the request up; the page stays where it is. Progress of
the upload repaints the upload page only (it follows the tracker itself); the step header and
the action rows change only when the upload starts or stops.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from typing import Protocol

from transcribe_ui.gui.cloud.constants import RUN_SECTION
from transcribe_ui.gui.jobs.constants import OPEN_STEP_SIGNAL
from transcribe_ui.gui.jobs.viewmodel import JobPageModel
from transcribe_ui.gui.steps.constants import STEPS, UPLOAD_STEP, PrimaryKey, StepKey
from transcribe_ui.gui.steps.flow import JobFlow, StepActions, job_flow
from transcribe_ui.gui.steps.primaries import WindowState
from transcribe_ui.upload.responses import RunUploadResponse


def _step_key(step: str) -> StepKey:
    """Return the step named `step` (an unknown name: the first step, which every created job can open)."""
    return next((key for key in STEPS if key == step), STEPS[0])


class StepView(Protocol):
    """The job page as the navigator sees it."""

    def show_step(self, step: StepKey, flow: JobFlow, *, entered: bool) -> None:
        """Show `step` of the job in `flow`; `entered`: the user just came to it (the check checks again)."""

    def isVisible(self) -> bool:  # noqa: N802 -- Qt's name, which the page has
        """Return whether the page is visible."""


class Emitter(Protocol):
    """Emits a bus signal by name."""

    def emit(self, signal_name: str, *arguments: object) -> None:
        """Emit the signal `signal_name` with `arguments`."""


def _no_run() -> bool:
    return False


def _not_uploading(_batch_id: str) -> bool:
    return False


def _no_answer(_batch_id: str) -> RunUploadResponse | None:
    """Return no upload answer (the window has none until the review area is installed)."""
    no_answer: RunUploadResponse | None = None
    return no_answer


def _not_started(_batch_id: str, _step: StepKey) -> bool:
    return False


def _no_download(_batch_id: str) -> bool:
    return False


@dataclass
class JobWindow:
    """What the navigator learns from the window: a live run, the uploads, and how an upload and a download start.

    The review area sets `upload_running`, `upload_finished` and `start_upload` once it is
    installed, the download area `start_download`.
    """

    run_active: Callable[[], bool] = _no_run
    upload_running: Callable[[str], bool] = _not_uploading
    upload_finished: Callable[[str], RunUploadResponse | None] = _no_answer
    # Starts or resumes a job's upload from a step (the page of the check checks its own
    # preconditions); returns whether it started.
    start_upload: Callable[[str, StepKey], bool] = _not_started
    # Starts the download of the job its step 5 shows (the plan of its choices); returns whether it started.
    start_download: Callable[[str], bool] = _no_download
    # The upload answers already acted on, per job (an answer moves the page on once).
    seen: dict[str, RunUploadResponse | None] = field(default_factory=dict)
    # Whether each job's upload ran when last told (only a change shows the step again).
    running: dict[str, bool] = field(default_factory=dict)


class JobNavigator:
    """The shown step of the job page's job, and the actions of the flow."""

    def __init__(self, model: JobPageModel, outlet: Emitter, window: JobWindow) -> None:
        """Follow `model`'s job; signals go to `outlet`; `window` tells about runs and uploads."""
        self.model = model
        self._outlet = outlet
        self.window = window
        self.view: StepView | None = None
        self.shown: StepKey = STEPS[0]
        # A step asked for while the job loads ("": its current step), or None.
        self.requested: StepKey | str | None = None
        # The user left the job page since the shown step was entered.
        self.left = True
        # The summary the shown step was last checked against (a new one may make it unreachable).
        self._checked: object = None
        # The summary and the load error shown when the requested step was asked for.
        self._asked_with: object = None
        self._asked_error: object = None

    def flow(self) -> JobFlow:
        """Return the open job's flow as the window knows it now."""
        detail = self.model.detail
        batch_id = self.model.batch_id
        if detail is None or batch_id is None:
            return job_flow(None)
        window = self.window
        state = WindowState(run_active=window.run_active(), upload_running=window.upload_running(batch_id))
        return job_flow(detail.summary, state)

    def open_step(self, batch_id: str, step: str) -> None:
        """Show `step` of the job `batch_id` ("": its current step), loading the job first if needed."""
        same = batch_id == self.model.batch_id
        shown_now = not self.left and self.requested is None
        if same and shown_now and step == self.shown:
            return
        self.left = False
        self.requested = step
        # The summary loaded before the request: the step waits for a newer one unless it can open now.
        self._asked_with = self.model.detail if same else None
        self._asked_error = self.model.error if same else None
        self.model.open_batch(batch_id)
        if not same and self.view is not None:
            # Another job: its files (empty) while it loads.
            self.shown = STEPS[0]
            self.view.show_step(self.shown, job_flow(None), entered=False)
        # A step the summary shown so far cannot open waits for the load just sent (the job moved on:
        # after the upload, after Continue to review); the load then opens it, or the current step.
        known = same and self.model.detail is not None
        opens_now = not step or self.flow().reachable(_step_key(step))
        if known and opens_now:
            self._resolve()

    def leave(self) -> None:
        """Note that the user left the job page: opening the shown step again enters it again."""
        self.left = True

    def close(self) -> None:
        """Forget the open job (deleted)."""
        self.model.close()
        self.requested = None
        self.left = True
        self.shown = STEPS[0]

    def refresh(self) -> None:
        """Show the job again after a change (a load, a run, an upload); open a step asked for once the job loaded."""
        if self.view is None:
            return
        detail = self.model.detail
        error = self.model.error
        if self.requested is not None and error is not None and error is not self._asked_error:
            # The job could not be loaded: the request is given up, the page stays where it is.
            self.requested = None
        if self.requested is not None:
            if detail is not None and detail is not self._asked_with:
                self._resolve()
            return
        flow = self.flow()
        if detail is not None and detail is not self._checked:
            self._checked = detail
            if not flow.reachable(self.shown):
                self.shown = flow.landing
                self.view.show_step(self.shown, flow, entered=True)
                return
        self.view.show_step(self.shown, flow, entered=False)

    def go(self, step: StepKey | None) -> None:
        """Open `step` of the open job (Back, Next, a step title); None does nothing."""
        batch_id = self.model.batch_id
        if step is not None and batch_id is not None:
            self._outlet.emit(OPEN_STEP_SIGNAL, batch_id, step)

    def press(self, key: PrimaryKey) -> None:
        """Do what the shown step's primary `key` does."""
        batch_id = self.model.batch_id
        if batch_id is None:
            return
        actions: dict[PrimaryKey, Callable[[], object]] = {
            "start_transcription": partial(self._outlet.emit, "start_transcription"),
            "open_run": partial(self._outlet.emit, "open_cloud", RUN_SECTION),
            "download": partial(self.window.start_download, batch_id),
            "continue_review": partial(self.model.press, "continue_review"),
            "next": lambda: self.go(self.flow().forward(self.shown)),
        }
        action = actions.get(key)
        if action is not None:
            action()
        elif self.window.start_upload(batch_id, self.shown):
            self.go(UPLOAD_STEP)

    def upload_changed(self, batch_id: str) -> None:
        """A job's upload changed: move on once it answered, while the user still looks at its step 3."""
        window = self.window
        finished = window.upload_finished(batch_id)
        answered = finished is not None and finished is not window.seen.get(batch_id)
        window.seen[batch_id] = finished
        running = window.upload_running(batch_id)
        started_or_stopped = running != window.running.get(batch_id, False)
        window.running[batch_id] = running
        view = self.view
        watching = view is not None and view.isVisible() and not self.left
        if answered and watching and batch_id == self.model.batch_id and self.shown == UPLOAD_STEP:
            # The job's current step by the summary the answer's `batches_changed` loads.
            self.requested = ""
            self._asked_with = self.model.detail
            self._asked_error = self.model.error
            self.model.reload()
        elif answered or started_or_stopped:
            self.refresh()

    def _resolve(self) -> None:
        requested = self.requested
        self.requested = None
        flow = self.flow()
        self._checked = self.model.detail
        step = _step_key(requested) if requested else flow.landing
        if not flow.reachable(step):
            step = flow.landing
        self.shown = step
        if self.view is not None:
            self.view.show_step(step, flow, entered=True)


def flow_actions(navigator: JobNavigator, shown: StepKey, flow: JobFlow) -> StepActions:
    """Return what Back and the primary of the step page `shown` do in `flow`."""
    back = flow.back(shown)
    primary = flow.primary(shown)
    return StepActions(
        back=None if back is None else partial(navigator.go, back),
        primary=primary,
        press=None if primary is None else partial(navigator.press, primary.key),
    )
