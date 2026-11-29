"""The page area of the main window: left navigation, the pages, and the writer-lock notice.

Each area registers its page under its key (`add_page` replaces the placeholder registered by
the shell). A page can have an indented entry below its own in the navigation
(`gui/navigation/`; the open job below Jobs), selected while the page shows. The step bar of the
pages (`gui/steps/dock.py`) is created here and placed by the window. While another process
holds the writer lock, a page that needs the database is replaced by the notice with Retry;
pages that need none (Settings) stay usable.
"""

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from transcribe_ui.gui.constants import PAGES
from transcribe_ui.gui.dialogs import wrapped_label
from transcribe_ui.gui.navigation.view import NavigationList
from transcribe_ui.gui.steps.dock import StepDock
from transcribe_ui.gui.texts import page_title
from transcribe_ui.gui.writer_lock import WriterLockGate
from transcribe_ui.i18n.catalog import tr


class LockNotice(QWidget):
    """Shown instead of the pages that need the database while another process holds the writer lock."""

    def __init__(self, lock: WriterLockGate, parent: QWidget | None = None) -> None:
        """Bind to the gate; Retry probes again."""
        super().__init__(parent)
        self._lock = lock
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Transcribe-UI is busy in another window"), self))
        busy = tr(
            "Another Transcribe-UI (a second window or a command-line run) is using the job database. "
            "Settings, accounts and the cloud setup stay usable; close the other one, then Retry.",
        )
        layout.addWidget(wrapped_label(busy, self))
        self.message = wrapped_label(lock.message, self)
        layout.addWidget(self.message)
        self.retry_button = QPushButton(tr("Retry"), self)
        self.retry_button.clicked.connect(lock.retry)
        layout.addWidget(self.retry_button)
        layout.addStretch()
        lock.subscribe(self._refresh)

    def _refresh(self) -> None:
        self.message.setText(self._lock.message)


def placeholder(parent: QWidget) -> QWidget:
    """Return the page shown until the part that builds a page registers it."""
    label = QLabel(tr("This page is not available yet."), parent)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


def add_placeholders(area: "PageArea", parent: QWidget) -> None:
    """Register a placeholder for every page of the navigation, in order (each part replaces its own)."""
    for key, needs_database in PAGES:
        area.add_page(key, page_title(key), placeholder(parent), needs_database=needs_database)


@dataclass(frozen=True)
class _Page:
    widget: QWidget
    needs_database: bool
    # What the stack shows: the page in a scroll area (`scrolled`), or the page itself when it scrolls.
    holder: QWidget


def scrolled(page: QWidget, parent: QWidget) -> QWidget:
    """Return what shows `page` in the stack: a scroll area around it, unless it is one itself.

    The page fills the area while the window is large enough and scrolls when it is smaller, so no
    page makes the window larger than a small screen (the window fits 1280x720 with Windows'
    padded controls and large fonts; architecture §3.1 "Shell").
    """
    if isinstance(page, QScrollArea):
        return page
    area = QScrollArea(parent)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    # Not a Tab stop of its own: Tab goes to the page's controls (the area scrolls to them).
    area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    area.setWidget(page)
    return area


class PageArea(QWidget):
    """The navigation list and the visible page (or the writer-lock notice); the bar of the pages' steps.

    The step bar (`step_bar`) shows the step header of the visible page; the window places it at its
    bottom, across its full width.
    """

    def __init__(self, lock: WriterLockGate, parent: QWidget | None = None) -> None:
        """Start without pages; the notice follows `lock`."""
        super().__init__(parent)
        self._lock = lock
        self.navigation = NavigationList(self)
        self.stack = QStackedWidget(self)
        self.step_bar = StepDock(self)
        self.notice = LockNotice(lock, self)
        self._body = QStackedWidget(self)
        self._body.addWidget(self.stack)
        self._body.addWidget(self.notice)
        layout = QHBoxLayout(self)
        layout.addWidget(self.navigation, 1)
        layout.addWidget(self._body, 4)
        self._pages: dict[str, _Page] = {}
        self.navigation.currentRowChanged.connect(self._on_row)
        lock.subscribe(self._update)

    def add_page(self, key: str, title: str, widget: QWidget, *, needs_database: bool) -> None:
        """Register a page under `key` (replacing the page or placeholder registered before)."""
        previous = self._pages.get(key)
        holder = scrolled(widget, self.stack)
        self._pages[key] = _Page(widget, needs_database, holder)
        if previous is None:
            self.stack.addWidget(holder)
            self.navigation.add_page(key, title)
            if self.navigation.currentRow() < 0:
                self.navigation.setCurrentRow(0)
            return
        index = self.stack.indexOf(previous.holder)
        self.stack.removeWidget(previous.holder)
        previous.holder.deleteLater()
        self.stack.insertWidget(index, holder)
        self.stack.setCurrentWidget(self._pages[self.current_page()].holder)

    def page(self, key: str) -> QWidget:
        """Return the page registered under `key`."""
        return self._pages[key].widget

    def current_page(self) -> str:
        """Return the key of the selected page (an entry below a page selects that page)."""
        return self.navigation.key_at(self.navigation.currentRow())

    def show_page(self, key: str) -> None:
        """Select the page of `key`: the entry below it while it has one (the page shows what it names)."""
        self.navigation.select_page(key)

    def notice_shown(self) -> bool:
        """Return whether the writer-lock notice is shown instead of the selected page."""
        return self._body.currentWidget() is self.notice

    def _on_row(self, row: int) -> None:
        if row >= 0:
            page = self._pages[self.navigation.key_at(row)]
            self.stack.setCurrentWidget(page.holder)
            self._update()

    def _update(self) -> None:
        if self.navigation.currentRow() < 0:
            return
        needs_database = self._pages[self.current_page()].needs_database
        busy = self._lock.state == "busy" and needs_database
        self._body.setCurrentWidget(self.notice if busy else self.stack)
