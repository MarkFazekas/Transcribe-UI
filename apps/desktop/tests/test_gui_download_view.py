"""The download, step 5 of a job, in the window (pytest-qt, offscreen; plan m6 M6.9, m8 M8.15).

The window runs over the seeded `transcribed` batch through `QtExecutor`: `open_step` with the
download opens the job's step 5 with its plan, the widgets reach their requests, Download (the
page's primary) runs in the activity panel (its row hidden while the page shows the download,
requirements Q46), the overwrite question is the backend's confirmation, and a custom plan goes
through the file dialogs (answered by a fake).
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton
from pytestqt.qtbot import QtBot

from support.batches import FIRST_BATCH_ID, media_dir
from support.download import FILM_ID, seed_download_batch, write_subtitles
from support.download_gui import FakeChooser, Recording
from support.gated import wait_for
from support.gui import window_over
from support.monitor import SUBTITLE
from support.review import PausingRunner
from support.runs import RunsWorld
from transcribe_contracts.layout import result_srt_key
from transcribe_ui.api.classes import ProgressEvent
from transcribe_ui.gui.constants import PAGE_JOBS
from transcribe_ui.gui.dialogs import ConfirmationDialog
from transcribe_ui.gui.download.constants import STRATEGY_CHOICES
from transcribe_ui.gui.download.install import DownloadArea
from transcribe_ui.gui.download.job_view import DownloadView
from transcribe_ui.gui.download.view import DownloadStepPage
from transcribe_ui.gui.jobs.view import JobsPage
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.placement.classes import PlanDownloadRequest

# Jobs of the seeded batch (one row each in the plan table).
JOBS = 4
# Column of the plan table that says what happens.
OUTCOME_COLUMN = 4
# The activity row's status of a download that could not place one subtitle.
UNPLACED = "Finished, 1 subtitle not placed; the job's Download step lists it."


@pytest.fixture
def world(runs_world: RunsWorld) -> RunsWorld:
    """The runs world (moto, every credential) with the transcribed batch and its subtitles."""
    seed_download_batch(runs_world.ports.state, runs_world.leg.root, "transcribed")
    write_subtitles(runs_world.store)
    return runs_world


@pytest.fixture
def window(qtbot: QtBot, world: RunsWorld, tmp_path: Path) -> Iterator[MainWindow]:
    """Return the window over the seeded backend; after the test, wait until no call runs any more."""
    created = window_over(qtbot, world.leg.backend, tmp_path)
    yield created
    _drain(qtbot, created)


def _fake_chooser(window: MainWindow) -> FakeChooser:
    """Answer the window's download file dialogs with a fake; return it."""
    area = window.findChild(DownloadArea)
    assert isinstance(area, DownloadArea)
    fake = FakeChooser()
    area.chooser = fake
    return fake


@pytest.fixture
def chooser(window: MainWindow) -> FakeChooser:
    """Answer the download's file dialogs with a fake."""
    return _fake_chooser(window)


def _drain(qtbot: QtBot, window: MainWindow) -> None:
    """Wait until every call of the window has finished (runs after pytest-qt deleted the window).

    Keep this wait: the shell's `destroyed` -> `executor.close()` only drops the answers; it
    neither cancels nor waits for calls still running on the pool threads. Without it, a
    download, plan or `get_batch` can still open SQLite and take the writer lock in the finished
    test's folder (which blocks its removal on Windows) and reach the next test's moto state.
    """
    wait_for(qtbot, lambda: not window.busy())


@dataclass(frozen=True)
class StepFive:
    """The job's step 5 as the tests use it: the page, and the job's view on it."""

    page: DownloadStepPage
    view: DownloadView

    @property
    def download_button(self) -> QPushButton:
        """Return Download, the page's primary."""
        return self.page.action_bar.primary_button


def _page(window: MainWindow) -> DownloadStepPage:
    area = window.findChild(DownloadArea)
    assert isinstance(area, DownloadArea)
    assert area.page is not None
    return area.page


def _open(qtbot: QtBot, window: MainWindow) -> StepFive:
    window.context.signals.open_step.emit(FIRST_BATCH_ID, "download")
    page = _page(window)
    wait_for(qtbot, lambda: page.shows(FIRST_BATCH_ID))
    view = page.job_views[FIRST_BATCH_ID]
    shown = StepFive(page, view)
    wait_for(qtbot, lambda: view.plan_panel.table.rowCount() == JOBS and shown.download_button.isEnabled())
    return shown


@pytest.fixture
def step(qtbot: QtBot, window: MainWindow, chooser: FakeChooser) -> StepFive:
    """Open the job's step 5 (its file dialogs answered by `chooser`); return it once its plan can download."""
    assert not chooser.asked
    return _open(qtbot, window)


def _outcomes(step: StepFive) -> list[str]:
    table = step.view.plan_panel.table
    cells = (table.item(row, OUTCOME_COLUMN) for row in range(table.rowCount()))
    return [cell.text() for cell in cells if cell is not None]


def _button(step: StepFive, text: str) -> QPushButton:
    found = [button for button in step.view.findChildren(QPushButton) if button.text() == text]
    assert len(found) == 1, text
    return found[0]


def _back(qtbot: QtBot, step: StepFive) -> None:
    """Click Back (to step 4) and wait until the job page shows it."""
    step.page.action_bar.back_button.click()
    wait_for(qtbot, lambda: not step.page.isVisible())


def test_the_download_step_shows_the_plan(qtbot: QtBot, window: MainWindow, step: StepFive) -> None:
    """Step 5 shows the plan of the default choices; back on it after step 4, the same view loads the plan again."""
    shown = (step.page.isVisible(), step.view.options.output_folder.isEnabled(), _outcomes(step)[0])
    assert shown == (True, False, "Skipped: the file already exists")
    _back(qtbot, step)
    before = step.view.model.loaded
    again = _open(qtbot, window)
    assert again.view is step.view
    wait_for(qtbot, lambda: step.view.model.loaded is not before and not step.view.model.loaded.loading)
    assert _outcomes(step)[0] == "Skipped: the file already exists"


def test_enter_in_the_output_folder_only_ends_typing(
    qtbot: QtBot,
    window: MainWindow,
    chooser: FakeChooser,
    step: StepFive,
    world: RunsWorld,
) -> None:
    """Enter takes the typed folder; it neither opens the folder chooser nor starts the download."""
    out = str(world.leg.root / "out")
    step.view.options.strategy.setCurrentIndex(STRATEGY_CHOICES.index("mirror"))
    field = step.view.options.output_folder
    wait_for(qtbot, field.isEnabled)
    field.setFocus()
    QTest.keyClicks(field, out)
    QTest.keyClick(field, Qt.Key.Key_Return)
    wait_for(qtbot, step.download_button.isEnabled)
    started = [entry for entry in window.context.activity.entries if entry.request.action == "run_download"]
    assert (chooser.asked, started, step.view.model.form.output_folder) == ([], [], out)
    # No button of the page is a default button, whichever has the focus.
    buttons = step.page.findChildren(QPushButton)
    assert not any(button.autoDefault() or button.isDefault() for button in buttons)


def test_mirror_downloads_with_one_progress(
    qtbot: QtBot,
    window: MainWindow,
    chooser: FakeChooser,
    step: StepFive,
    world: RunsWorld,
) -> None:
    """Mirror with a chosen folder downloads; the page shows the outcome, the activity panel's row only off the page (Q46)."""
    out = world.leg.root / "out"
    chooser.folder_answer = str(out)
    _choose_mirror(qtbot, step)
    assert step.view.options.output_folder.text() == str(out)
    step.download_button.click()
    wait_for(qtbot, lambda: step.view.run_panel.outcome.text().startswith("Last download: 2 written"))
    assert (out / "Movies" / "Film.en.srt").read_bytes() == SUBTITLE
    panel = window.activity_panel
    wait_for(
        qtbot,
        lambda: [row.entry.status for row in panel.rows] == ["Finished"] and not panel.isVisible(),
        "the panel's single Finished row, hidden",
    )
    _back(qtbot, step)
    wait_for(qtbot, lambda: panel.isVisible() and panel.rows[0].isVisible())


def test_overwrite_asks_first(qtbot: QtBot, window: MainWindow, world: RunsWorld, step: StepFive) -> None:
    """Replacing a file asks the backend's question; Confirm replaces it."""
    sidecar = media_dir(world.leg.root) / "Movies" / "Film.en.srt"
    step.view.options.overwrite.setChecked(True)
    wait_for(qtbot, lambda: _outcomes(step)[:1] == ["Will replace the existing file"])
    wait_for(qtbot, step.download_button.isEnabled)
    step.download_button.click()
    wait_for(qtbot, lambda: isinstance(window.dialog, ConfirmationDialog) and window.dialog.isVisible())
    question = window.dialog
    assert isinstance(question, ConfirmationDialog)
    question.confirm_button.click()
    wait_for(qtbot, lambda: sidecar.read_bytes() == SUBTITLE)


def _choose_mirror(qtbot: QtBot, step: StepFive) -> None:
    """Choose mirror, then the output folder the chooser answers; wait for its plan."""
    step.view.options.strategy.setCurrentIndex(STRATEGY_CHOICES.index("mirror"))
    wait_for(qtbot, lambda: not step.download_button.isEnabled())
    _button(step, "Choose…").click()
    wait_for(qtbot, step.download_button.isEnabled)


def _type_custom_folder(qtbot: QtBot, step: StepFive, folder: Path) -> None:
    """Choose the custom plan and type its output folder."""
    options = step.view.options
    options.strategy.setCurrentIndex(STRATEGY_CHOICES.index("custom"))
    options.output_folder.setText(str(folder))
    options.output_folder.editingFinished.emit()
    wait_for(qtbot, step.view.custom.isVisible)


def test_a_custom_plan_through_the_file_dialogs(
    qtbot: QtBot,
    chooser: FakeChooser,
    step: StepFive,
    world: RunsWorld,
) -> None:
    """Export and import go through the file dialogs; the checked plan fills the table and Download places it."""
    plan_file = world.leg.root / "plan.json"
    custom = world.leg.root / "custom"
    chooser.save_answer = str(plan_file)
    chooser.open_answer = chooser.save_answer
    _type_custom_folder(qtbot, step, custom)
    step.view.custom.export_button.click()
    wait_for(qtbot, plan_file.exists)
    assert chooser.asked == [str(custom / f"subtitle-plan-{FIRST_BATCH_ID}.json")]
    step.view.custom.import_button.click()
    table = step.view.plan_panel.table
    wait_for(qtbot, lambda: table.rowCount() == JOBS and step.download_button.isEnabled())
    step.download_button.click()
    wait_for(qtbot, (custom / "Movies" / "Film.en.srt").exists)


def test_failures_are_said_after_leaving_the_step(
    qtbot: QtBot,
    window: MainWindow,
    chooser: FakeChooser,
    step: StepFive,
    world: RunsWorld,
) -> None:
    """A download that could not place a file says so in the status bar and, until dismissed, in its activity row.

    Back on step 5 the failure is listed, and the page's own status is "Finished".
    """
    world.store.delete(result_srt_key(FIRST_BATCH_ID, FILM_ID, "en"))
    chooser.folder_answer = str(world.leg.root / "out")
    _choose_mirror(qtbot, step)
    step.download_button.click()
    _back(qtbot, step)
    wait_for(qtbot, lambda: "were not placed" in window.statusBar().currentMessage())
    panel = window.activity_panel
    wait_for(qtbot, lambda: [row.status.text() for row in panel.rows if row.isVisible()] == [UNPLACED])
    window.context.signals.open_step.emit(FIRST_BATCH_ID, "download")
    run_panel = step.view.run_panel
    wait_for(qtbot, lambda: step.page.isVisible() and run_panel.failures.rowCount() == 1)
    assert run_panel.status.text() == "Finished"


def test_count_steps_plan_once_after_the_delay(qtbot: QtBot, world: RunsWorld, tmp_path: Path) -> None:
    """Two quick steps of the folder count send one `plan_download`, for the last count, once the delay ends."""
    runner = Recording(world.leg.backend)
    window = window_over(qtbot, runner, tmp_path)
    # The settings and the first plan answered: only the steps below go through the delay.
    view = _open(qtbot, window).view
    model = view.model
    model.edit(strategy="flat_with_folders", output_folder=str(world.leg.root / "out"))
    wait_for(qtbot, lambda: model.loaded.view is not None and not model.loaded.loading)
    sent = len(runner.requests)
    view.options.folder_names.count.stepUp()
    view.options.folder_names.count.stepUp()
    wait_for(qtbot, lambda: not model.loaded.loading)
    plans = [request for request in runner.requests[sent:] if isinstance(request, PlanDownloadRequest)]
    assert [plan.placement.folder_count for plan in plans] == [3]
    _drain(qtbot, window)


def _pause_in_download(event: ProgressEvent) -> bool:
    return event.action == "run_download"


def _click_tab(qtbot: QtBot, step: StepFive, index: int) -> None:
    """Click the page's tab `index` (0: Download subtitles, 1: Results) and wait until it shows."""
    tab_bar = step.page.tabs.tabBar()
    QTest.mouseClick(tab_bar, Qt.MouseButton.LeftButton, pos=tab_bar.tabRect(index).center())
    wait_for(qtbot, lambda: step.page.tabs.currentIndex() == index)


@pytest.fixture
def paused_window(qtbot: QtBot, world: RunsWorld, tmp_path: Path) -> Iterator[tuple[MainWindow, PausingRunner]]:
    """Return the window over a runner that pauses the download at its first progress (let go after the test)."""
    runner = PausingRunner(world.leg.backend, _pause_in_download)
    created = window_over(qtbot, runner, tmp_path)
    yield created, runner
    runner.resume()
    _drain(qtbot, created)


def _paused_download(qtbot: QtBot, window: MainWindow, runner: PausingRunner, folder: Path) -> StepFive:
    """Open step 5, start a mirror download into `folder`; return the step once the download paused."""
    chooser = _fake_chooser(window)
    step = _open(qtbot, window)
    chooser.folder_answer = str(folder)
    _choose_mirror(qtbot, step)
    step.download_button.click()
    wait_for(qtbot, runner.paused.is_set)
    return step


def test_results_tab_leaves_the_row_in_the_panel(
    qtbot: QtBot, paused_window: tuple[MainWindow, PausingRunner], world: RunsWorld
) -> None:
    """Q46: while a download runs, the Results tab leaves its row (and Cancel) in the activity panel; Download hides it."""
    window, runner = paused_window
    step = _paused_download(qtbot, window, runner, world.leg.root / "out")
    panel = window.activity_panel
    wait_for(qtbot, lambda: step.view.run_panel.cancel_button.isVisible() and not panel.isVisible())
    _click_tab(qtbot, step, 1)
    wait_for(qtbot, lambda: [row.cancel_button.isVisible() for row in panel.rows if row.isVisible()] == [True])
    _click_tab(qtbot, step, 0)
    wait_for(qtbot, lambda: not panel.isVisible())


def test_a_deleted_job_loses_its_download_view(qtbot: QtBot, window: MainWindow, step: StepFive) -> None:
    """A deleted job's view goes (its choices with it); the job's step 5 opened again starts a new view that loads.

    Left on Results, the step opens again on Download subtitles, its job already set when the tab changes (the
    activity panel repaints then).
    """
    jobs = window.pages.page(PAGE_JOBS)
    assert isinstance(jobs, JobsPage)
    _click_tab(qtbot, step, 1)
    viewed: list[bool] = []
    step.page.tabs.currentChanged.connect(lambda _index: viewed.append(step.page.view is not None))
    destroyed: list[bool] = []
    step.view.destroyed.connect(lambda: destroyed.append(True))
    # What a confirmed Delete runs (`commands.on_deleted`): Delete shows on steps 1 and 2 only
    # (Q48), so no click of this window reaches it for a job whose step 5 opened.
    jobs.close_job(FIRST_BATCH_ID)
    wait_for(qtbot, lambda: destroyed == [True])
    assert (step.page.job_views, step.page.view) == ({}, None)
    again = _open(qtbot, window)
    assert (again.view is not step.view, viewed) == (True, [True])
