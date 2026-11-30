"""Step 3 of a job: the audio extraction and the upload, with the file it is at and that file's phase (requirements T7).

Binds to the upload tracker (`gui/review/uploads.py`) and decides nothing: the texts and bars come
from `upload_lines`. Stop sits on the left of the action row; the flow's primary (Resume upload)
shows on the right whenever the upload does not run. The page repaints at most every
`PROGRESS_REPAINT_MS` while it is visible.
"""

from collections.abc import Callable
from functools import partial
from typing import override

from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QLabel, QProgressBar, QVBoxLayout, QWidget

from transcribe_ui.gui.action_bar import ActionBar, BarButton
from transcribe_ui.gui.dialogs import keep_space, wrapped_label
from transcribe_ui.gui.feedback import ErrorView
from transcribe_ui.gui.jobs.job_page import StepPage
from transcribe_ui.gui.repaint import repaint_timer
from transcribe_ui.gui.review.uploads import UploadTracker
from transcribe_ui.gui.steps.flow import StepActions
from transcribe_ui.gui.upload.constants import DETAILS_KEY, PERCENT, STOP_KEY
from transcribe_ui.gui.upload.display import upload_lines
from transcribe_ui.i18n.catalog import tr

# Opens the error dialog with the error of the upload and what its Retry does.
type ShowError = Callable[[ErrorView, Callable[[], object]], object]
# Returns whether the job's summary is past the upload.
type IsComplete = Callable[[], bool]


# A bar's value and its total (None: a busy bar).
type Done = tuple[int, int] | None


class ProgressLine(QWidget):
    """A text above its bar; while the upload runs it keeps its space when hidden, so the texts do not move."""

    def __init__(self, parent: QWidget) -> None:
        """Start empty."""
        super().__init__(parent)
        self.label = QLabel(self)
        self.progress = QProgressBar(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.label)
        layout.addWidget(self.progress)

    def show_line(self, text: str, done: Done, *, running: bool) -> None:
        """Show `text` and the bar at (done, total); None: a busy bar. "" hides the line (keeping its space while running)."""
        keep_space(self, kept=running)
        self.setVisible(bool(text))
        self.label.setText(text)
        if done is None:
            self.progress.setRange(0, 0)
            return
        count, total = done
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(count)


class UploadPage(StepPage):
    """The job's upload: its state, the file it is at and that file's phase; Stop, Details, and the flow's primary."""

    def __init__(
        self,
        uploads: UploadTracker,
        callbacks: tuple[ShowError, IsComplete],
        parent: QWidget | None = None,
    ) -> None:
        """Follow `uploads`; `callbacks`: Details opens the error (its Retry resumes), and whether the job is past the upload."""
        super().__init__(parent)
        self._uploads = uploads
        show_error, complete = callbacks
        self._show_error = show_error
        self._complete = complete
        self._batch_id = ""
        self.state = wrapped_label("", self)
        self.file_line = ProgressLine(self)
        self.phase_line = ProgressLine(self)
        self.action_bar = ActionBar(self)
        self.step_actions = StepActions()
        self._lines = upload_lines(None)
        self._lay_out()
        self._timer = repaint_timer(self, self.refresh)
        uploads.subscribe(self._changed)

    @override
    def show_step(self, batch_id: str, actions: StepActions, *, entered: bool) -> None:
        """Show the job's upload with the flow's Back and primary."""
        self._batch_id = batch_id
        self.step_actions = actions
        self.refresh()

    @override
    def shows_entry(self, entry: object) -> bool:
        """Return whether the entry is the shown job's upload (its row hides while the page shows it)."""
        status = self._uploads.status(self._batch_id) if self._batch_id else None
        return status is not None and entry is status.entry

    def refresh(self) -> None:
        """Show the upload's state, its file and phase, and the buttons that apply."""
        status = self._uploads.status(self._batch_id) if self._batch_id else None
        lines = upload_lines(status, complete=self._complete())
        self._lines = lines
        self.state.setText(lines.state)
        files = None if lines.files_total is None else (lines.files_done, lines.files_total)
        self.file_line.show_line(lines.file_line, files, running=lines.running)
        percent = None if lines.phase_percent is None else (lines.phase_percent, PERCENT)
        self.phase_line.show_line(lines.phase_line, percent, running=lines.running)
        shown = []
        if lines.can_stop:
            shown.append(BarButton(STOP_KEY, tr("Stop")))
        if lines.error is not None:
            shown.append(BarButton(DETAILS_KEY, tr("Details")))
        self.action_bar.secondary.show_buttons(tuple(shown), self._press)
        self.action_bar.show_flow(self.step_actions)

    @override
    def showEvent(self, event: QShowEvent) -> None:
        """Repaint once shown (a hidden page does not follow the progress)."""
        super().showEvent(event)
        self.refresh()

    def _lay_out(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (self.state, self.file_line, self.phase_line):
            layout.addWidget(widget)
        layout.addStretch()
        layout.addWidget(self.action_bar)

    def _changed(self, batch_id: str) -> None:
        shown = batch_id == self._batch_id and self.isVisible()
        if shown and not self._timer.isActive():
            self._timer.start()

    def _press(self, key: str) -> None:
        if key == STOP_KEY:
            self._uploads.cancel(self._batch_id)
        elif self._lines.error is not None:
            resume = partial(self._uploads.start, self._batch_id)
            self._show_error(self._lines.error, resume)
