"""The window's step bar: the step header of the page shown, at the window's bottom across its full width.

Each page of a step (New job, the job page, review and upload) keeps its own `StepHeader` and
gives it the job's stage as before; `adopt` moves the header here, below the navigation, the
pages and the activity panel. The bar shows the header whose page is visible and hides itself
on the pages without steps (the jobs list, Cloud, Settings). The dialogs of the steps keep
theirs at their own bottom.
"""

from typing import override

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QStackedWidget, QWidget

from transcribe_ui.gui.steps.view import StepHeader


class StepDock(QStackedWidget):
    """The step headers of the window's pages; the one of the visible page is shown."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Start empty and hidden."""
        super().__init__(parent)
        self._headers: list[tuple[QWidget, StepHeader]] = []
        self.hide()

    def adopt(self, header: StepHeader, page: QWidget) -> None:
        """Show `header` here while `page` (the widget it belongs to) is visible."""
        self.addWidget(header)
        self._headers.append((page, header))
        page.installEventFilter(self)
        self._update()

    def shown_header(self) -> StepHeader | None:
        """Return the header shown now, or None while no page of a step is visible."""
        current = self.currentWidget()
        return current if not self.isHidden() and isinstance(current, StepHeader) else None

    @override
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Follow the pages: a page shown or hidden (also with the page or window around it) changes the bar."""
        if event.type() in {QEvent.Type.Show, QEvent.Type.Hide}:
            self._update()
        return super().eventFilter(watched, event)

    def _update(self) -> None:
        visible = (header for page, header in self._headers if page.isVisible())
        shown = next(visible, None)
        if shown is not None:
            self.setCurrentWidget(shown)
        self.setVisible(shown is not None)
