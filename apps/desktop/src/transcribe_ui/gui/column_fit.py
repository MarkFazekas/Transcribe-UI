"""Keeps a table's columns within its width, whatever the platform's fonts and item padding (M8.8).

`size_columns` (`gui/tables.py`) sizes each column but the stretched one to its contents once per
fill; those are the columns' natural widths. The style decides how wide a cell is: the windows11
style pads every cell, so the same columns that fit on Linux overflowed on Windows and a
horizontal scroll bar appeared. Whenever the view is resized (and after each sizing), the fitter
gives the stretched column at least `STRETCH_MIN_CHARS` and, when the natural widths do not fit
in the rest, narrows the widest columns first (one common cap) but none below its title's text
and the header's margins; text that no longer fits is elided. Only a view too narrow even for the headers scrolls.
"""

from dataclasses import dataclass
from typing import override

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QHeaderView, QStyle, QTableView, QTreeView

from transcribe_ui.gui.constants import STRETCH_MIN_CHARS

# A view the set-up applies to: a table, or a tree shown as a list of rows.
type RowView = QTableView | QTreeView
# The space a header keeps on each side of its title (`QStyle` pixel metric).
HEADER_MARGIN = QStyle.PixelMetric.PM_HeaderMargin


@dataclass(frozen=True)
class Column:
    """A column the fitter keeps: its index, its natural width and the least width it is narrowed to."""

    index: int
    natural: int
    floor: int

    def at_cap(self, cap: int) -> int:
        """Return its width under a common cap (never below its floor)."""
        return max(self.floor, min(self.natural, cap))


def column_header(view: RowView) -> QHeaderView:
    """Return the header above the view's columns."""
    return view.horizontalHeader() if isinstance(view, QTableView) else view.header()


def _fits(columns: list[Column], cap: int, budget: int) -> bool:
    return sum(column.at_cap(cap) for column in columns) <= budget


def capped(columns: list[Column], budget: int) -> list[int]:
    """Return the columns' widths under the largest common cap whose sum fits `budget` (floors kept)."""
    low = 0
    high = max((column.natural for column in columns), default=0)
    while low < high:
        cap = (low + high + 1) // 2
        if _fits(columns, cap, budget):
            low = cap
        else:
            high = cap - 1
    return [column.at_cap(low) for column in columns]


def _title_width(header: QHeaderView, index: int) -> int:
    """Return the width the column's title needs: its text and the header's margins, not the style's padding.

    A style's own padding (windows11 pads every section) must not keep a column from narrowing.
    """
    model = header.model()
    title = ""
    if model is not None:
        title = str(model.headerData(index, Qt.Orientation.Horizontal) or "")
    margin = header.style().pixelMetric(HEADER_MARGIN, None, header)
    return header.fontMetrics().horizontalAdvance(title) + 2 * margin


def _remembered(header: QHeaderView, index: int) -> Column:
    natural = header.sectionSize(index)
    return Column(index, natural, min(natural, _title_width(header, index)))


class ColumnFitter(QObject):
    """Fits a view's columns into its width on every resize (see the module)."""

    def __init__(self, view: RowView, stretch: int) -> None:
        """Follow `view`'s viewport; `stretch` is the column that takes the width the others leave."""
        super().__init__(view)
        self._view = view
        self._stretch = stretch
        self._columns: list[Column] = []
        view.viewport().installEventFilter(self)

    def remember(self) -> None:
        """Take the columns' current widths as their natural ones (after sizing to contents), then fit."""
        header = column_header(self._view)
        self._columns = [_remembered(header, index) for index in self._kept(header)]
        self.fit()

    def natural_width(self, index: int) -> int | None:
        """Return a column's natural width (None: not remembered, as the stretched one)."""
        naturals = {column.index: column.natural for column in self._columns}
        return naturals.get(index)

    def fit(self) -> None:
        """Give each remembered column its natural width, narrowed as far as needed to leave the stretched one room."""
        view = self._view
        header = column_header(view)
        room = view.fontMetrics().averageCharWidth() * STRETCH_MIN_CHARS
        widths = capped(self._columns, view.viewport().width() - room)
        for column, width in zip(self._columns, widths, strict=True):
            if header.sectionSize(column.index) != width:
                header.resizeSection(column.index, width)

    @override
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Fit again when the viewport changes its size."""
        if event.type() == QEvent.Type.Resize:
            self.fit()
        return False

    def _kept(self, header: QHeaderView) -> list[int]:
        """Return the shown columns but the stretched one."""
        indexes = range(header.count())
        shown = [index for index in indexes if not header.isSectionHidden(index)]
        return [index for index in shown if index != self._stretch]


def fitter_of(view: RowView) -> ColumnFitter | None:
    """Return the view's fitter (`set_up_columns` gives every table one)."""
    return view.findChild(ColumnFitter)
