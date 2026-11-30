"""Puts the download into the window: step 5 of the job page, and its reload on `batches_changed`.

It also adds the section of other computers' jobs (`others_view.py`) to the Cloud page: those
jobs are in the cloud, and the page is where an installation without a Runpod key follows the
cloud too. An adopted job's check of the cloud is the page's Refresh now.
"""

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QWidget

from transcribe_ui.gui.constants import PAGE_JOBS
from transcribe_ui.gui.download.chooser import FileChooser, QtFileChooser
from transcribe_ui.gui.download.job_view import DownloadView
from transcribe_ui.gui.download.others_install import add_other_jobs
from transcribe_ui.gui.download.outlet import PageOutlet, QtDeferral
from transcribe_ui.gui.download.view import DownloadStepPage
from transcribe_ui.gui.download.viewmodel import DownloadModel
from transcribe_ui.gui.jobs.view import JobsPage
from transcribe_ui.gui.steps.constants import DOWNLOAD_STEP

if TYPE_CHECKING:
    from transcribe_ui.gui.shell import MainWindow


class DownloadArea(QObject):
    """The jobs' downloads of the window: one view-model per job, kept so a job's step 5 keeps its choices."""

    def __init__(self, window: "MainWindow", chooser: FileChooser) -> None:
        """Bind to `window`; the file dialogs come from `chooser`."""
        super().__init__(window)
        self._window = window
        # Asks for folders and files (tests answer it).
        self.chooser = chooser
        self.outlet = PageOutlet(window)
        self.page: DownloadStepPage | None = None

    def view(self, batch_id: str, parent: QWidget) -> DownloadView:
        """Return a new download view of the job `batch_id` with its view-model (the page keeps both)."""
        context = self._window.context
        # Owns the plan's delay timer until the view does (it then goes with the view).
        owner = QObject(self)
        deferral = QtDeferral(owner)
        model = DownloadModel(context.executor, context.activity, self.outlet, batch_id, deferral)
        view = DownloadView(model, self.chooser, parent)
        owner.setParent(view)
        # The view goes when its job was deleted: its view-model stops following the activity panel.
        view.destroyed.connect(lambda _view: model.run.close())
        return view

    def start(self, batch_id: str) -> bool:
        """Start the download of the job step 5 shows (Download, the page's primary); return whether it started."""
        page = self.page
        view = None if page is None else page.view
        shown = page is not None and page.shows(batch_id)
        return shown and view is not None and view.model.download()

    def on_batches_changed(self, batch_ids: object) -> None:
        """Reload the job's download while its step 5 shows (another job's loads again when its step opens)."""
        page = self.page
        view = None if page is None else page.view
        if page is not None and page.isVisible() and view is not None:
            view.model.on_batches_changed(batch_ids)


def install_download(window: "MainWindow", chooser: FileChooser | None = None) -> DownloadArea:
    """Add the download to the job page as step 5, reload it on `batches_changed`, list other computers' jobs."""
    area = DownloadArea(window, QtFileChooser() if chooser is None else chooser)
    jobs = window.pages.page(PAGE_JOBS)
    if not isinstance(jobs, JobsPage):
        message = "The download needs the Jobs page installed first."
        raise TypeError(message)
    job_page = jobs.page_view
    page = DownloadStepPage(job_page.model, area.view, job_page.stack)
    area.page = page
    job_page.add_step_page(DOWNLOAD_STEP, page)
    job_page.navigator.window.start_download = area.start
    # The download's row in the activity panel hides only while the Download subtitles tab shows it.
    focus = window.context.activity.focus
    page.tabs.currentChanged.connect(lambda _index: focus.moved())
    window.context.signals.batches_changed.connect(area.on_batches_changed)
    add_other_jobs(window)
    return area
