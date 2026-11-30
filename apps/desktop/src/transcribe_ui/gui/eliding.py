"""A one-line label cut in the middle with "…" when it is too narrow (a path keeps its start and its file name)."""

from typing import override

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPainter, QPaintEvent
from PySide6.QtGui import Qt as GuiQt
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from transcribe_ui.gui.constants import ELIDED_LEAST_TEXT


class ElidingLabel(QLabel):
    """A label that never makes its row wider: a text longer than its width is cut in the middle, whole as tooltip."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Start empty; the label takes the width its row leaves it."""
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    @override
    def setText(self, text: str) -> None:
        """Show `text`; its full text is the tooltip (none while it is empty)."""
        super().setText(text)
        # As plain text: a path with markup in it shows as it is.
        self.setToolTip(GuiQt.convertFromPlainText(text) if text else "")

    @override
    def minimumSizeHint(self) -> QSize:
        """Return the least size: room for `ELIDED_LEAST_TEXT`."""
        metrics = self.fontMetrics()
        return QSize(metrics.horizontalAdvance(ELIDED_LEAST_TEXT), metrics.height())

    @override
    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint the text, cut in the middle to the width it has."""
        area = self.contentsRect()
        middle = Qt.TextElideMode.ElideMiddle
        metrics = self.fontMetrics()
        shown = metrics.elidedText(self.text(), middle, area.width())
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(area, int(self.alignment().value), shown)
        painter.end()
