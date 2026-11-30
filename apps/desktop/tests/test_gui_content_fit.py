"""Dialogs fit their content until the user resizes them (`gui/fitting.py`; requirements T12; pytest-qt, offscreen).

The content grows, so the dialog asks for a larger size. The window system's answer to that ask
(a clamp to the screen: no larger, right after the ask) is no resize by the user; a later resize,
or a larger one, is. The resizes come from the platform (the window of the dialog is resized, as
the window system does), so they arrive as spontaneous resize events; the clock is the test's
own. The tooltip of the eliding label is here too.
"""

from collections.abc import Iterator
from typing import override

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import Qt as GuiQt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QWidget
from pytestqt.qtbot import QtBot

from support.gated import wait_for
from transcribe_ui.gui.constants import FIT_ANSWER_S
from transcribe_ui.gui.eliding import ElidingLabel
from transcribe_ui.gui.fitting import ContentFit, fit_to_content

# Width and height the content of the dialog asks for, in pixels (well within the offscreen screen).
WANTED_WIDTH = 400
WANTED_HEIGHT = 300
# How much the window system takes off the size asked for in the clamp, in pixels.
CLAMP = 20
# A text with markup, which the tooltip shows as typed.
MARKUP_TEXT = "<b>/media/film.mkv</b>"


class _Clock:
    """A monotonic clock the test moves on."""

    def __init__(self) -> None:
        """Start at zero seconds."""
        self.now = float(0)

    def __call__(self) -> float:
        """Return the seconds now."""
        return self.now


class _Growing(QWidget):
    """Content whose size hint the test sets (its least size stays small)."""

    def __init__(self, parent: QWidget) -> None:
        """Start asking for no size."""
        super().__init__(parent)
        self.wanted = QSize()

    @override
    def sizeHint(self) -> QSize:
        """Return the size the test set."""
        return self.wanted

    def grow(self, size: QSize) -> None:
        """Ask for `size` (a layout change of the dialog)."""
        self.wanted = size
        self.updateGeometry()


class _Fitted:
    """A dialog whose content asks for `WANTED_WIDTH` x `WANTED_HEIGHT`, with its fit and the clock of the fit."""

    def __init__(self, qtbot: QtBot) -> None:
        """Make and show the dialog fitted on the test's clock; its content then grows: the fit asks for its size."""
        self.clock = _Clock()
        self.dialog = QDialog()
        qtbot.addWidget(self.dialog)
        growing = _Growing(self.dialog)
        QVBoxLayout(self.dialog).addWidget(growing)
        self.fit: ContentFit = fit_to_content(self.dialog, self.clock)
        self.dialog.show()
        wanted = QSize(WANTED_WIDTH, WANTED_HEIGHT)
        growing.grow(wanted)
        wait_for(qtbot, lambda: self.dialog.size().boundedTo(wanted) == wanted)
        self.asked = self.dialog.size()

    def resize_by_window_system(self, qtbot: QtBot, size: QSize) -> None:
        """Resize the dialog's window as the window system does, and wait until the dialog has the size."""
        window = self.dialog.windowHandle()
        assert window is not None
        window.resize(size)
        wait_for(qtbot, lambda: self.dialog.size() == size)


@pytest.fixture
def fitted(qtbot: QtBot) -> Iterator[_Fitted]:
    """Return a shown dialog fitted to its content."""
    shown = _Fitted(qtbot)
    yield shown
    shown.dialog.close()


def test_a_clamp_right_after_the_ask_is_no_user_resize(qtbot: QtBot, fitted: _Fitted) -> None:
    """A smaller size right after the ask is the window system's clamp: the dialog still fits its content."""
    clamped = fitted.asked - QSize(CLAMP, CLAMP)
    fitted.resize_by_window_system(qtbot, clamped)
    assert not fitted.fit.user_sized


def test_a_larger_size_is_the_user_s(qtbot: QtBot, fitted: _Fitted) -> None:
    """A larger size is never a clamp, even right after the ask: the user sized the dialog."""
    fitted.resize_by_window_system(qtbot, fitted.asked + QSize(CLAMP, 0))
    assert fitted.fit.user_sized


def test_a_late_resize_is_the_user_s(qtbot: QtBot, fitted: _Fitted) -> None:
    """A smaller size once `FIT_ANSWER_S` passed is the user's: the dialog no longer grows to its content."""
    fitted.clock.now += FIT_ANSWER_S
    fitted.resize_by_window_system(qtbot, fitted.asked - QSize(CLAMP, CLAMP))
    assert fitted.fit.user_sized
    fitted.fit.fit()
    assert fitted.dialog.size() == fitted.asked - QSize(CLAMP, CLAMP)


def test_an_eliding_label_s_tooltip_is_its_plain_text(qtbot: QtBot) -> None:
    """The tooltip is the full text as plain text; an empty label has none."""
    label = ElidingLabel()
    qtbot.addWidget(label)
    label.setText(MARKUP_TEXT)
    assert label.toolTip() == GuiQt.convertFromPlainText(MARKUP_TEXT)
    label.setText("")
    assert not label.toolTip()
