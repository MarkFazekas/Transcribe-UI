"""The open job's indented entry below Jobs in the navigation (plan m8 M8.12).

The window runs offscreen over the seeded scenarios. The open job is an entry below Jobs, painted
further in than the pages' entries in the light and the dark scheme, never wider than the list.
It shows the job's name (M8.13), its id while the job loads, follows the job shown (another job,
the review, with the name of a rename at once) and a rename, never another job's late rename; its
tooltip is plain text. The arrow keys reach it, and a deliberate choice of Jobs (a click or Enter),
All jobs and a deleted job remove it.
"""

import threading
from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path
from types import MappingProxyType
from typing import Self

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtGui import Qt as GuiQt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QListWidget, QPushButton, QStyle
from pytestqt.qtbot import QtBot

from support.actions import scenario_batch_id
from support.flow_window import navigate
from support.gated import wait_for
from support.step_window import resize_window, scenario_window
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.classes import AppearanceChoice, AppearanceSetting, Request, Response
from transcribe_ui.api.ports import CancelToken, ProgressSink
from transcribe_ui.gui.application import use_appearance
from transcribe_ui.gui.constants import FALLBACK_ACCENT, MINIMUM_WINDOW_SIZE, PAGE_CLOUD, PAGE_JOBS
from transcribe_ui.gui.dialogs import ConfirmationDialog
from transcribe_ui.gui.jobs.view import JobsPage
from transcribe_ui.gui.review.view import ReviewPage
from transcribe_ui.gui.shell import MainWindow

# A job at step 3 (Transcription).
READY = "ready"
# A job whose next step is the review (step 2).
REVIEWING = "reviewing_open"
# A job that can be deleted.
COMPOSING = "composing"
# The pages' entries in the navigation.
PAGE_TITLES = ("New job", "Jobs", "Cloud", "Settings")
# Entries without a job open.
PAGE_ENTRIES = len(PAGE_TITLES)
# The scenarios' own names: every job is told apart (their default names are all the same).
NAMES = MappingProxyType({READY: "Physics lectures", REVIEWING: "Holiday 2025", COMPOSING: "Drafts"})
# A name too long for the navigation at the window's least size.
LONG_NAME = "Lectures of the autumn term, recorded in the big hall"
# Rows of Jobs' own entry and of the open job's entry (below it).
JOBS_ROW = 1
JOB_ROW = 2
# A name with markup, which the tooltip shows as it is.
MARKUP_NAME = "<b>Bold</b> lectures"
# A name given while the review holds the job as it loaded it before.
NEW_NAME = "Physics, autumn"
# Seconds a held rename waits for the test at most.
HOLD_LIMIT_S = 30


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> Iterator[MainWindow]:
    """Return the window over the seeded scenarios (`support.step_window.scenario_window`)."""
    with scenario_window(qtbot, tmp_path, NAMES) as shown:
        yield shown


def _open(qtbot: QtBot, window: MainWindow, name: str) -> JobsPage:
    jobs = window.pages.page(PAGE_JOBS)
    assert isinstance(jobs, JobsPage)
    batch_id = scenario_batch_id(name)
    window.context.signals.open_job.emit(batch_id)
    model = jobs.page_view.model
    wait_for(qtbot, lambda: model.batch_id == batch_id and model.header is not None)
    return jobs


def _name(jobs: JobsPage) -> str:
    """Return the name of the job the job page loaded (the backend's)."""
    header = jobs.page_view.model.header
    assert header is not None
    return header.name


def _titles(navigation: QListWidget) -> tuple[str, ...]:
    return tuple(navigation.item(row).text() for row in range(navigation.count()))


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


def _edges(navigation: QListWidget) -> list[int]:
    """Return where each row's painting starts (its text, or a selected row's tint)."""
    image = navigation.viewport().grab().toImage()
    boxes = [navigation.visualRect(navigation.model().index(row, 0)) for row in range(navigation.count())]
    background = _background(image, boxes[0])
    return [_leading_edge(image, box, background) for box in boxes]


def _indentation(navigation: QListWidget) -> int:
    return navigation.style().pixelMetric(QStyle.PixelMetric.PM_TreeViewIndentation, None, navigation)


def _themed(scheme: AppearanceSetting, stack: ExitStack) -> None:
    choice = AppearanceChoice(appearance=scheme, tinted_backgrounds=True)
    use_appearance(choice, stack, accent=lambda _platform: QColor(FALLBACK_ACCENT))


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_open_job_is_indented_below_jobs(qtbot: QtBot, window: MainWindow, scheme: AppearanceSetting) -> None:
    """The open job is an entry below Jobs, painted further in than every page's entry, selected or not."""
    with ExitStack() as stack:
        _themed(scheme, stack)
        jobs = _open(qtbot, window, READY)
        navigation = window.pages.navigation
        name = NAMES[READY]
        assert (_titles(navigation), _name(jobs)) == ((*PAGE_TITLES[:2], name, *PAGE_TITLES[2:]), name)
        assert (navigation.currentRow(), window.pages.current_page()) == (JOB_ROW, PAGE_JOBS)
        least = _indentation(navigation) // 2
        selected = _edges(navigation)
        navigate(qtbot, window, PAGE_CLOUD)
        unselected = _edges(navigation)
    pages = [edge for row, edge in enumerate(unselected) if row != JOB_ROW]
    # Selected: its tinted background starts further in; not selected: its text does.
    assert min(selected[JOB_ROW], unselected[JOB_ROW]) >= max(pages) + least


def _type_name(jobs: JobsPage, name: str) -> None:
    """Type a name for the open job on its page and click Rename (as the user does)."""
    line = jobs.page_view.header.name
    line.field.selectAll()
    QTest.keyClicks(line.field, name)
    line.rename_button.click()


def _renamed(qtbot: QtBot, jobs: JobsPage, name: str) -> None:
    """Rename the open job on its page and wait for its new name."""
    _type_name(jobs, name)
    wait_for(qtbot, lambda: _name(jobs) == name)


def test_a_long_name_is_elided_without_scrolling(qtbot: QtBot, window: MainWindow) -> None:
    """The entry follows a rename; in a narrow navigation it is as wide as the list, its tooltip and name whole."""
    resize_window(qtbot, window, MINIMUM_WINDOW_SIZE)
    jobs = _open(qtbot, window, READY)
    _renamed(qtbot, jobs, LONG_NAME)
    navigation = window.pages.navigation
    entry = navigation.item(JOB_ROW)
    wait_for(qtbot, lambda: entry.text() == LONG_NAME)
    room = navigation.viewport().width()
    # At the window's least size the name does not fit: it is elided.
    assert navigation.fontMetrics().horizontalAdvance(entry.text()) + _indentation(navigation) > room
    width = navigation.visualRect(navigation.model().index(JOB_ROW, 0)).width()
    assert (width <= room, navigation.horizontalScrollBar().isVisible()) == (True, False)
    named = (entry.toolTip(), entry.data(Qt.ItemDataRole.AccessibleTextRole))
    assert named == (_plain(f"{LONG_NAME} ({scenario_batch_id(READY)})"), f"Job {LONG_NAME}")


def _plain(text: str) -> str:
    """Return `text` as a tooltip shows plain text."""
    return GuiQt.convertFromPlainText(text)


def test_a_loading_job_shows_its_id(qtbot: QtBot, window: MainWindow) -> None:
    """While the job loads, the entry and its tooltip show its id alone; once loaded, its name and id."""
    batch_id = scenario_batch_id(READY)
    window.context.signals.open_job.emit(batch_id)
    entry = window.pages.navigation.item(JOB_ROW)
    loading = (entry.text(), entry.toolTip())
    wait_for(qtbot, lambda: entry.text() == NAMES[READY])
    assert (loading, entry.toolTip()) == ((batch_id, _plain(batch_id)), _plain(f"{NAMES[READY]} ({batch_id})"))


def test_a_name_with_markup_shows_as_typed(qtbot: QtBot, window: MainWindow) -> None:
    """A name like `<b>Bold</b>` is plain text in the tooltip, not bold."""
    jobs = _open(qtbot, window, COMPOSING)
    _renamed(qtbot, jobs, MARKUP_NAME)
    entry = window.pages.navigation.item(JOB_ROW)
    wait_for(qtbot, lambda: entry.text() == MARKUP_NAME)
    tooltip = entry.toolTip()
    assert (tooltip, "&lt;b&gt;" in tooltip) == (_plain(f"{MARKUP_NAME} ({scenario_batch_id(COMPOSING)})"), True)


def test_the_review_shows_a_new_name_at_once(qtbot: QtBot, window: MainWindow) -> None:
    """Renamed after its review was loaded, the job's review names the entry with the new name before it loads again."""
    jobs = _open(qtbot, window, REVIEWING)
    batch_id = scenario_batch_id(REVIEWING)
    signals = window.context.signals
    signals.open_review.emit(batch_id)
    review = jobs.currentWidget()
    assert isinstance(review, ReviewPage)
    wait_for(qtbot, lambda: review.model.loader.loaded.detail is not None and not window.busy())
    signals.open_job.emit(batch_id)
    _renamed(qtbot, jobs, NEW_NAME)
    signals.open_review.emit(batch_id)
    # No event was processed since: the review still holds the job as it loaded it before.
    assert window.pages.navigation.item(JOB_ROW).text() == NEW_NAME


def test_the_entry_follows_the_job_shown(qtbot: QtBot, window: MainWindow) -> None:
    """Another job opened over the shown one names the entry; its review shows the same job's name."""
    jobs = _open(qtbot, window, READY)
    navigation = window.pages.navigation
    entry = navigation.item(JOB_ROW)
    shown = [entry.text()]
    _open(qtbot, window, REVIEWING)
    entry = navigation.item(JOB_ROW)
    shown.append(entry.text())
    buttons = jobs.page_view.button_row.buttons
    buttons["review"].click()
    review = jobs.currentWidget()
    assert isinstance(review, ReviewPage)
    wait_for(qtbot, lambda: review.model.loader.loaded.detail is not None and not window.busy())
    shown.append(navigation.item(JOB_ROW).text())
    assert (shown, navigation.count(), navigation.currentRow()) == (
        [NAMES[READY], NAMES[REVIEWING], NAMES[REVIEWING]],
        PAGE_ENTRIES + 1,
        JOB_ROW,
    )


class HeldRenames:
    """Runs requests on a backend (`over`); a `rename_batch` waits on its pool thread until `released`."""

    def __init__(self) -> None:
        """Start without a backend."""
        self._backend: Backend | None = None
        self.holding = threading.Event()
        self.released = threading.Event()

    def over(self, backend: Backend) -> Self:
        """Run on `backend`; return itself (the window's runner)."""
        self._backend = backend
        return self

    def execute(self, request: Request, progress: ProgressSink | None, cancel: CancelToken | None) -> Response:
        """Hold a rename until released (or `HOLD_LIMIT_S`), then run the request."""
        assert self._backend is not None
        if request.action == "rename_batch":
            self.holding.set()
            self.released.wait(HOLD_LIMIT_S)
        return self._backend.execute(request, progress, cancel)


def test_a_late_rename_of_another_job_leaves_the_entry(qtbot: QtBot, tmp_path: Path) -> None:
    """Rename A, open B, then A's answer arrives: the entry shows B's name, and the list A's new name."""
    renames = HeldRenames()
    with ExitStack() as stack:
        window = stack.enter_context(scenario_window(qtbot, tmp_path, NAMES, renames.over))
        # Released before the window waits for its calls (callbacks run last in, first out).
        stack.callback(renames.released.set)
        jobs = _open(qtbot, window, READY)
        _type_name(jobs, LONG_NAME)
        assert renames.holding.wait(HOLD_LIMIT_S)
        _open(qtbot, window, REVIEWING)
        renames.released.set()
        wait_for(qtbot, lambda: not window.busy())
        listed = {row.batch_id: row.name for row in jobs.list_view.model.rows}
        shown = (window.pages.navigation.item(JOB_ROW).text(), listed[scenario_batch_id(READY)])
        assert shown == (NAMES[REVIEWING], LONG_NAME)


def test_arrow_keys_reach_the_entry_enter_chooses(qtbot: QtBot, window: MainWindow) -> None:
    """Up to Jobs and Down to the job keep the job open; Enter on Jobs shows the list and removes the entry."""
    jobs = _open(qtbot, window, READY)
    navigation = window.pages.navigation
    navigation.setFocus()
    QTest.keyClick(navigation, Qt.Key.Key_Up)
    assert (navigation.currentRow(), jobs.currentWidget(), navigation.count()) == (
        JOBS_ROW,
        jobs.page_view,
        PAGE_ENTRIES + 1,
    )
    QTest.keyClick(navigation, Qt.Key.Key_Down)
    assert navigation.currentRow() == JOB_ROW
    QTest.keyClick(navigation, Qt.Key.Key_Up)
    QTest.keyClick(navigation, Qt.Key.Key_Return)
    assert (jobs.currentWidget(), navigation.count(), navigation.currentRow()) == (
        jobs.list_view,
        PAGE_ENTRIES,
        JOBS_ROW,
    )


def test_clicking_jobs_leaves_the_job_and_its_entry(qtbot: QtBot, window: MainWindow) -> None:
    """A click on Jobs shows the list and removes the job's entry, also while Jobs is already selected."""
    jobs = _open(qtbot, window, READY)
    navigation = window.pages.navigation
    navigation.setCurrentRow(JOBS_ROW)
    assert jobs.currentWidget() is jobs.page_view
    navigate(qtbot, window, PAGE_JOBS)
    assert (jobs.currentWidget(), navigation.count()) == (jobs.list_view, PAGE_ENTRIES)


def test_all_jobs_removes_the_shown_entry(qtbot: QtBot, window: MainWindow) -> None:
    """Back on Jobs from another page, the job's entry is selected; All jobs removes it."""
    jobs = _open(qtbot, window, READY)
    navigation = window.pages.navigation
    navigate(qtbot, window, PAGE_CLOUD)
    window.pages.show_page(PAGE_JOBS)
    page_view = jobs.page_view
    assert (jobs.currentWidget(), navigation.currentRow()) == (page_view, JOB_ROW)
    all_jobs = next(button for button in page_view.findChildren(QPushButton) if button.text() == "All jobs")
    all_jobs.click()
    assert (navigation.count(), navigation.currentRow()) == (PAGE_ENTRIES, JOBS_ROW)


def test_a_deleted_job_loses_its_entry(qtbot: QtBot, window: MainWindow) -> None:
    """Deleting the shown job (the backend's confirmation, then `open_jobs`) shows the list without the entry."""
    jobs = _open(qtbot, window, COMPOSING)
    buttons = jobs.page_view.button_row.buttons
    buttons["delete"].click()
    wait_for(qtbot, lambda: isinstance(window.dialog, ConfirmationDialog))
    dialog = window.dialog
    assert isinstance(dialog, ConfirmationDialog)
    dialog.confirm_button.click()
    navigation = window.pages.navigation
    wait_for(qtbot, lambda: jobs.currentWidget() is jobs.list_view)
    assert (navigation.count(), navigation.currentRow()) == (PAGE_ENTRIES, JOBS_ROW)
