"""The review page: step 2 of a job, the check (architecture §3.1 "GUI" "Check").

Binds the widgets to `ReviewModel` and decides nothing: rows, texts and button states are display
data, and a click calls the view-model. Each entry into the step checks the files again (the job
page's navigator says when); the tables show only while they have rows, and the status line above
them sums the check up. The action row has the flow's Back and its primary, Start upload (or
Resume upload), enabled once the check finished with nothing left to choose or to apply. The page repaints at most every `PROGRESS_REPAINT_MS`,
and only while it is visible (a hidden page repaints once when it is shown again); it tells the
view-model when it is shown or hidden, so a hidden page sends nothing.
"""

from typing import override

from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import QHBoxLayout, QTabWidget, QVBoxLayout, QWidget

from transcribe_ui.gui.action_bar import ActionBar
from transcribe_ui.gui.jobs.job_page import StepPage
from transcribe_ui.gui.repaint import repaint_timer
from transcribe_ui.gui.review.constants import APPLY_KEY, DISCARD_KEY, REMOVE_KEY, TABS, UPLOAD_PRIMARIES, ReviewTab
from transcribe_ui.gui.review.display import tab_title
from transcribe_ui.gui.review.header import ReviewControls, ReviewHeader
from transcribe_ui.gui.review.status import buttons
from transcribe_ui.gui.review.table import ReviewTableModel
from transcribe_ui.gui.review.viewmodel import ReviewModel
from transcribe_ui.gui.review.widgets import ReviewTable, action_button
from transcribe_ui.gui.steps.flow import StepActions
from transcribe_ui.i18n.catalog import tr


def start_upload(model: ReviewModel) -> bool:
    """Start or resume the job's upload; when the job does not allow it now, say why in the status bar."""
    state = buttons(model)
    if not state.upload_ready:
        model.outlet.show_status(state.hint or tr("The upload cannot start now."))
        return False
    return model.upload()


class ReviewTabs(QTabWidget):
    """The embedded-subtitle view (with "Transcribe all shown" and "Extract all shown"), the track view and the files that need attention."""

    def __init__(self, model: ReviewModel, parent: QWidget) -> None:
        """Bind to `model`."""
        super().__init__(parent)
        self._model = model
        editor = model.editor
        self.tables: dict[ReviewTab, ReviewTable] = {}
        for tab in TABS:
            self.tables[tab] = ReviewTable(ReviewTableModel(model, tab, self), self)
        self.transcribe_button = action_button(tr("Transcribe all shown"), editor.transcribe_shown, self)
        self.extract_button = action_button(tr("Extract all shown"), editor.extract_shown, self)
        self.addTab(self._subtitles_page(), "")
        self.addTab(self.tables["tracks"], "")
        self.addTab(self.tables["attention"], "")

    def refresh(self) -> None:
        """Show each table's rows and count."""
        state = buttons(self._model)
        batch_id = self._model.loader.batch_id
        counts = []
        for index, tab in enumerate(TABS):
            count = self.tables[tab].show_rows(batch_id, editable=state.choose_enabled)
            self.setTabText(index, tab_title(tab, count))
            # Only a view with rows shows; the status line above sums up the rest.
            self.setTabVisible(index, count > 0)
            counts.append(count)
        self.setVisible(any(counts))
        self.transcribe_button.setEnabled(state.bulk_enabled)
        self.extract_button.setEnabled(state.bulk_enabled)

    def _subtitles_page(self) -> QWidget:
        """Return the embedded-subtitle view with its buttons that choose for every row shown."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        line = QHBoxLayout()
        line.addWidget(self.transcribe_button)
        line.addWidget(self.extract_button)
        line.addStretch()
        layout.addLayout(line)
        layout.addWidget(self.tables["subtitles"])
        return page


class ReviewActions(ActionBar):
    """The check's row: Back; Apply, Discard and Remove ticked files; Start upload on the right, with the hint."""

    def __init__(self, model: ReviewModel, parent: QWidget) -> None:
        """Bind to `model`."""
        super().__init__(parent)
        self._model = model
        self.step_actions = StepActions()
        group = self.secondary
        self.apply_button = group.add_fixed(APPLY_KEY, tr("Apply choices"), model.commands.apply)
        self.discard_button = group.add_fixed(DISCARD_KEY, tr("Discard changes"), model.editor.discard)
        self.remove_button = group.add_fixed(
            REMOVE_KEY, tr("Remove ticked files from the job"), model.commands.remove_ticked
        )
        self.remove_button.setToolTip(tr("Tick the files to remove in the tables above."))

    def refresh(self) -> None:
        """Show the buttons that apply now, enabled while their precondition holds, the flow's primary and the hint."""
        state = buttons(self._model)
        self.apply_button.setVisible(state.apply_shown)
        self.apply_button.setEnabled(state.apply_enabled)
        self.discard_button.setVisible(state.apply_shown)
        self.remove_button.setVisible(state.remove_shown)
        self.remove_button.setEnabled(state.remove_enabled)
        primary = self.step_actions.primary
        # Only the upload waits for the check; Next (a read-only check) never does.
        uploads = primary is not None and primary.key in UPLOAD_PRIMARIES
        ready = state.upload_ready or not uploads
        waits_for = state.hint if uploads else ""
        self.show_flow(self.step_actions, ready=ready, waits_for=waits_for)


class ReviewPage(StepPage):
    """The check of a job: its status and filters, the views that have rows, the action row."""

    def __init__(self, model: ReviewModel, parent: QWidget | None = None) -> None:
        """Bind to `model`."""
        super().__init__(parent)
        self.model = model
        self.header = ReviewHeader(model, self)
        self.controls = ReviewControls(model, self)
        self.tabs = ReviewTabs(model, self)
        self.action_row = ReviewActions(model, self)
        self.action_bar = self.action_row
        self._lay_out()
        self._timer = repaint_timer(self, self.refresh)
        model.subscribe(self._schedule)
        self.refresh()

    def refresh(self) -> None:
        """Show the model's state (a hidden page waits until it is shown)."""
        if not self.isVisible():
            return
        self.header.refresh()
        self.controls.refresh()
        self.tabs.refresh()
        self.action_row.refresh()

    @override
    def show_step(self, batch_id: str, actions: StepActions, *, entered: bool) -> None:
        """Show the job's check with the flow's Back and primary; an entry checks the files again."""
        self.action_row.step_actions = actions
        if entered or batch_id != self.model.loader.batch_id:
            self.model.open_batch(batch_id)
        self.refresh()

    @override
    def showEvent(self, event: QShowEvent) -> None:
        """Load the job if it changed while hidden, and repaint."""
        super().showEvent(event)
        if not event.spontaneous():
            self.model.visibility_changed(shown=True)
            self.refresh()

    @override
    def hideEvent(self, event: QHideEvent) -> None:
        """Stop the review while hidden."""
        super().hideEvent(event)
        if not event.spontaneous():
            self.model.visibility_changed(shown=False)

    def _lay_out(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (self.header, self.controls, self.tabs):
            layout.addWidget(widget, 1 if widget is self.tabs else 0)
        layout.addStretch()
        layout.addWidget(self.action_row)

    def _schedule(self) -> None:
        if self.isVisible() and not self._timer.isActive():
            self._timer.start()
