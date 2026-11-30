"""The jobs below Jobs in the navigation, and the open job's steps below it (requirements Q37 b, T3, D7).

The window runs offscreen over the seeded scenarios. Every unfinished job that is not hidden is
an entry below Jobs, by its name; the open job has its five steps below it, painted further in
again, a step that cannot be opened disabled with the reason as tooltip. Real clicks on the
entries open a job (at its current step) or a step; the entries stay while other pages show, and
a click on Jobs shows the list without closing the open job; Enter or Space chooses the
highlighted entry, but a Space within a type-ahead search goes on with the search. A deleted job
loses its entries.
Names are plain text in the tooltips and elided in the middle in a narrow list.
"""

from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import override

import pytest
from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import QColor, QImage, QKeyEvent
from PySide6.QtGui import Qt as GuiQt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidget, QProxyStyle, QStyle, QStyleHintReturn, QStyleOption, QWidget
from pytestqt.qtbot import QtBot

from support.actions import SCENARIOS, scenario_batch_id
from support.gated import wait_for
from support.step_window import jobs_of, resize_window, scenario_window
from transcribe_ui.api.classes import AppearanceChoice, AppearanceSetting
from transcribe_ui.gui.application import use_appearance
from transcribe_ui.gui.constants import FALLBACK_ACCENT, MINIMUM_WINDOW_SIZE, PAGE_CLOUD, PAGE_JOBS
from transcribe_ui.gui.dialogs import ConfirmationDialog
from transcribe_ui.gui.jobs.view import JobsPage
from transcribe_ui.gui.navigation.constants import CHOOSING_KEYS, MS_PER_S, STEP_LEVEL
from transcribe_ui.gui.navigation.view import NavigationList, SubEntry
from transcribe_ui.gui.review.view import ReviewPage
from transcribe_ui.gui.shell import MainWindow

# A job at step 4 (Transcription) whose subtitles can already be downloaded: every step opens.
READY = "ready"
# A job at its check (step 2).
REVIEWING = "reviewing_open"
# A job still selecting its files: only step 1 opens.
COMPOSING = "composing"
# A finished job, and a hidden one: neither is listed unless it is the open job.
FINISHED = "cleaned"
HIDDEN = "downloaded_hidden"
# The scenarios' own names (their default names are all the same).
NAMES = MappingProxyType({READY: "Physics lectures", REVIEWING: "Holiday 2025", COMPOSING: "Drafts"})
# A name too long for the navigation at the window's least size.
LONG_NAME = "Lectures of the autumn term, recorded in the big hall"
# A name with markup, which the tooltip shows as it is.
MARKUP_NAME = "<b>Bold</b> lectures"
# The pages' entries in the navigation.
PAGE_TITLES = ("New job", "Jobs", "Cloud", "Settings")
# The first step, and the second.
FILES = "files"
CHECK = "check"
# A job's id in a navigation list of its own.
JOB_ID = "batch_20261130_120000"
# Two jobs whose names start alike (a type-ahead search tells them apart after a space).
LECTURES = ("Lect a", "Lect b")
# A keyboard input interval no test run outlasts, in milliseconds.
LONG_INPUT_INTERVAL_MS = 60_000
# The titles of a job's step entries.
STEP_TITLES = ("1. Files", "2. Check", "3. Extract audio and upload", "4. Transcription", "5. Download")


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> Iterator[MainWindow]:
    """Return the window over the seeded scenarios with the jobs list loaded."""
    with scenario_window(qtbot, tmp_path, NAMES) as shown:
        wait_for(qtbot, lambda: bool(jobs_of(shown).list_view.model.rows))
        yield shown


def _row(window: MainWindow, name: str, step: str = "") -> int:
    """Return the row of a scenario's job entry (or of one of its steps)."""
    row = window.pages.navigation.sub_row(PAGE_JOBS, (scenario_batch_id(name), step))
    assert row is not None, (name, step)
    return row


def _click(qtbot: QtBot, window: MainWindow, row: int) -> None:
    """Click the entry at `row` as the user does."""
    navigation = window.pages.navigation
    box = navigation.visualRect(navigation.model().index(row, 0))
    QTest.mouseClick(navigation.viewport(), Qt.MouseButton.LeftButton, pos=box.center())
    wait_for(qtbot, lambda: not window.busy())


def _open_by_click(qtbot: QtBot, window: MainWindow, name: str) -> JobsPage:
    """Click the job's entry and wait until its page shows it at a step."""
    _click(qtbot, window, _row(window, name))
    jobs = jobs_of(window)
    page = jobs.page_view
    batch_id = scenario_batch_id(name)
    wait_for(qtbot, lambda: page.model.batch_id == batch_id and page.navigator.requested is None)
    return jobs


def _has(window: MainWindow, name: str, step: str) -> bool:
    """Return whether the navigation has the scenario's job's entry of `step` below Jobs."""
    return (scenario_batch_id(name), step) in _listed(window)


def _listed(window: MainWindow) -> list[tuple[str, str]]:
    """Return the entries below Jobs: (job id, step) each."""
    navigation = window.pages.navigation
    first = navigation.page_row(PAGE_JOBS) + 1
    rows = range(first, navigation.count())
    targets = [navigation.target_at(row) for row in rows if navigation.key_at(row) == PAGE_JOBS]
    return [target for target in targets if target is not None]


def test_the_unfinished_jobs_are_listed_below_jobs(window: MainWindow) -> None:
    """Every job before `downloaded` that is not hidden is listed, by name, in the list's order; no steps yet."""
    rows = jobs_of(window).list_view.model.summaries
    expected = [(row.batch_id, "") for row in rows if row.phase not in {"downloaded", "cleaned"} and not row.hidden]
    assert _listed(window) == expected
    assert scenario_batch_id(FINISHED) not in {batch_id for batch_id, _step in _listed(window)}
    navigation = window.pages.navigation
    assert navigation.item(_row(window, READY)).text() == NAMES[READY]
    assert len(SCENARIOS) > len(expected)


def test_a_click_on_a_job_opens_it_at_its_current_step(qtbot: QtBot, window: MainWindow) -> None:
    """The job opens at its step (4 here) and expands: its five steps below it, that step selected."""
    jobs = _open_by_click(qtbot, window, READY)
    navigation = window.pages.navigation
    job_row = _row(window, READY)
    steps = [navigation.item(job_row + offset + 1) for offset in range(len(STEP_TITLES))]
    done = [f"✓ {title}" for title in STEP_TITLES[:3]]
    assert [entry.text() for entry in steps] == [*done, *STEP_TITLES[3:]]
    assert all(entry.flags() & Qt.ItemFlag.ItemIsEnabled for entry in steps)
    assert (navigation.currentRow(), jobs.page_view.navigator.shown) == (
        _row(window, READY, "transcription"),
        "transcription",
    )
    assert jobs.page_view.stack.currentWidget() is jobs.page_view.details
    assert _has(window, READY, FILES)


def test_a_step_that_cannot_be_opened_is_disabled(qtbot: QtBot, window: MainWindow) -> None:
    """A composing job: steps 2 to 5 are disabled, each tooltip says why; a click on one changes nothing."""
    jobs = _open_by_click(qtbot, window, COMPOSING)
    navigation = window.pages.navigation
    check = navigation.item(_row(window, COMPOSING, CHECK))
    assert not check.flags() & Qt.ItemFlag.ItemIsEnabled
    assert check.toolTip() == _plain("2. Check: Available after Continue to review.")
    _click(qtbot, window, _row(window, COMPOSING, CHECK))
    assert (jobs.page_view.navigator.shown, jobs.page_view.stack.currentWidget()) == (FILES, jobs.page_view.details)


def test_a_click_on_a_step_opens_it(qtbot: QtBot, window: MainWindow) -> None:
    """A job in review opens at its check; a click on 1. Files shows its files, one on 2. Check the check again."""
    jobs = _open_by_click(qtbot, window, REVIEWING)
    page = jobs.page_view
    assert isinstance(page.stack.currentWidget(), ReviewPage)
    _click(qtbot, window, _row(window, REVIEWING, FILES))
    wait_for(qtbot, lambda: page.stack.currentWidget() is page.details)
    assert window.pages.navigation.currentRow() == _row(window, REVIEWING, FILES)
    _click(qtbot, window, _row(window, REVIEWING, CHECK))
    wait_for(qtbot, lambda: isinstance(page.stack.currentWidget(), ReviewPage))


def test_the_entries_stay_on_other_pages(qtbot: QtBot, window: MainWindow) -> None:
    """On Cloud the open job keeps its steps (D7); a click on one of them brings the job page back at that step."""
    jobs = _open_by_click(qtbot, window, READY)
    _click(qtbot, window, window.pages.navigation.page_row(PAGE_CLOUD))
    assert window.pages.current_page() == PAGE_CLOUD
    assert _has(window, READY, "download")
    _click(qtbot, window, _row(window, READY, "download"))
    assert (window.pages.current_page(), jobs.page_view.navigator.shown) == (PAGE_JOBS, "download")


def test_jobs_shows_the_list_and_keeps_the_job(qtbot: QtBot, window: MainWindow) -> None:
    """Jobs shows the list; the open job stays open and expanded, and Jobs itself is selected."""
    jobs = _open_by_click(qtbot, window, READY)
    navigation = window.pages.navigation
    _click(qtbot, window, navigation.page_row(PAGE_JOBS))
    assert jobs.currentWidget() is jobs.list_view
    assert (navigation.currentRow(), jobs.page_view.model.batch_id) == (
        navigation.page_row(PAGE_JOBS),
        scenario_batch_id(READY),
    )
    assert _has(window, READY, FILES)


def test_the_open_finished_job_is_listed_while_open(qtbot: QtBot, window: MainWindow) -> None:
    """A hidden finished job opened from the list is listed (with its steps) while it is the open job."""
    window.context.signals.open_job.emit(scenario_batch_id(HIDDEN))
    page = jobs_of(window).page_view
    wait_for(qtbot, lambda: page.model.header is not None and page.navigator.requested is None)
    assert _has(window, HIDDEN, "download")
    assert page.navigator.shown == "download"


def test_a_deleted_job_loses_its_entries(qtbot: QtBot, window: MainWindow) -> None:
    """Delete on step 1 (confirmed) removes the job and its steps from the navigation."""
    jobs = _open_by_click(qtbot, window, COMPOSING)
    destructive = jobs.page_view.action_bar.destructive
    destructive.buttons["delete"].click()
    wait_for(qtbot, lambda: isinstance(window.dialog, ConfirmationDialog))
    dialog = window.dialog
    assert isinstance(dialog, ConfirmationDialog)
    dialog.confirm_button.click()
    batch_id = scenario_batch_id(COMPOSING)
    wait_for(qtbot, lambda: all(listed != batch_id for listed, _step in _listed(window)))
    assert (jobs.currentWidget(), jobs.page_view.model.batch_id) == (jobs.list_view, None)


def test_the_arrow_keys_only_move_enter_opens(qtbot: QtBot, window: MainWindow) -> None:
    """Down from Jobs moves the highlight over the jobs without opening one; Enter opens the highlighted job."""
    navigation = window.pages.navigation
    page = jobs_of(window).page_view
    navigation.setFocus()
    navigation.setCurrentRow(navigation.page_row(PAGE_JOBS))
    QTest.keyClick(navigation, Qt.Key.Key_Down)
    QTest.keyClick(navigation, Qt.Key.Key_Down)
    wait_for(qtbot, lambda: not window.busy())
    second, _step = _listed(window)[1]
    assert (navigation.target_at(navigation.currentRow()), page.model.batch_id) == ((second, ""), None)
    QTest.keyClick(navigation, Qt.Key.Key_Return)
    wait_for(qtbot, lambda: page.model.batch_id == second)


def test_a_refresh_keeps_the_moved_highlight(qtbot: QtBot, window: MainWindow) -> None:
    """A run's poll refreshes the entries while the user moved the highlight: Enter opens the highlighted entry."""
    jobs = _open_by_click(qtbot, window, READY)
    navigation = window.pages.navigation
    navigation.setFocus()
    QTest.keyClick(navigation, Qt.Key.Key_Up)
    upload = _row(window, READY, "upload")
    assert navigation.currentRow() == upload
    window.context.signals.runs_changed.emit()
    wait_for(qtbot, lambda: not window.busy())
    assert (navigation.currentRow(), jobs.page_view.navigator.shown) == (upload, "transcription")
    QTest.keyClick(navigation, Qt.Key.Key_Return)
    wait_for(qtbot, lambda: jobs.page_view.navigator.shown == "upload")
    assert navigation.currentRow() == _row(window, READY, "upload")


def test_leaving_the_list_puts_the_highlight_back(qtbot: QtBot, window: MainWindow) -> None:
    """Arrowed off the shown step, Tab leaves the list: the shown step is highlighted again, nothing opened."""
    jobs = _open_by_click(qtbot, window, READY)
    navigation = window.pages.navigation
    window.activateWindow()
    navigation.setFocus()
    wait_for(qtbot, navigation.hasFocus)
    QTest.keyClick(navigation, Qt.Key.Key_Up)
    assert navigation.currentRow() == _row(window, READY, "upload")
    QTest.keyClick(navigation, Qt.Key.Key_Tab)
    wait_for(qtbot, lambda: not navigation.hasFocus())
    assert (navigation.currentRow(), jobs.page_view.navigator.shown) == (
        _row(window, READY, "transcription"),
        "transcription",
    )


class _ActivatesOnSingleClick(QProxyStyle):
    """A style whose item views activate an entry on a single click (as KDE's may)."""

    @override
    def styleHint(
        self,
        hint: QStyle.StyleHint,
        option: QStyleOption | None = None,
        widget: QWidget | None = None,
        return_data: QStyleHintReturn | None = None,
    ) -> int:
        """Activate on a single click; else the base style's answer."""
        if hint == QStyle.StyleHint.SH_ItemView_ActivateItemOnSingleClick:
            return 1
        return super().styleHint(hint, option, widget, return_data)


def _opened(window: MainWindow) -> list[tuple[str, str]]:
    """Record every `open_step` the window's bus carries from now on."""
    opened: list[tuple[str, str]] = []
    window.context.signals.open_step.connect(lambda batch_id, step: opened.append((batch_id, step)))
    return opened


def test_a_double_click_opens_a_job_once(qtbot: QtBot, window: MainWindow) -> None:
    """A double click on a job's entry opens it once (its click; the double click's activation does not again)."""
    opened = _opened(window)
    navigation = window.pages.navigation
    box = navigation.visualRect(navigation.model().index(_row(window, REVIEWING), 0))
    viewport, left, centre = navigation.viewport(), Qt.MouseButton.LeftButton, box.center()
    # As the platform delivers it: the first click; the second press, as a double click too; its release.
    QTest.mouseClick(viewport, left, pos=centre)
    QTest.mousePress(viewport, left, pos=centre)
    QTest.mouseDClick(viewport, left, pos=centre)
    QTest.mouseRelease(viewport, left, pos=centre)
    wait_for(qtbot, lambda: not window.busy())
    assert opened == [(scenario_batch_id(REVIEWING), "")]


def test_a_click_activating_style_opens_once(qtbot: QtBot, window: MainWindow) -> None:
    """Where the style activates on a single click, a click on the open job's entry opens it once; Enter once."""
    _open_by_click(qtbot, window, REVIEWING)
    navigation = window.pages.navigation
    style = _ActivatesOnSingleClick(navigation.style().name())
    # The list owns it (`setStyle` does not), so it lives as long as the list.
    style.setParent(navigation)
    navigation.setStyle(style)
    opened = _opened(window)
    _click(qtbot, window, _row(window, REVIEWING))
    assert opened == [(scenario_batch_id(REVIEWING), "")]
    navigation.setCurrentRow(_row(window, REVIEWING, FILES))
    QTest.keyClick(navigation, Qt.Key.Key_Return)
    assert opened[1:] == [(scenario_batch_id(REVIEWING), FILES)]


def _job_entries(*, check_enabled: bool) -> tuple[SubEntry, ...]:
    """Return a job's entry and two of its steps below Jobs; the check enabled or not."""
    job = SubEntry((JOB_ID, ""), "Job", "Job Job", "Job")
    files = SubEntry((JOB_ID, FILES), "1. Files", "1. Files", "1. Files", level=STEP_LEVEL)
    check = SubEntry((JOB_ID, CHECK), "2. Check", "2. Check", "2. Check", level=STEP_LEVEL, enabled=check_enabled)
    return (job, files, check)


@pytest.fixture
def navigation(qtbot: QtBot) -> NavigationList:
    """Return a shown navigation list with Jobs and Cloud, a job's steps below Jobs, its files selected."""
    shown = NavigationList()
    qtbot.addWidget(shown)
    moves: list[bool] = []
    shown.moved_by_user.connect(lambda: moves.append(True))
    shown.add_page(PAGE_JOBS, "Jobs")
    shown.add_page(PAGE_CLOUD, "Cloud")
    shown.show_sub_entries(PAGE_JOBS, _job_entries(check_enabled=True), (JOB_ID, FILES))
    shown.show()
    # The first page is selected without a move of the user, so the job's selected step follows.
    assert (moves, shown.currentRow()) == ([], shown.sub_row(PAGE_JOBS, (JOB_ID, FILES)))
    return shown


def test_a_highlight_on_a_disabled_entry_goes_back(navigation: NavigationList) -> None:
    """The highlight moved to a step that a refresh disables goes back to the selected step; Enter opens that."""
    chosen: list[tuple[str, object]] = []
    navigation.sub_entry_chosen.connect(lambda key, target: chosen.append((key, target)))
    QTest.keyClick(navigation, Qt.Key.Key_Down)
    assert navigation.currentRow() == navigation.sub_row(PAGE_JOBS, (JOB_ID, CHECK))
    navigation.show_sub_entries(PAGE_JOBS, _job_entries(check_enabled=False), (JOB_ID, FILES))
    assert navigation.currentRow() == navigation.sub_row(PAGE_JOBS, (JOB_ID, FILES))
    QTest.keyClick(navigation, Qt.Key.Key_Return)
    assert chosen == [(PAGE_JOBS, (JOB_ID, FILES))]


def test_the_choosing_keys_are_space_and_select() -> None:
    """The Qt-free constants name Qt's Space and Select keys."""
    assert {Qt.Key.Key_Space.value, Qt.Key.Key_Select.value} == CHOOSING_KEYS


@pytest.mark.parametrize("key", [Qt.Key.Key_Space, Qt.Key.Key_Select])
def test_space_chooses_the_highlighted_entry(navigation: NavigationList, key: Qt.Key) -> None:
    """Space (or Select) chooses the highlighted entry as Enter does; with Ctrl it does not."""
    chosen: list[tuple[str, object]] = []
    navigation.sub_entry_chosen.connect(lambda chosen_key, target: chosen.append((chosen_key, target)))
    QTest.keyClick(navigation, Qt.Key.Key_Down)
    QTest.keyClick(navigation, key, Qt.KeyboardModifier.ControlModifier)
    assert not chosen
    QTest.keyClick(navigation, key)
    assert chosen == [(PAGE_JOBS, (JOB_ID, CHECK))]


@dataclass
class ManualClock:
    """A clock the test moves on by hand (seconds)."""

    now: float = 0

    def __call__(self) -> float:
        """Return the time."""
        return self.now


@pytest.fixture
def typed_navigation(qtbot: QtBot) -> Iterator[tuple[NavigationList, ManualClock]]:
    """Return a shown navigation list on a manual clock, with two lectures below Jobs (the keys go to it directly).

    The platform's keyboard input interval is long meanwhile, so Qt's own search goes on whatever the machine's speed.
    """
    clock = ManualClock()
    shown = NavigationList(clock=clock)
    qtbot.addWidget(shown)
    shown.add_page(PAGE_JOBS, "Jobs")
    shown.show_sub_entries(PAGE_JOBS, tuple(SubEntry((title, ""), title, title, title) for title in LECTURES), None)
    shown.show()
    qtbot.waitExposed(shown)
    interval = QApplication.keyboardInputInterval()
    QApplication.setKeyboardInputInterval(LONG_INPUT_INTERVAL_MS)
    yield shown, clock
    QApplication.setKeyboardInputInterval(interval)


def test_space_in_a_type_ahead_search_goes_on_with_it(typed_navigation: tuple[NavigationList, ManualClock]) -> None:
    """Typing "Lect", Space, "b" finds "Lect b" without choosing; after the input interval Space chooses; held, once."""
    navigation, clock = typed_navigation
    chosen: list[tuple[str, object]] = []
    navigation.sub_entry_chosen.connect(lambda key, target: chosen.append((key, target)))
    QTest.keyClicks(navigation, "Lect")
    QTest.keyClick(navigation, Qt.Key.Key_Space)
    QTest.keyClick(navigation, Qt.Key.Key_B)
    searched = (navigation.item(navigation.currentRow()).text(), list(chosen))
    clock.now += LONG_INPUT_INTERVAL_MS / MS_PER_S
    held = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, " ", autorep=True)
    QApplication.sendEvent(navigation, held)
    repeated = list(chosen)
    QTest.keyClick(navigation, Qt.Key.Key_Space)
    assert (searched, repeated, chosen) == ((LECTURES[1], []), [], [(PAGE_JOBS, (LECTURES[1], ""))])


def _plain(text: str) -> str:
    """Return `text` as a tooltip shows plain text."""
    return GuiQt.convertFromPlainText(text)


def _renamed(qtbot: QtBot, jobs: JobsPage, name: str) -> None:
    """Type a name for the open job on its page, click Rename, and wait for it."""
    line = jobs.page_view.header.name
    line.field.selectAll()
    QTest.keyClicks(line.field, name)
    line.rename_button.click()
    wait_for(qtbot, lambda: jobs.page_view.model.header is not None and jobs.page_view.model.header.name == name)


def test_a_long_name_is_elided_without_scrolling(qtbot: QtBot, window: MainWindow) -> None:
    """In a narrow navigation a renamed job's entry is as wide as the list; its tooltip and spoken name are whole."""
    resize_window(qtbot, window, MINIMUM_WINDOW_SIZE)
    jobs = _open_by_click(qtbot, window, READY)
    _renamed(qtbot, jobs, LONG_NAME)
    navigation = window.pages.navigation
    wait_for(qtbot, lambda: navigation.item(_row(window, READY)).text() == LONG_NAME)
    row = _row(window, READY)
    entry = navigation.item(row)
    room = navigation.viewport().width()
    assert navigation.fontMetrics().horizontalAdvance(entry.text()) > room // 2
    width = navigation.visualRect(navigation.model().index(row, 0)).width()
    assert (width <= room, navigation.horizontalScrollBar().isVisible()) == (True, False)
    named = (entry.toolTip(), entry.data(Qt.ItemDataRole.AccessibleTextRole))
    assert named == (_plain(f"{LONG_NAME} ({scenario_batch_id(READY)})"), f"Job {LONG_NAME}")


def test_a_name_with_markup_shows_as_typed(qtbot: QtBot, window: MainWindow) -> None:
    """A name like `<b>Bold</b>` is plain text in the tooltip, not bold."""
    jobs = _open_by_click(qtbot, window, COMPOSING)
    _renamed(qtbot, jobs, MARKUP_NAME)
    wait_for(qtbot, lambda: window.pages.navigation.item(_row(window, COMPOSING)).text() == MARKUP_NAME)
    tooltip = window.pages.navigation.item(_row(window, COMPOSING)).toolTip()
    assert (tooltip, "&lt;b&gt;" in tooltip) == (_plain(f"{MARKUP_NAME} ({scenario_batch_id(COMPOSING)})"), True)


def _background(image: QImage, box: QRect) -> QColor:
    """Return the colour at the right end of a row of the list (where no text reaches)."""
    return image.pixelColor(box.right() - 1, box.center().y())


def _leading_edge(image: QImage, box: QRect, background: QColor) -> int:
    """Return the first column of a row, from its left, that is not the list's background."""
    for column in range(box.left(), box.right()):
        for line in range(box.top(), box.bottom() + 1):
            if image.pixelColor(column, line) != background:
                return column
    return box.right()


def _edges(navigation: QListWidget, rows: list[int]) -> list[int]:
    """Return where each of the rows' painting starts (its text, or a selected row's tint)."""
    image = navigation.viewport().grab().toImage()
    boxes = [navigation.visualRect(navigation.model().index(row, 0)) for row in rows]
    background = _background(image, navigation.visualRect(navigation.model().index(0, 0)))
    return [_leading_edge(image, box, background) for box in boxes]


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_levels_are_indented(qtbot: QtBot, window: MainWindow, scheme: AppearanceSetting) -> None:
    """A job is painted further in than the pages, its steps further in than the job, selected or not."""
    with ExitStack() as stack:
        use_appearance(
            AppearanceChoice(appearance=scheme, tinted_backgrounds=True),
            stack,
            accent=lambda _platform: QColor(FALLBACK_ACCENT),
        )
        _open_by_click(qtbot, window, READY)
        navigation = window.pages.navigation
        pages = [navigation.page_row(PAGE_JOBS), navigation.page_row(PAGE_CLOUD)]
        job = _row(window, READY)
        step = _row(window, READY, FILES)
        page_edges = _edges(navigation, pages)
        job_edge, step_edge = _edges(navigation, [job, step])
    least = navigation.style().pixelMetric(QStyle.PixelMetric.PM_TreeViewIndentation, None, navigation) // 2
    assert job_edge >= max(page_edges) + least
    assert step_edge >= job_edge + least
