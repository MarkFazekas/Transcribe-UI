"""The download's outlet in the window and the Qt timer of its plan's delay (architecture §3.1 "GUI" "Download")."""

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer

from transcribe_ui.gui.constants import STATUS_MESSAGE_MS
from transcribe_ui.gui.download.constants import PLAN_DELAY_MS
from transcribe_ui.gui.feedback import ConfirmationView, ErrorView

if TYPE_CHECKING:
    from transcribe_ui.gui.dialogs import ConfirmationDialog
    from transcribe_ui.gui.shell import MainWindow


class PageOutlet:
    """The download's outlet in the window: the bus, its dialogs, and the status bar."""

    def __init__(self, window: "MainWindow") -> None:
        """Emit on `window`'s bus; confirmations and errors open over the window."""
        self._window = window
        # The confirmation asked last (kept for tests).
        self.dialog: ConfirmationDialog | None = None

    def emit(self, signal_name: str, *arguments: object) -> None:
        """Emit the bus signal `signal_name` with `arguments`."""
        getattr(self._window.context.signals, signal_name).emit(*arguments)

    def confirm(self, view: ConfirmationView, on_confirm: Callable[[], None]) -> None:
        """Ask the confirmation (files would be replaced); Confirm calls `on_confirm`."""
        self.dialog = self._window.show_confirmation(view, on_confirm)

    def show_error(self, view: ErrorView, retry: Callable[[], object] | None) -> None:
        """Open the window's error dialog (its fix buttons open pages, Retry calls `retry`)."""
        self._window.show_error(view, retry)

    def job_label(self, batch_id: str) -> str:
        """Return how the window names the job (its name once the window has seen it, T15)."""
        return self._window.context.job_names.label(batch_id)

    def show_status(self, text: str) -> None:
        """Show a short message in the status bar."""
        self._window.statusBar().showMessage(text, STATUS_MESSAGE_MS)


class QtDeferral:
    """The `Deferral` of the download page: a single-shot Qt timer of `PLAN_DELAY_MS`."""

    def __init__(self, parent: QObject) -> None:
        """Run the timer on the GUI thread, owned by `parent`."""
        self._timer = QTimer(parent)
        self._timer.setSingleShot(True)
        self._timer.setInterval(PLAN_DELAY_MS)
        self._timer.timeout.connect(self._fire)
        self._callback: Callable[[], None] | None = None

    def call_later(self, callback: Callable[[], None]) -> None:
        """Call `callback` after the delay (a pending call is replaced and its delay starts again)."""
        self._callback = callback
        self._timer.start()

    def cancel(self) -> None:
        """Drop the pending call, if any."""
        self._timer.stop()
        self._callback = None

    def _fire(self) -> None:
        callback = self._callback
        self._callback = None
        if callback is not None:
            callback()
