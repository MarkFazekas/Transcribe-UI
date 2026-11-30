"""The timer of a page that shows progress events: it repaints at most every `PROGRESS_REPAINT_MS`."""

from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer

from transcribe_ui.gui.constants import PROGRESS_REPAINT_MS


def repaint_timer(owner: QObject, repaint: Callable[[], object]) -> QTimer:
    """Return a single-shot timer of `owner` that calls `repaint` `PROGRESS_REPAINT_MS` after it is started."""
    timer = QTimer(owner)
    timer.setSingleShot(True)
    timer.setInterval(PROGRESS_REPAINT_MS)
    timer.timeout.connect(repaint)
    return timer
