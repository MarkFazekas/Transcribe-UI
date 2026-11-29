"""The window's step bar: the step header of the page shown, at the window's bottom across its full width.

Each page of a step (New job, the job page, review and upload) keeps its own `StepHeader` and
gives it the job's stage as before; `adopt` moves the header here, below the navigation, the
pages and the activity panel, and puts its Back and Next right after the page's own controls in
the Tab order. The bar shows the header whose page is visible; on the pages without steps (the
jobs list, Cloud, Settings) it shows an empty space of the same height, so the pages above it
keep their height when the user switches pages. The dialogs of the steps keep theirs at their
own bottom.
"""

from typing import override

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QStackedWidget, QWidget

from transcribe_ui.gui.steps.view import StepHeader


def _last_control(page: QWidget) -> QWidget:
    """Return the last widget of `page`'s part of the Tab order (the page itself without any)."""
    last = page
    widget = page.nextInFocusChain()
    while widget is not None and widget is not page and page.isAncestorOf(widget):
        last = widget
        widget = widget.nextInFocusChain()
    return last


class StepDock(QStackedWidget):
    """The step headers of the window's pages; the one of the visible page is shown, else an empty space."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Start empty: the space only."""
        super().__init__(parent)
        self._headers: list[tuple[QWidget, StepHeader]] = []
        # Shown on the pages without steps; the bar keeps the height of its headers.
        self.empty = QWidget(self)
        self.addWidget(self.empty)

    def adopt(self, header: StepHeader, page: QWidget) -> None:
        """Show `header` here while `page` (the widget it belongs to) is visible; Tab goes from the page to it."""
        self.addWidget(header)
        self._headers.append((page, header))
        QWidget.setTabOrder(_last_control(page), header.back_button)
        QWidget.setTabOrder(header.back_button, header.next_button)
        page.installEventFilter(self)
        self._update()

    def shown_header(self) -> StepHeader | None:
        """Return the header shown now, or None while no page of a step is visible."""
        current = self.currentWidget()
        return current if isinstance(current, StepHeader) else None

    @override
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Follow the pages: a page shown or hidden (also with the page or window around it) changes the bar."""
        if event.type() in {QEvent.Type.Show, QEvent.Type.Hide}:
            self._update()
        return super().eventFilter(watched, event)

    def _update(self) -> None:
        visible = (header for page, header in self._headers if page.isVisible())
        self.setCurrentWidget(next(visible, self.empty))
