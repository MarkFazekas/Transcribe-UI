"""Puts the check (step 2) and the upload (step 3) into the job page; handles `open_review` and `run_upload`."""

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from transcribe_ui.gui.constants import PAGE_JOBS, STATUS_MESSAGE_MS
from transcribe_ui.gui.jobs.install import WindowOutlet
from transcribe_ui.gui.jobs.view import JobsPage
from transcribe_ui.gui.review.uploads import UploadTracker
from transcribe_ui.gui.review.view import ReviewPage, start_upload
from transcribe_ui.gui.review.viewmodel import ReviewModel
from transcribe_ui.gui.steps.constants import CHECK_STEP, UPLOAD_STEP, StepKey
from transcribe_ui.gui.upload.constants import PAST_UPLOAD_STAGES
from transcribe_ui.gui.upload.view import UploadPage

if TYPE_CHECKING:
    from transcribe_ui.gui.feedback import ErrorView
    from transcribe_ui.gui.jobs.job_page import JobPageView
    from transcribe_ui.gui.shell import MainWindow


class ReviewWindowOutlet(WindowOutlet):
    """The review page's outlet in the window: its bus, its dialogs and its status bar."""

    def show_status(self, text: str) -> None:
        """Show a short message in the status bar."""
        self._window.statusBar().showMessage(text, STATUS_MESSAGE_MS)


def _start_upload(model: ReviewModel, uploads: UploadTracker, batch_id: str, step: StepKey) -> bool:
    """Start or resume a job's upload: from the check through its page (choices applied first), else directly."""
    if step == CHECK_STEP and model.loader.batch_id == batch_id:
        return start_upload(model)
    return uploads.start(batch_id)


def _show_error(outlet: ReviewWindowOutlet, view: "ErrorView", retry: Callable[[], object]) -> None:
    outlet.show_error(view, retry)


def _past_upload(job_page: "JobPageView") -> bool:
    """Return whether the job page's job is past its upload, by its summary."""
    detail = job_page.model.detail
    return detail is not None and detail.summary.stage in PAST_UPLOAD_STAGES


def install_review(window: "MainWindow") -> ReviewPage:
    """Add the check and the upload to the job page, tell its navigator about uploads, handle the signals.

    `open_review` opens a job's check; `run_upload` starts the upload in the activity panel without
    leaving the page it came from.
    """
    context = window.context
    outlet = ReviewWindowOutlet(window)
    uploads = UploadTracker(context.activity, outlet, context.job_names.label)
    model = ReviewModel(context.executor, outlet, uploads)
    context.after_release = model.sender.after_release
    jobs = window.pages.page(PAGE_JOBS)
    if not isinstance(jobs, JobsPage):
        message = "The review page needs the Jobs page installed first."
        raise TypeError(message)
    job_page = jobs.page_view
    page = ReviewPage(model, job_page.stack)
    job_page.add_step_page(CHECK_STEP, page)
    callbacks = (partial(_show_error, outlet), partial(_past_upload, job_page))
    job_page.add_step_page(UPLOAD_STEP, UploadPage(uploads, callbacks, job_page.stack))
    navigator = job_page.navigator
    navigator.window.upload_running = uploads.busy
    navigator.window.upload_finished = uploads.finished
    navigator.window.start_upload = partial(_start_upload, model, uploads)
    uploads.subscribe(navigator.upload_changed)
    window.connect_handler("open_review", jobs.open_review)
    context.signals.open_review.connect(lambda _batch_id: window.pages.show_page(PAGE_JOBS))
    window.connect_handler("run_upload", uploads.start)
    context.signals.batches_changed.connect(model.on_batches_changed)
    return page
