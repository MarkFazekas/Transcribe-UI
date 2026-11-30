"""The main window and the wiring of the bus (architecture §3.1 "GUI").

Areas register their page (`add_page` replaces the placeholder of its key) and connect the action
signals they handle with `connect_handler`, each from its install function, called by
`gui/areas.py` (one line each). The window
decides no business rule: errors and confirmations come from the backend, and the close
question (Q30, `gui/closing.py`) sends no request.
"""

from collections.abc import Callable
from functools import partial
from typing import override

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QMainWindow, QVBoxLayout, QWidget

from transcribe_ui.gui import constants
from transcribe_ui.gui.activity_view import ActivityPanel
from transcribe_ui.gui.areas import install_areas
from transcribe_ui.gui.closing import CloseGuard
from transcribe_ui.gui.context import GuiContext
from transcribe_ui.gui.dialogs import ConfirmationDialog, ErrorDialog
from transcribe_ui.gui.feedback import ConfirmationView, ErrorView, Fix
from transcribe_ui.gui.pages import PageArea, add_placeholders
from transcribe_ui.gui.signals import ACTION_SIGNALS, StartupSlot
from transcribe_ui.i18n.catalog import tr


class MainWindow(QMainWindow):
    """Left navigation of the four pages (Q33), the page area, the activity panel and the step bar at the bottom."""

    def __init__(self, context: GuiContext) -> None:
        """Build the shell with a placeholder per page."""
        super().__init__()
        self.context = context
        self.setWindowTitle(constants.WINDOW_TITLE)
        self.pages = PageArea(context.lock, self)
        self.activity_panel = ActivityPanel(context.activity, self.show_error, self)
        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.addWidget(self.pages, 1)
        layout.addWidget(self.activity_panel)
        # The step header of the page shown, across the window's full width at its bottom.
        layout.addWidget(self.pages.step_bar)
        self.setCentralWidget(central)
        # Usable at its least size: the pages scroll below their own size (`pages.scrolled`).
        self.setMinimumSize(*constants.MINIMUM_WINDOW_SIZE)
        self.closing = CloseGuard(self, context.executor, context.quit_now, self._run_active)
        self.dialog: ErrorDialog | ConfirmationDialog | None = None
        self._handled: set[str] = set()
        add_placeholders(self.pages, self)

    def connect_handler(self, signal_name: str, slot: Callable[..., object]) -> None:
        """Connect the handler of an area to the action signal `signal_name` (`ACTION_SIGNALS`)."""
        self._handled.add(signal_name)
        getattr(self.context.signals, signal_name).connect(slot)

    def connect_fallbacks(self) -> None:
        """Answer every action signal without a handler with "Not available yet"."""
        for signal_name in ACTION_SIGNALS:
            fallback = partial(self._unhandled, signal_name)
            getattr(self.context.signals, signal_name).connect(fallback)

    def show_error(
        self,
        view: ErrorView,
        retry: Callable[[], object] | None = None,
        over: QWidget | None = None,
    ) -> ErrorDialog:
        """Open the error dialog over `over` (default: the window).

        Its fix opens a page, or (`app_busy`) calls `retry` and probes the lock.
        """
        fix = partial(_apply_fix, self.context, retry)
        dialog = ErrorDialog(view, self.context.log_dir, fix, over or self)
        self.dialog = dialog
        dialog.open()
        return dialog

    def show_confirmation(self, view: ConfirmationView, on_confirm: Callable[[], None]) -> ConfirmationDialog:
        """Open the confirmation dialog; Confirm calls `on_confirm` (which re-sends the confirmed request)."""
        dialog = ConfirmationDialog(view, self)
        dialog.accepted.connect(on_confirm)
        self.dialog = dialog
        dialog.open()
        return dialog

    def busy(self) -> bool:
        """Return whether a call has not completed yet."""
        return self.context.executor.pending() > 0

    @override
    def focusNextPrevChild(self, forward: bool) -> bool:
        """Move the focus for Tab or Shift+Tab, the page's controls chained with its Back and Next first.

        Every Tab inside the window reaches here; a page may have built controls since the last one.
        """
        self.pages.step_bar.order_tabs()
        return super().focusNextPrevChild(forward)

    @override
    def closeEvent(self, event: QCloseEvent) -> None:
        """Close at once when nothing is in flight; otherwise ask (Q30), stop the calls and wait."""
        if self.closing.allows_close():
            event.accept()
        else:
            event.ignore()

    def _run_active(self) -> bool:
        # Read when asked: the cloud page sets `run_active` after the window was built.
        return self.context.run_active()

    def _unhandled(self, signal_name: str, *_arguments: object) -> None:
        if signal_name not in self._handled:
            self.statusBar().showMessage(tr("Not available yet."), constants.STATUS_MESSAGE_MS)


def _apply_fix(context: GuiContext, retry: Callable[[], object] | None, fix: Fix) -> None:
    """Carry out the fix of an error dialog: open a page or a job, or (`app_busy`) retry."""
    signals = context.signals
    if fix.kind == "accounts":
        signals.open_settings.emit(constants.SECTION_ACCOUNTS)
    elif fix.kind == "cloud_setup":
        signals.open_settings.emit(constants.SECTION_CLOUD_SETUP)
    elif fix.kind == "open_batch":
        signals.open_job.emit(fix.argument)
    else:
        # `app_busy`: re-send the failed request (if any) and probe the writer lock, so the
        # lock notice also learns when the other process has let go.
        if retry is not None:
            retry()
        context.lock.retry()


def _opening_side(index: int, room: int) -> int:
    inside = room - constants.WINDOW_FRAME_ROOM[index]
    fitting = min(constants.DEFAULT_WINDOW_SIZE[index], inside)
    return max(fitting, constants.MINIMUM_WINDOW_SIZE[index])


def opening_size(available: tuple[int, int]) -> tuple[int, int]:
    """Return the size the window opens at on a screen with `available` room (width, height), in pixels.

    `DEFAULT_WINDOW_SIZE`, smaller where the screen leaves less (its frame and title bar get
    `WINDOW_FRAME_ROOM`), never below `MINIMUM_WINDOW_SIZE`.
    """
    width, height = available
    return _opening_side(0, width), _opening_side(1, height)


def show_on_screen(window: QWidget) -> None:
    """Show the window at its opening size on its screen (`opening_size`)."""
    room = window.screen().availableGeometry()
    width, height = opening_size((room.width(), room.height()))
    window.resize(width, height)
    window.show()


def _connect_navigation(window: MainWindow) -> None:
    signals = window.context.signals
    pages = window.pages
    signals.open_job.connect(lambda _batch_id: pages.show_page(constants.PAGE_JOBS))
    signals.open_step.connect(lambda _batch_id, _step: pages.show_page(constants.PAGE_JOBS))
    signals.open_jobs.connect(partial(pages.show_page, constants.PAGE_JOBS))
    signals.open_new_job.connect(partial(pages.show_page, constants.PAGE_NEW_JOB))
    signals.open_cloud.connect(lambda _section: pages.show_page(constants.PAGE_CLOUD))
    signals.open_settings.connect(lambda _section: pages.show_page(constants.PAGE_SETTINGS))


def _observe_answers(context: GuiContext) -> None:
    """Show every answer to the writer lock (`app_busy`) and to the jobs' names (their summaries)."""
    context.executor.observe(context.lock.note)
    context.executor.observe(context.job_names.note)


def build_shell(context: GuiContext) -> MainWindow:
    """Build the window and wire the bus: navigation, fallbacks, the start-up probe of the writer lock.

    The executor closes with the window, so a late answer never reaches the window's deleted
    views. A view deleted before its window must call the function `subscribe` returned.
    """
    window = MainWindow(context)
    # Once the window is deleted, answers still on their way reach none of its views.
    window.destroyed.connect(context.executor.close)
    _connect_navigation(window)
    install_areas(window)
    window.connect_fallbacks()
    _observe_answers(context)
    context.hooks.register(StartupSlot.DATABASE, context.lock.probe)
    context.lock.when_acquired(partial(context.signals.batches_changed.emit, ()))
    context.lock.when_acquired(context.signals.runs_changed.emit)
    return window
