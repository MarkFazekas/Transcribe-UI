"""The open job's entry in the navigation: indented below Jobs while the Jobs page shows a job.

The Jobs page shows its list, a job's page or a job's review and upload. While it shows a job
(its page or its review), the navigation has the job's id as an entry below Jobs ("Job <id>" for
screen readers), selected while the Jobs page is shown; choosing Jobs itself (a click or Enter)
goes back to the list (as All jobs does), which removes the entry. It decides nothing: the job
is the one the pages opened.
"""

from functools import partial
from typing import TYPE_CHECKING

from transcribe_ui.gui.constants import PAGE_JOBS
from transcribe_ui.i18n.catalog import tr

if TYPE_CHECKING:
    from transcribe_ui.gui.jobs.view import JobsPage
    from transcribe_ui.gui.review.view import ReviewPage
    from transcribe_ui.gui.shell import MainWindow


def shown_job(jobs: "JobsPage", review: "ReviewPage") -> str | None:
    """Return the id of the job the Jobs page shows (its page or its review), or None on the list."""
    shown = jobs.currentWidget()
    if shown is jobs.page_view:
        return jobs.page_view.model.batch_id
    if shown is review:
        return review.model.loader.batch_id
    return None


def _refresh(window: "MainWindow", jobs: "JobsPage", review: "ReviewPage", *_ignored: object) -> None:
    batch_id = shown_job(jobs, review)
    # Screen readers say what the entry is, not only the id.
    spoken = ""
    if batch_id is not None:
        spoken = tr("Job {batch_id}").format(batch_id=batch_id)
    window.pages.navigation.show_sub_entry(PAGE_JOBS, batch_id, spoken)


def _chosen(jobs: "JobsPage", key: str) -> None:
    if key == PAGE_JOBS:
        jobs.show_list()


def install_job_entry(window: "MainWindow", jobs: "JobsPage", review: "ReviewPage") -> None:
    """Keep the open job's entry below Jobs; choosing Jobs itself shows the list.

    It follows the Jobs page's stack, and `open_job` and `open_review`, which can open another
    job on the sub-view already shown (connected after the pages' own handlers, which open it).
    """
    refresh = partial(_refresh, window, jobs, review)
    jobs.currentChanged.connect(refresh)
    signals = window.context.signals
    signals.open_job.connect(refresh)
    signals.open_review.connect(refresh)
    window.pages.navigation.page_entry_chosen.connect(partial(_chosen, jobs))
    refresh()
