"""The main window's sizes and the Tab order of the pages of a step (plan m8 M8.12).

The window runs offscreen over the seeded scenarios. It opens at `DEFAULT_WINDOW_SIZE`, smaller on
a smaller screen; its least size is `MINIMUM_WINDOW_SIZE`, which fits a 1280 by 720 screen, also
with every page used and with controls padded as Windows pads them, since every page scrolls in a
scroll area of its own. The measured sizes are written to the output (`pytest -rA` shows them).
On New job, the job page and the review page, Tab stops at every control of the page, then at
Back and Next of the step bar.
"""

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import override

import pytest
from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QProxyStyle,
    QScrollArea,
    QStyle,
    QStyleOption,
    QWidget,
)
from pytestqt.qtbot import QtBot

from support.flow_window import navigate
from support.step_window import least_size, screen_room, show_step_page, step_pages
from transcribe_ui.gui.constants import (
    DEFAULT_WINDOW_SIZE,
    MINIMUM_WINDOW_SIZE,
    PAGE_CLOUD,
    PAGE_SETTINGS,
    PAGES,
    WINDOW_FRAME_ROOM,
)
from transcribe_ui.gui.shell import MainWindow, opening_size, show_on_screen
from transcribe_ui.gui.steps.dock import tab_stops
from transcribe_ui.gui.steps.view import StepHeader

# The screen area the main window must fit (main session for the architect, plan m8 M8.12), in pixels.
SMALL_SCREEN = (1280, 720)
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
STEP_PAGES = ("NewJobPage", "JobPageView", "ReviewPage")
# Most Tab presses from a page's first control to its Next.
MOST_TABS = 500


@pytest.fixture
def window(scenario_window: MainWindow) -> MainWindow:
    """Return the window over the seeded scenarios (`conftest.scenario_window`)."""
    return scenario_window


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
    fits = [
        least_side <= screen_side for least_side, screen_side in zip(MINIMUM_WINDOW_SIZE, SMALL_SCREEN, strict=True)
    ]
    assert fits == [True, True]


def _holder(window: MainWindow, key: str) -> QWidget | None:
    """Return what the page stack shows for the page of `key`."""
    page = window.pages.page(key)
    if isinstance(page, QScrollArea):
        return page
    viewport = page.parentWidget()
    return None if viewport is None else viewport.parentWidget()


def test_every_page_scrolls_in_its_own_area(window: MainWindow) -> None:
    """Each page is in a resizing scroll area that is no Tab stop, or is a scroll area itself (Cloud)."""
    shown = {}
    for key, _needs_database in PAGES:
        holder = _holder(window, key)
        assert isinstance(holder, QScrollArea)
        own = holder is window.pages.page(key)
        shown[key] = own or (holder.widgetResizable(), holder.focusPolicy()) == (True, Qt.FocusPolicy.NoFocus)
    assert all(shown.values()), shown


def test_the_opening_size_fits_the_screen() -> None:
    """A large screen gets `DEFAULT_WINDOW_SIZE`; a small one less (room for the frame), never below the least size."""
    small = tuple(screen - frame for screen, frame in zip(SMALL_SCREEN, WINDOW_FRAME_ROOM, strict=True))
    sizes = [opening_size(LARGE_SCREEN), opening_size(SMALL_SCREEN), opening_size((640, 480))]
    assert sizes == [DEFAULT_WINDOW_SIZE, (min(DEFAULT_WINDOW_SIZE[0], small[0]), small[1]), MINIMUM_WINDOW_SIZE]


def test_the_window_shows_at_its_opening_size(qtbot: QtBot, window: MainWindow) -> None:
    """`show_on_screen` (as `run_gui` shows the window) gives it its opening size on its screen."""
    room = screen_room(window)
    show_on_screen(window)
    wanted = QSize(*opening_size(room.toTuple()))
    qtbot.waitUntil(lambda: window.size() == wanted)
    sys.stdout.write(f"Opening size: {window.size().toTuple()}, screen room {room.toTuple()}\n")
    assert window.minimumSize().toTuple() == MINIMUM_WINDOW_SIZE


def _tab_stops(page: QWidget) -> list[QWidget]:
    """Return the page's Tab stops (`tab_stops`, the product's own) Tab can reach now: shown and enabled."""
    return [widget for widget in tab_stops(page) if widget.isVisible() and widget.isEnabled()]


def _tab(window: MainWindow, focused: QWidget) -> None:
    """Press Tab on `focused`; a table is left as Tab leaves its last cell.

    The key event goes to `focused` itself, as Qt delivers it to the focused widget, so the test
    does not depend on which window the platform makes active (on Windows CI the focus did not
    move from a page's first control while the test read the application's focus). Qt's tables move cell by cell on Tab and wrap from the
    last cell to the first, so Tab never leaves them (a known trap of Qt's `tabKeyNavigation`, plan
    m8 M8.12, outside this test); the window's own move (`MainWindow.focusNextPrevChild`, what Tab
    does past a table) steps past it.
    """
    if isinstance(focused, QAbstractItemView) and focused.tabKeyNavigation():
        window.focusNextPrevChild(True)  # noqa: FBT003 -- Qt's virtual takes the direction positionally
        return
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(focused, QKeyEvent(kind, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier))


def _tabbed(window: MainWindow, page: QWidget, header: StepHeader) -> list[QWidget]:
    """Press Tab from the page's first control until Next has the focus; return the widgets focused.

    It reads the window's own focus widget, which does not depend on which window is active.
    """
    first = _tab_stops(page)[0]
    first.setFocus()
    focused: list[QWidget] = [first]
    while focused[-1] is not header.next_button and len(focused) < MOST_TABS:
        _tab(window, focused[-1])
        now = window.focusWidget()
        assert now is not None, _named(focused)
        focused.append(now)
    return focused


def _named(widgets: list[QWidget]) -> list[str]:
    """Return the widgets' class names, with a button's text, for a failure message."""
    return [
        f"{type(widget).__name__}({widget.text()})" if isinstance(widget, QAbstractButton) else type(widget).__name__
        for widget in widgets
    ]


def _only_the_window(qtbot: QtBot, window: MainWindow) -> None:
    """Close the other windows (the set-up wizard: no credentials here), which would take the keys."""
    for shown in QApplication.topLevelWidgets():
        if shown is not window and shown.isVisible():
            shown.close()
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow)


def test_tab_goes_through_the_page_to_back_and_next(qtbot: QtBot, window: MainWindow) -> None:
    """On each page of a step, Tab stops at every control of the page, then at Back and Next of the bar."""
    pages = step_pages(qtbot, window)
    _only_the_window(qtbot, window)
    missed = {}
    visited = {}
    for page, header in pages:
        show_step_page(qtbot, window, page)
        header.set_navigation(lambda: None, lambda: None)
        stops = _tab_stops(page)
        focused = _tabbed(window, page, header)
        missed[type(page).__name__] = (
            [type(stop).__name__ for stop in stops if stop not in focused],
            focused[-2:] == [header.back_button, header.next_button],
        )
        visited[type(page).__name__] = _named(focused)
    active = type(QApplication.activeWindow()).__name__
    assert missed == dict.fromkeys(STEP_PAGES, ([], True)), f"Visited: {visited}; active window: {active}"
