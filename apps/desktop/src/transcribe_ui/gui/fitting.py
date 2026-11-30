"""Dialogs as large as their content asks, within the screen (requirements T12).

`fit_to_content` keeps a dialog at least as large as its size hint while its content changes (a
plan that arrives, a longer error), up to `SCREEN_SHARE` of the screen's available area and never
below its least size, until the user resizes it by hand. It never asks the window system for a
size below the dialog's minimum, which Windows corrects with a `setGeometry` warning.
"""

from typing import override

from PySide6.QtCore import QEvent, QObject, QSize
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QDialog, QWidget

from transcribe_ui.gui.constants import SCREEN_SHARE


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


class ContentFit(QObject):
    """Grows its dialog to its content on showing and after each layout change, until the user resizes it."""

    def __init__(self, dialog: QWidget) -> None:
        """Follow `dialog`'s show, layout and resize events."""
        super().__init__(dialog)
        self._dialog = dialog
        # The size last asked for; a resize to another size by the window system is the user's.
        self._asked: QSize | None = None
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
        """Note a resize to another size than the one last asked for while shown: the user's."""
        asked = self._asked
        if self._dialog.isVisible() and asked is not None and size != asked:
            self.user_sized = True


def fit_to_content(dialog: QWidget) -> ContentFit:
    """Keep `dialog` as large as its content asks (`ContentFit`); return the fit (it lives as the dialog's child)."""
    return ContentFit(dialog)


class FittedDialog(QDialog):
    """A dialog as large as its content asks, within the screen (`fit_to_content`)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Start empty; the content the subclass adds sizes it."""
        super().__init__(parent)
        self.fit = fit_to_content(self)
