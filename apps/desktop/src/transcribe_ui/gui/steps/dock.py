"""The window's step bar: the step header of the page shown, at the window's bottom across its full width.

Each page of a step (New job, the job page, review and upload) keeps its own `StepHeader` and
gives it the job's stage as before; `adopt` moves the header here, below the navigation, the
pages and the activity panel.

Back and Next come right after the page's own controls in the Tab order (`order_tabs`). Qt
leaves a moved widget at its old place in the window's focus chain and appends the controls a
page builds later (a job's buttons, the languages offered) at the chain's end, so the shown
page's Tab stops (`gui/focus.py` `tab_stops`) are chained again, in the order of the page's
widget tree, whenever the bar changes page and before each Tab; a chain already in order is left
as it is.

The bar shows the header whose page is visible; on the pages without steps (the jobs list,
Cloud, Settings) it shows an empty space of the same height, so the pages above it keep their
height when the user switches pages. The dialogs of the steps keep theirs at their own bottom.
"""

from typing import override

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QStackedWidget, QWidget

from transcribe_ui.gui.focus import chain_after, stops_from, tab_stops
from transcribe_ui.gui.steps.view import StepHeader


def _chain(page: QWidget, header: StepHeader) -> None:
    """Chain the page's Tab stops one after the other, then the header's Back and Next (unless already so)."""
    chain = [*tab_stops(page), header.back_button, header.next_button]
    # Already chained: no other Tab stop lies between two of them.
    if stops_from(chain[0], len(chain)) == chain:
        return
    first, *rest = chain
    chain_after(first, rest)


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
        page.installEventFilter(self)
        self._update()

    def order_tabs(self) -> None:
        """Chain the shown page's Tab stops one after the other, then its Back and Next (unless already so)."""
        for page, header in self._headers:
            if header is self.currentWidget():
                _chain(page, header)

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
        self.order_tabs()
