"""The timer of a page that shows progress events: it repaints at most every `PROGRESS_REPAINT_MS`."""

from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer

from transcribe_ui.gui.constants import PROGRESS_REPAINT_MS, REPAINT_TIMER_NAME


def repaint_timer(owner: QObject, repaint: Callable[[], object]) -> QTimer:
    """Return a single-shot timer of `owner` that calls `repaint` `PROGRESS_REPAINT_MS` after it is started.

    It is named `REPAINT_TIMER_NAME` (`owner.findChild(QTimer, REPAINT_TIMER_NAME)`).
    """
    timer = QTimer(owner)
    timer.setObjectName(REPAINT_TIMER_NAME)
    timer.setSingleShot(True)
    timer.setInterval(PROGRESS_REPAINT_MS)
    timer.timeout.connect(repaint)
    return timer
