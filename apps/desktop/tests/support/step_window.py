"""The main window over the seeded scenarios, with the pages of a job's steps shown in turn (plan m8 M8.12)."""

import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing, contextmanager
from pathlib import Path
from types import MappingProxyType

import pytest
from PySide6.QtCore import QSize
from PySide6.QtWidgets import QWidget
from pytestqt import exceptions
from pytestqt.qtbot import QtBot

from support.actions import scenario_batch_id
from support.gated import WAIT_MS, wait_for
from support.gui import window_over
from support.jobs import scenario_ports
from transcribe_ui.api.backend import Backend
from transcribe_ui.gui.constants import PAGE_JOBS, PAGE_NEW_JOB
from transcribe_ui.gui.executor import RequestRunner
from transcribe_ui.gui.jobs.view import JobsPage
from transcribe_ui.gui.selection.view import NewJobPage
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.gui.steps.view import StepHeader
from transcribe_ui.state.models import BatchRow

# A job at step 4 (Transcription): three steps done, one current, one upcoming.
READY = "ready"
# The available area of the screen the main window must fit (main session for the architect, plan m8
# M8.12): 1280 by 720 less the taskbar of Windows 11 (48 px at 100 % scale), in pixels.
SMALL_SCREEN_ROOM = (1280, 672)
# No scenario with a name of its own.
NO_NAMES: Mapping[str, str] = MappingProxyType({})


def _as_is(backend: Backend) -> RequestRunner:
    return backend


@contextmanager
def scenario_window(
    qtbot: QtBot,
    tmp_path: Path,
    names: Mapping[str, str] = NO_NAMES,
    runner: Callable[[Backend], RequestRunner] = _as_is,
) -> Iterator[MainWindow]:
    """Show the main window over a database of every scenario's batch (`support.actions`) for the block.

    `names` gives scenarios (by scenario name) a name of their own; the others show their default
    name, the same for every scenario (one date, one scan folder). The window sends its requests
    to what `runner` makes of the backend (the backend itself by default). Its start-up steps are
    run; afterwards (also when the block failed) the calls still running are waited for and the
    database is closed. A GUI test module's `window` fixture wraps it (the desktop `conftest.py`
    stays free of Qt: the release's media tests load it on a runner without Qt's libraries).
    """
    ports = scenario_ports(tmp_path)
    with ports.state.session() as session:
        for scenario, name in names.items():
            row = session.get(BatchRow, scenario_batch_id(scenario))
            assert row is not None
            row.name = name
    with closing(ports.state):
        window = window_over(qtbot, runner(Backend(ports)), tmp_path)
        window.context.hooks.run()
        try:
            yield window
        finally:
            # Also when the block failed: no call may still use the database once it is closed.
            wait_for(qtbot, lambda: not window.busy())


def jobs_of(window: MainWindow) -> JobsPage:
    """Return the window's Jobs page."""
    page = window.pages.page(PAGE_JOBS)
    assert isinstance(page, JobsPage)
    return page


def open_scenario_job(qtbot: QtBot, window: MainWindow, name: str) -> JobsPage:
    """Open the page of the scenario's job (`support.actions.SCENARIOS`) at its current step once it is loaded.

    Return the Jobs page.
    """
    jobs = jobs_of(window)
    batch_id = scenario_batch_id(name)
    window.context.signals.open_job.emit(batch_id)
    page = jobs.page_view
    model = page.model
    wait_for(
        qtbot, lambda: model.batch_id == batch_id and model.header is not None and page.navigator.requested is None
    )
    return jobs


def step_pages(qtbot: QtBot, window: MainWindow) -> list[tuple[QWidget, StepHeader]]:
    """Return New job, the job page, and the check, the upload and the download of the `READY` job, each with its step header."""
    new_job = window.pages.page(PAGE_NEW_JOB)
    assert isinstance(new_job, NewJobPage)
    jobs = open_scenario_job(qtbot, window, READY)
    header = jobs.page_view.steps
    added = [jobs.page_view.pages[step] for step in ("check", "upload", "download")]
    return [(new_job, new_job.header.steps), (jobs.page_view, header), *((page, header) for page in added)]


def show_step_page(qtbot: QtBot, window: MainWindow, page: QWidget) -> None:
    """Show one of `step_pages` and wait until it is shown and its loads have answered."""
    job_page = jobs_of(window).page_view
    added = {id(shown): step for step, shown in job_page.pages.items()}
    step = "transcription" if page is job_page else added.get(id(page))
    if step is None:
        window.pages.show_page(PAGE_NEW_JOB)
    else:
        window.context.signals.open_step.emit(scenario_batch_id(READY), step)
    wait_for(qtbot, lambda: page.isVisible() and not window.busy())


def least_size(window: MainWindow) -> QSize:
    """Return the window's least size: its minimum size, or its layout's where that needs more."""
    return window.minimumSize().expandedTo(window.minimumSizeHint())


def screen_room(window: MainWindow) -> QSize:
    """Return the available size of the window's screen."""
    return window.screen().availableGeometry().size()


def resize_window(qtbot: QtBot, window: MainWindow, size: tuple[int, int]) -> None:
    """Resize the window to `size`; fail, naming its least size and the screen's room, when it does not get it.

    Both are also written to the output (`pytest -rA` shows it), so every platform's log has them.
    """
    wanted = QSize(*size)
    sys.stdout.write(f"Resizing to {size}: least size {least_size(window)}, screen room {screen_room(window)}\n")
    window.resize(wanted)
    try:
        qtbot.waitUntil(lambda: window.size() == wanted, timeout=WAIT_MS)
    except exceptions.TimeoutError:
        found = f"least size {least_size(window)}, screen room {screen_room(window)}"
        pytest.fail(f"The window is {window.size()}, not {wanted} ({found}).")
