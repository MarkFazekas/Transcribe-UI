"""The jobs below Jobs in the navigation, and the open job's five steps below it (requirements Q37 b, T3).

Every unfinished job (any phase before `downloaded` and `cleaned`, not hidden) is an entry below
Jobs, by its display name, in the list's order (newest first); the open job is listed too when it
is finished or hidden, and it has its steps below it (`gui/steps/flow.py`: a step that cannot be
opened is disabled, with the reason as tooltip). Choosing a job opens it at its current step
(and so expands it); choosing a step opens that step. While the Jobs page shows the open job, its
shown step is selected; while it shows the list, the Jobs entry is. Finished jobs stay reachable
through the list. It decides nothing: the jobs are the list's, the steps the open job's flow.
"""

from functools import partial
from typing import TYPE_CHECKING

from transcribe_ui.batches.responses import BatchSummary
from transcribe_ui.gui.constants import PAGE_JOBS
from transcribe_ui.gui.job_names import job_tooltip
from transcribe_ui.gui.navigation.constants import STEP_LEVEL
from transcribe_ui.gui.navigation.view import SubEntry, Target
from transcribe_ui.gui.steps.constants import FINISHED_PHASES
from transcribe_ui.gui.steps.view import step_text
from transcribe_ui.i18n.catalog import tr

if TYPE_CHECKING:
    from transcribe_ui.gui.jobs.view import JobsPage
    from transcribe_ui.gui.shell import MainWindow


def listed(summary: BatchSummary) -> bool:
    """Return whether a job has its own entry below Jobs: unfinished and not hidden."""
    return summary.phase not in FINISHED_PHASES and not summary.hidden


def _listed_or_open(summary: BatchSummary, open_id: str | None) -> bool:
    return listed(summary) or summary.batch_id == open_id


def _job_entry(batch_id: str, name: str) -> SubEntry:
    # Screen readers say what the entry is, not only the name; the tooltip adds the id (once named).
    spoken = tr("Job {name}").format(name=name)
    return SubEntry((batch_id, ""), name, spoken, job_tooltip(name, batch_id))


def job_entries(jobs: "JobsPage") -> tuple[SubEntry, ...]:
    """Return the entries below Jobs: the unfinished jobs, and the open job with its steps."""
    page = jobs.page_view
    open_id = page.model.batch_id
    header = page.model.header
    every = jobs.list_view.model.summaries
    summaries = [summary for summary in every if _listed_or_open(summary, open_id)]
    names = {summary.batch_id: summary.name for summary in summaries}
    order = [summary.batch_id for summary in summaries]
    if open_id is not None and open_id not in names:
        order.append(open_id)
    if open_id is not None and header is not None:
        names[open_id] = header.name
    entries: list[SubEntry] = []
    for batch_id in order:
        entries.append(_job_entry(batch_id, names.get(batch_id, batch_id)))
        if batch_id == open_id:
            entries.extend(_step_entries(jobs, batch_id))
    return tuple(entries)


def _step_entries(jobs: "JobsPage", batch_id: str) -> list[SubEntry]:
    flow = jobs.page_view.navigator.flow()
    steps = []
    for step in flow.steps:
        text = step_text(step)
        tooltip = text if step.reachable else f"{text}: {step.hint}"
        target = (batch_id, step.key)
        entry = SubEntry(target, text, text, tooltip, level=STEP_LEVEL, enabled=step.reachable)
        steps.append(entry)
    return steps


def selected_target(jobs: "JobsPage") -> Target | None:
    """Return the entry selected while Jobs is: the open job's shown step while its page shows, else None."""
    page = jobs.page_view
    batch_id = page.model.batch_id
    if jobs.currentWidget() is not page or batch_id is None:
        return None
    return (batch_id, page.navigator.shown)


def _refresh(window: "MainWindow", jobs: "JobsPage", *_ignored: object) -> None:
    window.pages.navigation.show_sub_entries(PAGE_JOBS, job_entries(jobs), selected_target(jobs))


def _chosen(window: "MainWindow", key: str, target: object) -> None:
    if key == PAGE_JOBS and isinstance(target, tuple):
        batch_id, step = target
        window.context.signals.open_step.emit(str(batch_id), str(step))


def _page_chosen(jobs: "JobsPage", key: str) -> None:
    if key == PAGE_JOBS:
        jobs.show_list()


def install_job_steps(window: "MainWindow", jobs: "JobsPage") -> None:
    """Keep the jobs and the open job's steps below Jobs; choosing one opens it, choosing Jobs shows the list.

    It follows the list's loads, the job page's loads and shown step, and the Jobs page's stack.
    """
    refresh = partial(_refresh, window, jobs)
    jobs.currentChanged.connect(refresh)
    jobs.list_view.model.subscribe(refresh)
    jobs.page_view.model.subscribe(refresh)
    jobs.page_view.on_shown(refresh)
    navigation = window.pages.navigation
    navigation.sub_entry_chosen.connect(partial(_chosen, window))
    navigation.page_entry_chosen.connect(partial(_page_chosen, jobs))
    refresh()
