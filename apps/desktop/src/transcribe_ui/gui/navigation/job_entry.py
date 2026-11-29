"""The open job's entry in the navigation: indented below Jobs while the Jobs page shows a job.

The Jobs page shows its list, a job's page or a job's review and upload. While it shows a job
(its page or its review), the navigation has the job's name as an entry below Jobs (the backend's
`BatchSummary.name`; its id while the job loads; "Job <name>" for screen readers, the name and
the id as tooltip), selected while the Jobs page is shown; choosing Jobs itself (a click or Enter)
goes back to the list (as All jobs does), which removes the entry. It decides nothing: the job
and its name are the ones the pages loaded.
"""

from functools import partial
from typing import TYPE_CHECKING

from transcribe_ui.gui.constants import PAGE_JOBS
from transcribe_ui.gui.navigation.view import SubEntry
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


def shown_name(jobs: "JobsPage", review: "ReviewPage", batch_id: str) -> str:
    """Return the name of the job the Jobs page shows, once its page or review loaded it; else its id."""
    names = {batch_id: batch_id}
    header = jobs.page_view.model.header
    if jobs.currentWidget() is jobs.page_view and header is not None:
        names[header.batch_id] = header.name
    detail = review.model.loader.loaded.detail
    if jobs.currentWidget() is review and detail is not None:
        summary = detail.summary
        names[summary.batch_id] = summary.name
    return names[batch_id]


def _refresh(window: "MainWindow", jobs: "JobsPage", review: "ReviewPage", *_ignored: object) -> None:
    navigation = window.pages.navigation
    batch_id = shown_job(jobs, review)
    if batch_id is None:
        navigation.show_sub_entry(PAGE_JOBS, None)
        return
    name = shown_name(jobs, review, batch_id)
    # Screen readers say what the entry is, not only the name; the tooltip adds the id.
    spoken = tr("Job {name}").format(name=name)
    entry = SubEntry(name, spoken, f"{name} ({batch_id})")
    navigation.show_sub_entry(PAGE_JOBS, entry)


def _chosen(jobs: "JobsPage", key: str) -> None:
    if key == PAGE_JOBS:
        jobs.show_list()


def install_job_entry(window: "MainWindow", jobs: "JobsPage", review: "ReviewPage") -> None:
    """Keep the open job's entry below Jobs; choosing Jobs itself shows the list.

    It follows the Jobs page's stack, and `open_job` and `open_review`, which can open another
    job on the sub-view already shown (connected after the pages' own handlers, which open it),
    and the job page's and the review's loads, which bring the job's name (also after a rename).
    """
    refresh = partial(_refresh, window, jobs, review)
    jobs.currentChanged.connect(refresh)
    jobs.page_view.model.subscribe(refresh)
    review.model.subscribe(refresh)
    signals = window.context.signals
    signals.open_job.connect(refresh)
    signals.open_review.connect(refresh)
    window.pages.navigation.page_entry_chosen.connect(partial(_chosen, jobs))
    refresh()
