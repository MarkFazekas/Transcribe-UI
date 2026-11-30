"""Step 5 of a job, the download: a page of the job page (architecture §3.1 "GUI" "Download"; requirements Q45).

Two tabs: Download subtitles (the choices, the plan they make and the download's progress, one
view per job, kept while the window lives so a job's choices stay) and Results (the job's
transcriptions with the Retry tick boxes). The action row has the flow's Back, Retry ticked files,
Hide or Show, the cleanups apart, and the primary Download on the right, enabled only for a plan
of the current choices without errors (else its hint says what is missing). The page binds to
the view-models and decides nothing: what a job's view shows is `state.dialog_data`, repainted
at most every `PROGRESS_REPAINT_MS` while it is visible.
"""

from typing import override

from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QStackedWidget, QTabWidget, QVBoxLayout, QWidget

from transcribe_ui.gui.action_bar import ActionBar, OnPress
from transcribe_ui.gui.download.job_view import DownloadView, ViewFactory, tab_titles, waits_for
from transcribe_ui.gui.jobs.details import JobButtons, JobTable, split_buttons
from transcribe_ui.gui.jobs.job_page import StepPage
from transcribe_ui.gui.jobs.viewmodel import JobPageModel
from transcribe_ui.gui.repaint import repaint_timer
from transcribe_ui.gui.steps.constants import DOWNLOAD_STEP
from transcribe_ui.gui.steps.flow import StepActions


class DownloadStepPage(StepPage):
    """The job's download (one view per job) and its results, and the action row with Download on the right."""

    def __init__(
        self,
        job: JobPageModel,
        views: ViewFactory,
        parent: QWidget | None = None,
    ) -> None:
        """Show `job`'s results; each job's download view (with its view-model) comes from `views`."""
        super().__init__(parent)
        self._views = views
        self.tabs = QTabWidget(self)
        self.views = QStackedWidget(self.tabs)
        self.transcriptions = JobTable(job, self.tabs)
        self.transcriptions.show_columns(DOWNLOAD_STEP)
        download_title, results_title = tab_titles()
        self.tabs.addTab(self.views, download_title)
        self.tabs.addTab(self.transcriptions, results_title)
        self.action_bar = ActionBar(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.action_bar)
        # The view of each job opened so far, by batch id.
        self.job_views: dict[str, DownloadView] = {}
        self.step_actions = StepActions()
        self._batch_id = ""
        self._timer = repaint_timer(self, self.refresh)

    @property
    def view(self) -> DownloadView | None:
        """Return the view of the job shown (None before a job is shown)."""
        return self.job_views.get(self._batch_id)

    @override
    def show_step(self, batch_id: str, actions: StepActions, *, entered: bool) -> None:
        """Show the job's download with the flow's Back and primary; an entry loads the job and the plan again."""
        self.step_actions = actions
        view = self.job_views.get(batch_id)
        created = view is None
        if view is None:
            view = self._views(batch_id, self.views)
            self.views.addWidget(view)
            self.job_views[batch_id] = view
            unsubscribe = view.model.subscribe(self._schedule)
            view.destroyed.connect(lambda _view: unsubscribe())
        other_job = batch_id != self._batch_id
        # The job and its view first: a tab change tells the activity panel which job shows.
        self._batch_id = batch_id
        self.views.setCurrentWidget(view)
        if other_job:
            # Another job starts on its download, not on the previous job's results.
            self.tabs.setCurrentWidget(self.views)
        if entered or created:
            # A view made for a step shown without being entered (a reload) loads too.
            view.model.on_open()
        self.refresh()

    @override
    def forget_job(self, batch_id: str) -> None:
        """Drop the deleted job's view; its view-model goes with it (`DownloadArea.view`)."""
        view = self.job_views.pop(batch_id, None)
        if view is None:
            return
        if batch_id == self._batch_id:
            self._batch_id = ""
        self.views.removeWidget(view)
        view.deleteLater()

    @override
    def show_job_buttons(self, buttons: JobButtons, on_press: OnPress) -> None:
        """Show the job's maintenance buttons: Retry ticked files and Hide or Show, the cleanups apart (Q48)."""
        others, destructive = split_buttons(buttons)
        self.action_bar.secondary.show_buttons(others, on_press)
        self.action_bar.destructive.show_buttons(destructive, on_press)

    def refresh(self) -> None:
        """Show the shown job's download, and Download enabled while the plan allows it."""
        self._timer.stop()
        view = self.view
        if view is None:
            self.action_bar.show_flow(self.step_actions)
            return
        shown = view.refresh()
        ready = shown.can_download
        hint = "" if ready else waits_for(shown)
        self.action_bar.show_flow(self.step_actions, ready=ready, waits_for=hint)

    @override
    def shows_entry(self, entry: object) -> bool:
        """Return whether the Download subtitles tab shows the entry, the job's download (its row then hides).

        The Results tab does not show the download's progress and Stop, so the activity panel does.
        """
        view = self.view
        shown = self.tabs.currentWidget() is self.views
        return shown and view is not None and entry is view.model.run.entry

    def shows(self, batch_id: str) -> bool:
        """Return whether the page is visible with the job `batch_id`'s download."""
        return self.isVisible() and batch_id == self._batch_id

    @override
    def showEvent(self, event: QShowEvent) -> None:
        """Repaint once shown (a hidden page does not follow the download)."""
        super().showEvent(event)
        self.refresh()

    def _schedule(self) -> None:
        if self.isVisible() and not self._timer.isActive():
            self._timer.start()
