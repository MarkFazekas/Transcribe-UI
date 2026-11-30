"""The main window's sizes and the Tab order of the pages of a step (plan m8 M8.12).

The window runs offscreen over the seeded scenarios. It opens at `DEFAULT_WINDOW_SIZE`, smaller on
a smaller screen; its least size is `MINIMUM_WINDOW_SIZE`, which fits a 1280 by 720 screen with
its frame and the taskbar, also with every page used and with controls padded as Windows pads
them, since every page scrolls in a scroll area of its own. The measured sizes are written to the
output (`pytest -rA` shows them). On New job, the job page and the review page, Tab stops at
every control of the page in the page's order and nowhere else, then at Back and Next of the
step bar; on the jobs list, Cloud (a scroll area itself) and each Settings tab, Tab reaches every
control, in reading order, and comes back round to the navigation.
"""

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from itertools import pairwise
from pathlib import Path
from typing import override

import pytest
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QScreen
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QProxyStyle,
    QScrollArea,
    QStyle,
    QStyleOption,
    QWidget,
)
from pytestqt.qtbot import QtBot

from support.flow_window import navigate, settle
from support.step_window import (
    SMALL_SCREEN_ROOM,
    jobs_of,
    least_size,
    scenario_window,
    screen_room,
    show_step_page,
    step_pages,
)
from transcribe_ui.gui.cloud.constants import CLOUD_SECTIONS
from transcribe_ui.gui.constants import (
    DEFAULT_WINDOW_SIZE,
    MINIMUM_WINDOW_SIZE,
    PAGE_CLOUD,
    PAGE_JOBS,
    PAGE_SETTINGS,
    PAGES,
    SECTION_ACCOUNTS,
    SECTION_CLOUD_SETUP,
    WINDOW_FRAME_ROOM,
)
from transcribe_ui.gui.focus import tab_stops
from transcribe_ui.gui.settings.constants import SECTION_ABOUT, SECTION_PREFERENCES, SECTIONS
from transcribe_ui.gui.settings.view import SettingsPage
from transcribe_ui.gui.shell import MainWindow, opening_size, show_on_screen
from transcribe_ui.gui.steps.view import StepHeader

# A large screen's available area, in pixels.
LARGE_SCREEN = (2560, 1400)
# Extra width and least height of a padded control (as Windows' windows11 style pads them), in pixels.
PADDING = 24
PADDED_HEIGHT = 32
# Extra height of a padded tick box or radio button, in pixels.
PADDED_TICK = 8
# The controls `PaddedStyle` pads to `PADDED_HEIGHT`.
PADDED_CONTROLS = frozenset(
    (
        QStyle.ContentsType.CT_PushButton,
        QStyle.ContentsType.CT_ComboBox,
        QStyle.ContentsType.CT_LineEdit,
        QStyle.ContentsType.CT_SpinBox,
        QStyle.ContentsType.CT_ToolButton,
        QStyle.ContentsType.CT_TabBarTab,
    ),
)
# The tick boxes and option buttons `PaddedStyle` pads by `PADDED_TICK`.
PADDED_TICKS = frozenset((QStyle.ContentsType.CT_CheckBox, QStyle.ContentsType.CT_RadioButton))
# The pages of a step, by their class name.
STEP_PAGES = ("NewJobPage", "JobPageView", "ReviewPage", "UploadPage", "DownloadStepPage")
# Most Tab presses from a page's first control to its last step title.
MOST_TABS = 500
# The pages besides the step pages, by key, with the Settings tab shown ("": a page without tabs).
OTHER_PAGES = (
    (PAGE_JOBS, ""),
    *((PAGE_CLOUD, section) for section in CLOUD_SECTIONS),
    *((PAGE_SETTINGS, section) for section in SECTIONS),
)


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> Iterator[MainWindow]:
    """Return the window over the seeded scenarios (`support.step_window.scenario_window`)."""
    with scenario_window(qtbot, tmp_path) as shown:
        yield shown


class PaddedStyle(QProxyStyle):
    """Pads buttons, fields, boxes and tabs as Windows' windows11 style does (wider and taller than Qt's own)."""

    @override
    def sizeFromContents(  # type: ignore[override]  # the Qt stubs name the widget differently per class
        self,
        kind: QStyle.ContentsType,
        option: QStyleOption,
        size: QSize,
        widget: QWidget,
        /,
    ) -> QSize:
        """Return Qt's size, padded for the controls Windows pads."""
        grown = super().sizeFromContents(kind, option, size, widget)
        if kind in PADDED_TICKS:
            return QSize(grown.width() + PADDING, grown.height() + PADDED_TICK)
        if kind in PADDED_CONTROLS:
            return QSize(grown.width() + PADDING, max(grown.height(), PADDED_HEIGHT))
        return grown


@contextmanager
def _padded_style() -> Iterator[None]:
    """Use `PaddedStyle` for the block, then the application's own style object again."""
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    before = app.style()
    # Kept, not deleted, when the padded style replaces it (Qt deletes a style the application owns).
    before.setParent(None)
    app.setStyle(PaddedStyle(before.name()))
    try:
        yield
    finally:
        app.setStyle(before)


def _least_after_use(qtbot: QtBot, window: MainWindow) -> QSize:
    """Show every page (a job and its review open), then return the window's least size."""
    for page, _header in step_pages(qtbot, window):
        show_step_page(qtbot, window, page)
    for key in (PAGE_CLOUD, PAGE_SETTINGS):
        navigate(qtbot, window, key)
    return least_size(window)


@pytest.mark.parametrize("padded", [False, True])
def test_the_least_size_is_the_chosen_one(qtbot: QtBot, window: MainWindow, *, padded: bool) -> None:
    """With every page used, the least size stays `MINIMUM_WINDOW_SIZE` (it fits 1280x720), also padded."""
    if padded:
        with _padded_style():
            least = _least_after_use(qtbot, window)
    else:
        least = _least_after_use(qtbot, window)
    # In the output of every platform's run (`pytest -rA`), also when the test passes.
    style = "padded" if padded else QApplication.style().name()
    sys.stdout.write(f"Least size ({style}): {least.toTuple()}, screen room {screen_room(window).toTuple()}\n")
    assert least.toTuple() == MINIMUM_WINDOW_SIZE
    # The window with its frame and title bar inside the small screen's area above the taskbar.
    framed = [side + frame for side, frame in zip(MINIMUM_WINDOW_SIZE, WINDOW_FRAME_ROOM, strict=True)]
    assert [side <= room for side, room in zip(framed, SMALL_SCREEN_ROOM, strict=True)] == [True, True]


def _holder(window: MainWindow, key: str) -> QWidget | None:
    """Return what the page stack shows for the page of `key`."""
    page = window.pages.page(key)
    if isinstance(page, QScrollArea):
        return page
    viewport = page.parentWidget()
    return None if viewport is None else viewport.parentWidget()


def test_every_page_scrolls_in_its_own_area(window: MainWindow) -> None:
    """Each page is in a resizing scroll area that is no Tab stop (Cloud is one itself)."""
    shown = {}
    for key, _needs_database in PAGES:
        holder = _holder(window, key)
        assert isinstance(holder, QScrollArea)
        shown[key] = (holder.widgetResizable(), holder.focusPolicy())
    assert shown == dict.fromkeys(shown, (True, Qt.FocusPolicy.NoFocus))
    assert len(shown) == len(PAGES)


def test_the_opening_size_fits_the_screen() -> None:
    """A large screen gets `DEFAULT_WINDOW_SIZE`; a small one less (room for the frame), never below the least size."""
    small = tuple(screen - frame for screen, frame in zip(SMALL_SCREEN_ROOM, WINDOW_FRAME_ROOM, strict=True))
    sizes = [opening_size(LARGE_SCREEN), opening_size(SMALL_SCREEN_ROOM), opening_size((640, 480))]
    assert sizes == [DEFAULT_WINDOW_SIZE, (min(DEFAULT_WINDOW_SIZE[0], small[0]), small[1]), MINIMUM_WINDOW_SIZE]


def _small_screen_room(_screen: QScreen) -> QRect:
    """Return the available area of a 1280x720 screen with the taskbar at its bottom."""
    return QRect(0, 0, *SMALL_SCREEN_ROOM)


def test_the_window_shows_at_its_opening_size(
    qtbot: QtBot, window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`show_on_screen` (as `run_gui` shows the window) fits it into a small screen's available area."""
    # The offscreen screen is 800 by 800, where the least width applies; a small screen takes the fit.
    monkeypatch.setattr(QScreen, "availableGeometry", _small_screen_room)
    room = screen_room(window)
    show_on_screen(window)
    wanted = opening_size(room.toTuple())
    qtbot.waitUntil(lambda: window.size() == QSize(*wanted))
    sys.stdout.write(f"Opening size: {window.size().toTuple()}, screen room {room.toTuple()}\n")
    # The default width fits; the height is what the screen leaves above the taskbar, less the frame.
    fitted = (DEFAULT_WINDOW_SIZE[0], room.height() - WINDOW_FRAME_ROOM[1])
    assert (wanted, window.minimumSize().toTuple()) == (fitted, MINIMUM_WINDOW_SIZE)


def _tab_stops(page: QWidget) -> list[QWidget]:
    """Return the page's Tab stops (`tab_stops`, the product's own) Tab can reach now: shown and enabled."""
    return [widget for widget in tab_stops(page) if widget.isVisible() and widget.isEnabled()]


def _tabbed(window: MainWindow, page: QWidget, header: StepHeader) -> list[QWidget]:
    """Press Tab from the page's first control until the last step title that opens has the focus; return the widgets focused.

    Without such a title (New job: its steps open nothing), until the focus leaves the page.

    Each Tab goes to the focused widget (`QTest.keyClick`), and the test reads the window's own
    focus widget, so it does not depend on which window the platform makes active (on Windows CI
    the application's focus did not follow). Tables do not keep Tab (`gui/tables.py`).
    """
    titles = _titles(header)
    end = titles[-1] if titles else None
    first = _tab_stops(page)[0]
    first.setFocus()
    focused: list[QWidget] = [first]
    while focused[-1] is not end and len(focused) < MOST_TABS:
        QTest.keyClick(focused[-1], Qt.Key.Key_Tab)
        now = window.focusWidget()
        assert now is not None, _named(focused)
        focused.append(now)
        if end is None and not page.isAncestorOf(now):
            break
    return focused


def _titles(header: StepHeader) -> list[QWidget]:
    """Return the step bar's titles Tab can reach: those whose step can be opened."""
    tab = Qt.FocusPolicy.TabFocus
    return [title for title in header.step_labels if title.isEnabled() and title.focusPolicy() & tab == tab]


def _named(widgets: list[QWidget]) -> list[str]:
    """Return the widgets' class names, with a button's text, for a failure message."""
    return [
        f"{type(widget).__name__}({widget.text()})" if isinstance(widget, QAbstractButton) else type(widget).__name__
        for widget in widgets
    ]


def _only_the_window(window: MainWindow) -> None:
    """Close the other windows (the set-up wizard: no credentials here), which would take the keys."""
    for shown in QApplication.topLevelWidgets():
        if shown is not window and shown.isVisible():
            shown.close()


def _ahead(earlier: QRect, later: QRect) -> bool:
    """Return whether `later` comes first in reading order: above `earlier`, or beside it on its left."""
    beside = later.top() <= earlier.bottom() and earlier.top() <= later.bottom()
    return later.bottom() < earlier.top() or (beside and later.left() < earlier.left())


def _boxes(page: QWidget, stops: list[QWidget]) -> dict[QWidget, QRect]:
    """Return where each stop lies in the page, read before Tab scrolls a scroll area of the page."""
    return {stop: QRect(stop.mapTo(page, QPoint(0, 0)), stop.size()) for stop in stops}


def _out_of_reading_order(boxes: dict[QWidget, QRect], stops: list[QWidget]) -> list[list[str]]:
    """Return each pair of stops Tab visits in turn whose second one is laid out (`boxes`) before the first."""
    turns = pairwise(stops)
    return [_named([earlier, later]) for earlier, later in turns if _ahead(boxes[earlier], boxes[later])]


def _outside(page: QWidget, widgets: list[QWidget]) -> list[str]:
    """Return the class names of the widgets that are not in the page."""
    return [type(widget).__name__ for widget in widgets if not page.isAncestorOf(widget)]


def _page_then_titles(page: QWidget, focused: list[QWidget], titles: list[QWidget]) -> tuple[list[str], bool]:
    """Return the focused widgets outside the page before the titles, and whether the titles come last in order."""
    if not titles:
        return _outside(page, focused[:-1]), True
    split = len(focused) - len(titles)
    return _outside(page, focused[:split]), focused[split:] == titles


def test_tab_goes_through_the_page_to_the_step_titles(qtbot: QtBot, window: MainWindow) -> None:
    """On each page of a step, Tab stops at every control of the page in reading order, then at the bar's step titles.

    Only titles whose step can be opened are stops (New job has none); the page's action row ends
    the page's controls, its primary last.
    """
    pages = step_pages(qtbot, window)
    _only_the_window(window)
    found = {}
    visited = {}
    for page, header in pages:
        show_step_page(qtbot, window, page)
        stops = _tab_stops(page)
        boxes = _boxes(page, stops)
        focused = _tabbed(window, page, header)
        found[type(page).__name__] = (
            [widget for widget in focused if widget in stops] == stops,
            _out_of_reading_order(boxes, stops),
            *_page_then_titles(page, focused, _titles(header)),
        )
        visited[type(page).__name__] = _named(focused)
    active = type(QApplication.activeWindow()).__name__
    assert found == dict.fromkeys(STEP_PAGES, (True, [], [], True)), f"Visited: {visited}; active window: {active}"


def _shown_page(window: MainWindow, key: str) -> QWidget:
    """Return what the window shows of the page of `key` (on Jobs: the list; the job page is a step page)."""
    return jobs_of(window).list_view if key == PAGE_JOBS else window.pages.page(key)


def _settings_page(window: MainWindow) -> SettingsPage:
    """Return the window's settings page."""
    page = window.pages.page(PAGE_SETTINGS)
    assert isinstance(page, SettingsPage)
    return page


def _known_stops(window: MainWindow, key: str, section: str) -> list[QWidget]:
    """Return controls Tab must reach on the page of `key` (on Settings: on the tab of `section`).

    The seeded window has no credentials, so the buttons of Cloud setup wait for a key and its
    only stop is the tab bar.
    """
    if key != PAGE_SETTINGS:
        return []
    page = _settings_page(window)
    form = page.preferences.fields
    accounts = page.accounts
    known: dict[str, list[QWidget]] = {
        SECTION_PREFERENCES: [form.video, form.language, form.tinted, form.languages.table],
        SECTION_ACCOUNTS: [*(field.edit for field in accounts.fields.values()), accounts.controls.test_button],
        SECTION_CLOUD_SETUP: [],
        SECTION_ABOUT: [page.about.notices_button],
    }
    return [page.tabBar(), *known[section]]


def _round_from_navigation(window: MainWindow) -> tuple[list[QWidget], bool]:
    """Press Tab from the navigation once round the window's focus chain; return the widgets focused.

    Also return whether Tab came back to the navigation (rather than stopping after `MOST_TABS`).
    """
    navigation = window.pages.navigation
    navigation.setFocus()
    focused: list[QWidget] = [navigation]
    while len(focused) < MOST_TABS:
        QTest.keyClick(focused[-1], Qt.Key.Key_Tab)
        now = window.focusWidget()
        assert now is not None, _named(focused)
        if now is navigation:
            return focused, True
        focused.append(now)
    return focused, False


@pytest.mark.parametrize(("key", "section"), OTHER_PAGES)
def test_tab_reaches_the_other_pages_controls_in_order(
    qtbot: QtBot, window: MainWindow, key: str, section: str
) -> None:
    """From the navigation, Tab reaches every control of the jobs list, each Cloud section and Settings tab, in reading order.

    The Cloud page is a scroll area that is no Tab stop itself. Tab comes back to the navigation.
    """
    _only_the_window(window)
    navigate(qtbot, window, key)
    if key == PAGE_CLOUD:
        window.context.signals.open_cloud.emit(section)
    elif section:
        _settings_page(window).show_section(section)
    # The page's loads answered: the controls they show are laid out.
    settle(qtbot, window)
    page = _shown_page(window, key)
    stops = _tab_stops(page)
    boxes = _boxes(page, stops)
    focused, returned = _round_from_navigation(window)
    visited = [widget for widget in focused if widget in stops]
    missed = [stop for stop in stops if stop not in focused]
    unknown = [type(widget).__name__ for widget in _known_stops(window, key, section) if widget not in stops]
    assert stops
    assert (returned, unknown) == (True, []), _named(focused)
    assert (missed, _out_of_reading_order(boxes, visited)) == ([], []), _named(focused)
