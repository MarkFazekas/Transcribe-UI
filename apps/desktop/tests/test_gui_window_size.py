"""The main window's least size and the Tab order of the pages of a step (plan m8 M8.12).

The window runs offscreen over the seeded scenarios. With every page used, its least size fits a
1280x720 screen area, with Qt's style and with controls padded as Windows pads them; the test
writes the measured size to its output (`pytest -rA` shows it). On New job, the job page and the
review page, Tab stops at every control of the page, then at Back and Next of the step bar.
"""

import sys
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import override

import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractItemView, QApplication, QProxyStyle, QStyle, QStyleOption, QWidget
from pytestqt.qtbot import QtBot

from support.flow_window import navigate
from support.gated import wait_for
from support.gui import window_over
from support.jobs import scenario_ports
from support.step_window import show_step_page, step_pages
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.ports import Ports
from transcribe_ui.gui.constants import PAGE_CLOUD, PAGE_SETTINGS
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.gui.steps.dock import page_widgets
from transcribe_ui.gui.steps.view import StepHeader

# The screen area the main window must fit (main session for the architect, plan m8 M8.12), in pixels.
SMALL_SCREEN = (1280, 720)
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
def ports(tmp_path: Path) -> Iterator[Ports]:
    """Return ports over a database holding every scenario's batch (closed afterwards)."""
    created = scenario_ports(tmp_path)
    with closing(created.state):
        yield created


@pytest.fixture
def window(qtbot: QtBot, ports: Ports, tmp_path: Path) -> Iterator[MainWindow]:
    """Return the window over the seeded backend, its start-up steps run; drained afterwards."""
    created = window_over(qtbot, Backend(ports), tmp_path)
    created.context.hooks.run()
    yield created
    wait_for(qtbot, lambda: not created.busy())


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


def _least(window: MainWindow) -> QSize:
    return window.minimumSize().expandedTo(window.minimumSizeHint())


def _least_after_use(qtbot: QtBot, window: MainWindow) -> QSize:
    """Show every page (a job and its review open), then return the window's least size."""
    for page, _header in step_pages(qtbot, window):
        show_step_page(qtbot, window, page)
    for key in (PAGE_CLOUD, PAGE_SETTINGS):
        navigate(qtbot, window, key)
    return _least(window)


@pytest.mark.parametrize("padded", [False, True])
def test_the_window_fits_a_small_screen(qtbot: QtBot, window: MainWindow, *, padded: bool) -> None:
    """With every page used, the window's least size fits 1280x720, also with padded controls."""
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    before = app.style().name()
    if padded:
        app.setStyle(PaddedStyle(before))
    try:
        least = _least_after_use(qtbot, window)
    finally:
        app.setStyle(before)
    # In the output of every platform's run (`pytest -rA`), also when the test passes.
    style = "padded" if padded else before
    sys.stdout.write(f"Least size of the main window ({style}): {least.width()}x{least.height()}\n")
    fits = (least.width() <= SMALL_SCREEN[0], least.height() <= SMALL_SCREEN[1])
    assert fits == (True, True), f"The window's least size {least} does not fit {SMALL_SCREEN}."


def _tab_stops(page: QWidget) -> list[QWidget]:
    """Return the page's controls Tab stops at now, in the window's focus chain order."""
    tab = Qt.FocusPolicy.TabFocus
    shown = [widget for widget in page_widgets(page) if widget.isVisible() and widget.isEnabled()]
    return [widget for widget in shown if widget.focusPolicy() & tab == tab and widget.focusProxy() is None]


def _tab(window: MainWindow, focused: QWidget) -> None:
    """Press Tab on `focused`; a table is left as Tab leaves its last cell.

    Qt's tables move cell by cell on Tab and wrap from the last cell to the first, so Tab never
    leaves them (a known trap of Qt's `tabKeyNavigation`, plan m8 M8.12, outside this test); the
    window's own move (`MainWindow.focusNextPrevChild`, what Tab does past a table) steps past it.
    """
    if isinstance(focused, QAbstractItemView) and focused.tabKeyNavigation():
        window.focusNextPrevChild(True)  # noqa: FBT003 -- Qt's virtual takes the direction positionally
    else:
        QTest.keyClick(focused, Qt.Key.Key_Tab)


def _tabbed(window: MainWindow, page: QWidget, header: StepHeader) -> list[QWidget]:
    """Press Tab from the page's first control until Next has the focus; return the widgets focused."""
    first = _tab_stops(page)[0]
    first.setFocus()
    focused: list[QWidget] = [first]
    while focused[-1] is not header.next_button and len(focused) < MOST_TABS:
        _tab(window, focused[-1])
        now = QApplication.focusWidget()
        assert now is not None
        focused.append(now)
    return focused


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
    for page, header in pages:
        show_step_page(qtbot, window, page)
        header.set_navigation(lambda: None, lambda: None)
        stops = _tab_stops(page)
        focused = _tabbed(window, page, header)
        missed[type(page).__name__] = (
            [type(stop).__name__ for stop in stops if stop not in focused],
            focused[-2:] == [header.back_button, header.next_button],
        )
    assert missed == dict.fromkeys(STEP_PAGES, ([], True))
