"""Puts the Jobs page into the window: registration, navigation, `batches_changed`, the start-up load."""

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from transcribe_ui.gui.constants import PAGE_JOBS
from transcribe_ui.gui.feedback import ConfirmationView, ErrorView
from transcribe_ui.gui.jobs.commands import JobCommands
from transcribe_ui.gui.jobs.navigator import JobNavigator, JobWindow
from transcribe_ui.gui.jobs.view import JobsPage
from transcribe_ui.gui.jobs.viewmodel import JobPageModel, JobsListModel
from transcribe_ui.gui.signals import StartupSlot
from transcribe_ui.gui.texts import page_title

if TYPE_CHECKING:
    from transcribe_ui.gui.context import GuiContext
    from transcribe_ui.gui.shell import MainWindow


class WindowOutlet:
    """The jobs pages' outlet in the window: its bus and its generic dialogs."""

    def __init__(self, window: "MainWindow") -> None:
        """Emit on `window`'s bus and open its dialogs."""
        self._window = window

    def emit(self, signal_name: str, *arguments: object) -> None:
        """Emit the bus signal `signal_name` with `arguments`."""
        getattr(self._window.context.signals, signal_name).emit(*arguments)

    def confirm(self, view: ConfirmationView, on_confirm: Callable[[], None]) -> None:
        """Open the confirmation dialog."""
        self._window.show_confirmation(view, on_confirm)

    def show_error(self, view: ErrorView, retry: Callable[[], object] | None) -> None:
        """Open the error dialog."""
        self._window.show_error(view, retry)


def _run_active(context: "GuiContext") -> bool:
    return context.run_active()


def _follow_changes(context: "GuiContext", page: JobsPage, commands: JobCommands) -> None:
    """Reload on `batches_changed`, close a deleted job, and hide the activity row the step page shows (Q46)."""
    commands.on_deleted = page.close_job
    context.signals.batches_changed.connect(page.list_view.model.on_batches_changed)
    context.signals.batches_changed.connect(page.page_view.model.on_batches_changed)
    stack = page.page_view.stack
    context.activity.focus.add(stack.shows_entry)
    stack.focus_listeners.append(context.activity.focus.moved)


def install_jobs(window: "MainWindow") -> JobsPage:
    """Register the Jobs page, connect its navigation and `batches_changed`, and add the start-up load."""
    context = window.context
    outlet = WindowOutlet(window)
    commands = JobCommands(context.executor, outlet)
    list_model = JobsListModel(context.executor, commands, outlet)
    page_model = JobPageModel(context.executor, commands, outlet)
    # The cloud area sets `run_active` later: asked at each use.
    job_window = JobWindow(run_active=partial(_run_active, context))
    navigator = JobNavigator(page_model, outlet, job_window)
    page = JobsPage(list_model, page_model, navigator, commands.rename, window)
    _follow_changes(context, page, commands)
    window.pages.add_page(PAGE_JOBS, page_title(PAGE_JOBS), page, needs_database=True)
    signals = context.signals
    signals.open_job.connect(page.open_job)
    signals.open_step.connect(page.open_step)
    signals.open_jobs.connect(page.show_list)
    signals.runs_changed.connect(navigator.refresh)
    context.hooks.register(StartupSlot.BATCHES, list_model.reload)
    return page
