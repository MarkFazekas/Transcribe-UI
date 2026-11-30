"""The Jobs page: the jobs list (`list_view.py`) or the job page (`job_page.py`) (architecture §3.1 "GUI")."""

from PySide6.QtWidgets import QWidget

from transcribe_ui.gui.jobs.header import OnRename
from transcribe_ui.gui.jobs.job_page import JobPageView
from transcribe_ui.gui.jobs.list_view import JobsListView
from transcribe_ui.gui.jobs.navigator import JobNavigator
from transcribe_ui.gui.jobs.viewmodel import JobPageModel, JobsListModel
from transcribe_ui.gui.stacks import PageStack


class JobsPage(PageStack):
    """The Jobs page: the list, or one job's page (the job stays open while the list shows)."""

    def __init__(
        self,
        list_model: JobsListModel,
        page_model: JobPageModel,
        navigator: JobNavigator,
        on_rename: OnRename,
        parent: QWidget | None = None,
    ) -> None:
        """Start on the list; a job's Rename calls `on_rename` (`JobCommands.rename`)."""
        super().__init__(parent)
        self.list_view = JobsListView(list_model, self)
        self.page_view = JobPageView(page_model, navigator, on_rename, self)
        self.add_page(self.list_view)
        self.add_page(self.page_view)

    def open_step(self, batch_id: str, step: str) -> None:
        """Show a step of a job ("": its current step), loading the job.

        A half-typed name is gone when another job opens or the job opens again from the list; a
        visit to another page (Cloud) keeps it.
        """
        page = self.page_view
        if page.model.batch_id != batch_id or self.currentWidget() is self.list_view:
            page.header.name.leave()
        self.setCurrentWidget(page)
        page.navigator.open_step(batch_id, step)

    def open_job(self, batch_id: str) -> None:
        """Show a job at its current step."""
        self.open_step(batch_id, "")

    def open_review(self, batch_id: str) -> None:
        """Show a job's check."""
        self.open_step(batch_id, "check")

    def show_list(self) -> None:
        """Show the list; the open job stays open (its entry in the navigation stays)."""
        self.setCurrentWidget(self.list_view)

    def close_job(self, batch_id: str) -> None:
        """The job `batch_id` was deleted: close it if it is open, the step pages forget it, and show the list."""
        for step_page in self.page_view.stack.pages.values():
            step_page.forget_job(batch_id)
        if self.page_view.model.batch_id == batch_id:
            self.page_view.navigator.close()
            self.page_view.header.name.leave()
        self.show_list()
