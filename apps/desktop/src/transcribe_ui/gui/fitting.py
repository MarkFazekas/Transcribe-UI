"""Dialogs as large as their content asks, within the screen (requirements T12).

`fit_to_content` keeps a dialog at least as large as its size hint while its content changes (a
plan that arrives, a longer error), up to `SCREEN_SHARE` of the screen's available area and never
below its least size, until the user resizes it by hand. It never asks the window system for a
size below the dialog's minimum, which Windows corrects with a `setGeometry` warning.
"""

import time
from collections.abc import Callable
from typing import override

from PySide6.QtCore import QEvent, QObject, QSize
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QDialog, QWidget

from transcribe_ui.gui.constants import FIT_ANSWER_S, SCREEN_SHARE

# Seconds of a monotonic clock (`time.monotonic`; tests pass their own).
type Clock = Callable[[], float]


def fitted_size(widget: QWidget) -> QSize:
    """Return the size `widget` should have: grown to its size hint, within the screen's share, not below its least."""
    least = widget.minimumSize().expandedTo(widget.minimumSizeHint())
    wanted = widget.size().expandedTo(widget.sizeHint())
    screen = widget.screen()
    if screen is not None:
        room = screen.availableGeometry().size()
        share = room.toSizeF() * SCREEN_SHARE
        wanted = wanted.boundedTo(share.toSize())
    return wanted.expandedTo(least)


def _clamped(size: QSize, asked: QSize, widget: QWidget) -> bool:
    """Return whether `size` can be the window system's clamp of `asked`: no larger in either side, within the screen."""
    if size.boundedTo(asked) != size:
        return False
    screen = widget.screen()
    if screen is None:
        return True
    room = screen.availableGeometry().size()
    return size.boundedTo(room) == size


class ContentFit(QObject):
    """Grows its dialog to its content on showing and after each layout change, until the user resizes it."""

    def __init__(self, dialog: QWidget, clock: Clock = time.monotonic) -> None:
        """Follow `dialog`'s show, layout and resize events; `clock` tells when a size was asked for."""
        super().__init__(dialog)
        self._dialog = dialog
        self._clock = clock
        # The size last asked for, and when (`clock` seconds); a resize to another size later, or to
        # a larger one, is the user's; a smaller one right after is the window system's answer (a
        # clamp to the screen).
        self._asked: QSize | None = None
        self._asked_at = float(0)
        self.user_sized = False
        dialog.installEventFilter(self)

    def fit(self) -> None:
        """Grow the dialog to its content (unless the user sized it)."""
        dialog = self._dialog
        if self.user_sized:
            return
        layout = dialog.layout()
        if layout is not None:
            layout.activate()
        target = fitted_size(dialog)
        if target != dialog.size():
            self._asked = target
            self._asked_at = self._clock()
            dialog.resize(target)

    @override
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Fit on show and on layout changes; note a resize the user made."""
        kind = event.type()
        if kind in {QEvent.Type.Show, QEvent.Type.LayoutRequest}:
            self.fit()
        elif isinstance(event, QResizeEvent) and event.spontaneous():
            self._note_resize(event.size())
        return super().eventFilter(watched, event)

    def _note_resize(self, size: QSize) -> None:
        """Note a resize to another size than the one last asked for while shown: the user's.

        Right after an ask (`FIT_ANSWER_S`), a size no larger than the one asked and within the
        screen is the window system's answer (a clamp): it becomes the size asked.
        """
        asked = self._asked
        if not self._dialog.isVisible() or asked is None or size == asked:
            return
        answer = self._clock() - self._asked_at < FIT_ANSWER_S
        if answer and _clamped(size, asked, self._dialog):
            self._asked = size
            return
        self.user_sized = True


def fit_to_content(dialog: QWidget, clock: Clock = time.monotonic) -> ContentFit:
    """Keep `dialog` as large as its content asks (`ContentFit`); return the fit (it lives as the dialog's child)."""
    return ContentFit(dialog, clock)


class FittedDialog(QDialog):
    """A dialog as large as its content asks, within the screen (`fit_to_content`)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Start empty; the content the subclass adds sizes it."""
        super().__init__(parent)
        self.fit = fit_to_content(self)
