"""The Cloud page's layout and the run's clock (pytest-qt, offscreen; plan m8 M8.8).

Regressions of the architect's first app-flow test on Windows: the empty machines and history
tables were huge, the start dialog's table had an empty column and its size hints disagreed,
and the elapsed time stood still between two checks while the remaining time counted down.
The page runs over the Cloud area's view-models on `SyncExecutor` with a clock the test moves.
"""

from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from support.batches import FIRST_BATCH_ID
from support.cloud import CloudArea, CloudWorld, cloud_area, cloud_world
from support.launch import FOREIGN_BATCH_ID
from support.worker_sim import SimulatedJob, finished, transcribing
from transcribe_contracts.classes import JobRef
from transcribe_ui.gui.accent import PrimaryButton
from transcribe_ui.gui.cloud.constants import HISTORY_ACTION_COLUMN, MACHINE_ACTION_COLUMN, PLAN_ACTION_COLUMN
from transcribe_ui.gui.cloud.display import clock_moves, clock_texts
from transcribe_ui.gui.cloud.download_step import DownloadStep
from transcribe_ui.gui.cloud.start_view import StartDialog
from transcribe_ui.gui.cloud.view import CloudPage, PageCallbacks
from transcribe_ui.gui.tables import RowTable, fitted_height

# Item ids of the seeded batch.
FILM_ID = "01JDZZZZZZZZZZZZZZZZZZZZ01"
PODCAST_ID = "01JDZZZZZZZZZZZZZZZZZZZZ02"
# How far the test moves the page's clock between two repaints, in seconds.
TICK_S = 90
TICK = timedelta(seconds=TICK_S)
# Size of the shown page, in pixels.
PAGE_SIZE = (900, 700)


class MovingClock:
    """The page's clock: the world's time plus what the test added."""

    def __init__(self, world: CloudWorld) -> None:
        """Start at the world's time."""
        self._world = world
        self.ahead = timedelta()

    def __call__(self) -> datetime:
        """Return the world's time plus `ahead`."""
        return self._world.now() + self.ahead


@pytest.fixture
def world(tmp_path: Path) -> Iterator[CloudWorld]:
    """Return a launch leg: the cloud set up, the published batch and another computer's job waiting."""
    with cloud_world(tmp_path) as created:
        yield created


@pytest.fixture
def area(world: CloudWorld) -> CloudArea:
    """Return the Cloud area's view-models on `SyncExecutor` over the world's backend."""
    return cloud_area(world.backend)[0]


@pytest.fixture
def clock(world: CloudWorld) -> MovingClock:
    """Return the page's clock."""
    return MovingClock(world)


@pytest.fixture
def downloads() -> list[str]:
    """Return the batch ids the page asked to open the download dialog of."""
    return []


@pytest.fixture
def page(qtbot: QtBot, area: CloudArea, clock: MovingClock, downloads: list[str]) -> CloudPage:
    """Return the shown Cloud page over the area."""
    callbacks = PageCallbacks(
        open_job=lambda _batch_id: None,
        open_download=downloads.append,
        delete_unknown=lambda _batch_id: None,
        fix=lambda _fix: None,
        retry_checks=lambda: None,
    )
    created = CloudPage(area.models, callbacks, clock)
    qtbot.addWidget(created)
    created.resize(*PAGE_SIZE)
    created.show()
    qtbot.waitExposed(created)
    return created


def _launch(world: CloudWorld, area: CloudArea) -> str:
    """Start a run and let the worker report its first file; return the run id."""
    start = area.models.start
    start.show_dialog()
    start.start()
    current = area.models.runs.current
    assert current is not None
    run_id = current.run.run_id
    transcribing(world.cloud, world.store, run_id, JobRef(batch_id=FIRST_BATCH_ID, item_id=FILM_ID, language="en"))
    area.timers.poll.fire()
    return run_id


def _fitted_lines(table: RowTable) -> tuple[int, bool, bool]:
    """Return the table's rows, whether it is as high as `fitted_height`, and whether that is under two lines."""
    line = table.verticalHeader().defaultSectionSize()
    small = table.height() < table.horizontalHeader().height() + 2 * line
    return table.rowCount(), table.height() == fitted_height(table), small


def test_empty_tables_are_one_line_high(page: CloudPage, area: CloudArea) -> None:
    """No machine and no run: each table is its header and one line with its empty text; no button column."""
    area.models.machines.check()
    QApplication.processEvents()
    machines = page.machines.table
    history = page.history.table
    assert [_fitted_lines(machines), _fitted_lines(history)] == [(0, True, True), (0, True, True)]
    assert [machines.empty_text, history.empty_text] == ["No cloud machine of the app is running.", "No run yet."]
    hidden = (machines.isColumnHidden(MACHINE_ACTION_COLUMN), history.isColumnHidden(HISTORY_ACTION_COLUMN))
    assert hidden == (True, True)


def _at_width(dialog: StartDialog, width: int) -> tuple[int, bool, int]:
    """Resize the dialog; return its minimum height, whether its jobs fill the table without a bar, and its hint."""
    dialog.resize(width, dialog.height())
    QApplication.processEvents()
    QApplication.processEvents()
    table = dialog.plan.table
    filled = (
        table.horizontalScrollBar().maximum() == 0 and table.horizontalHeader().length() == table.viewport().width()
    )
    return dialog.minimumSizeHint().height(), filled, dialog.sizeHint().height()


def test_the_start_dialog_fits_its_jobs(qtbot: QtBot, page: CloudPage) -> None:
    """The jobs fill the dialog's width, never scroll sideways, and the minimum height does not follow the width."""
    page.open_start()
    dialog = page.start_dialog
    qtbot.waitExposed(dialog)
    QApplication.processEvents()
    buttons = (set(dialog.plan.delete_buttons), dialog.plan.table.isColumnHidden(PLAN_ACTION_COLUMN))
    assert buttons == ({FOREIGN_BATCH_ID}, False)
    narrow = _at_width(dialog, dialog.minimumWidth())
    wide = _at_width(dialog, 2 * dialog.minimumWidth())
    assert (narrow[:2], wide[:2]) == ((narrow[0], True), (narrow[0], True))
    assert narrow[2] >= narrow[0]
    assert isinstance(dialog.start_button, PrimaryButton)
    dialog.reject()


def _clock_labels(page: CloudPage) -> tuple[str, str, str]:
    labels = page.run_panel.fields.labels
    return labels["elapsed"].text(), labels["cost"].text(), labels["done"].text()


def test_elapsed_time_and_cost_count_on(
    world: CloudWorld,
    area: CloudArea,
    page: CloudPage,
    clock: MovingClock,
) -> None:
    """While the run is not final they count on each second from the pod's start; the done count stays."""
    _launch(world, area)
    panel = page.run_panel
    current = area.models.runs.current
    assert current is not None
    assert (current.pod_created_at is not None, clock_moves(current), panel.countdown.isActive()) == (True, True, True)
    checked = clock_texts(current, world.now())
    assert _clock_labels(page) == (*checked[1:], "0/2")
    clock.ahead = TICK
    panel.show_clock()
    later = clock_texts(current, clock())
    assert (_clock_labels(page), later[1] == checked[1]) == ((*later[1:], "0/2"), False)
    # A clock behind the last check never shows less than it; the progress row stays while the run goes on.
    assert (clock_texts(current, world.now() - TICK)[1:], panel.fields.progress.isHidden()) == (checked[1:], False)


def test_a_final_run_keeps_its_elapsed_time(
    world: CloudWorld,
    area: CloudArea,
    page: CloudPage,
    clock: MovingClock,
) -> None:
    """Once final, elapsed time and cost are the run's to its end; the timer and the progress row are gone."""
    run_id = _launch(world, area)
    jobs = (SimulatedJob(FILM_ID, "en", "ok"), SimulatedJob(PODCAST_ID, "en", "no_speech"))
    finished(world.cloud, world.store, run_id, FIRST_BATCH_ID, jobs)
    area.timers.poll.fire()
    ended = area.models.runs.current
    assert ended is not None
    clock.ahead = 2 * TICK
    panel = page.run_panel
    panel.show_clock()
    stored = clock_texts(ended, clock())
    assert (clock_moves(ended), panel.countdown.isActive(), panel.fields.progress.isHidden()) == (False, False, True)
    assert (stored, _clock_labels(page)[0]) == (clock_texts(ended, world.now() + 10 * TICK), stored[1])
    assert isinstance(panel.buttons.start_button, PrimaryButton)


def _finish(world: CloudWorld, area: CloudArea, run_id: str) -> None:
    jobs = (SimulatedJob(FILM_ID, "en", "ok"), SimulatedJob(PODCAST_ID, "en", "no_speech"))
    finished(world.cloud, world.store, run_id, FIRST_BATCH_ID, jobs)
    area.timers.poll.fire()


def test_a_final_run_shows_nothing_live(world: CloudWorld, area: CloudArea, page: CloudPage) -> None:
    """Stopped while transcribing: no pod status, no current file, the worker shows that it was stopped."""
    _launch(world, area)
    area.outlet.accept = True
    area.models.actions.stop()
    ended = area.models.runs.current
    assert ended is not None
    assert ended.worker is not None
    assert (ended.stage, ended.pod_status, ended.worker.current, ended.worker.state) == (
        "cancelled",
        None,
        None,
        "stopped",
    )
    labels = page.run_panel.fields.labels
    shown = (labels["pod"].isHidden(), labels["file"].isHidden(), labels["worker"].text())
    assert shown == (True, True, "Stopped before its end")
    assert ended.downloadable_batch_ids == ()


def test_download_is_the_next_step_after_a_run(
    world: CloudWorld,
    area: CloudArea,
    page: CloudPage,
    downloads: list[str],
) -> None:
    """A final run with subtitles offers Download subtitles... as the next step; it opens the job's download."""
    run_id = _launch(world, area)
    buttons = page.run_panel.buttons
    assert (buttons.download_button.isHidden(), buttons.start_button.next_step) == (True, True)
    _finish(world, area, run_id)
    ended = area.models.runs.current
    assert ended is not None
    assert (ended.downloadable_batch_ids, ended.pod_status) == ((FIRST_BATCH_ID,), None)
    assert (buttons.download_button.isHidden(), buttons.start_button.next_step) == (False, False)
    buttons.download_button.click()
    assert downloads == [FIRST_BATCH_ID]


def test_several_jobs_are_picked_from_a_menu(qtbot: QtBot, downloads: list[str]) -> None:
    """A run that finished several jobs offers them in a menu; a pick opens that job's download."""
    holder = QWidget()
    qtbot.addWidget(holder)
    step = DownloadStep(downloads.append, holder)
    step.show_batches((FIRST_BATCH_ID, FOREIGN_BATCH_ID))
    step.click()
    menu = step.jobs_menu
    assert menu is not None
    actions = menu.actions()
    assert [action.text() for action in actions] == [f"Job {FIRST_BATCH_ID}", f"Job {FOREIGN_BATCH_ID}"]
    actions[1].trigger()
    assert downloads == [FOREIGN_BATCH_ID]
    menu.close()
