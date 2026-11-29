"""Keeps a table's columns within its width, whatever the platform's fonts and item padding (M8.8).

`size_columns` (`gui/tables.py`) sizes each column but the stretched one to its contents once
per fill; those are the columns' natural widths, and a width the user drags becomes the natural
width of that column. The style decides how wide a cell is: the windows11 style pads every cell,
so the same columns that fit on Linux overflowed on Windows and a horizontal scroll bar appeared.
Whenever the view is resized (and after each sizing), the fitter gives the stretched column at
least `STRETCH_MIN_CHARS` and, when the natural widths do not fit in the rest, narrows the widest
columns first (one common cap) but none below its floor: its title's text with the header's
margins and one character more, or its whole natural width for a column of buttons, tick boxes or
icons, which cannot be elided. Text that no longer fits is elided. Only a view too narrow even
for the floors scrolls sideways.
"""

from contextlib import ExitStack
from dataclasses import dataclass, replace
from typing import override

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QHeaderView, QStyle, QTableView, QTreeView

from transcribe_ui.gui.constants import FIT_SAMPLE_ROWS, STRETCH_MIN_CHARS

# A view the set-up applies to: a table, or a tree shown as a list of rows.
type RowView = QTableView | QTreeView
# What a cell draws that is never elided: a tick box, an icon.
DRAWN_ROLES = (Qt.ItemDataRole.CheckStateRole, Qt.ItemDataRole.DecorationRole)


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


def stretch_room(view: RowView) -> int:
    """Return the least width the stretched column keeps before the others are narrowed."""
    return view.fontMetrics().averageCharWidth() * STRETCH_MIN_CHARS


def _title_width(view: RowView, index: int) -> int:
    """Return the width the column's title needs: its text, the header's margins and one character.

    Not the style's own padding (windows11 pads every section), which must not keep a column
    from narrowing; the character leaves room for the style's extras (a sort mark).
    """
    header = column_header(view)
    model = header.model()
    title = ""
    if model is not None:
        title = str(model.headerData(index, Qt.Orientation.Horizontal) or "")
    margin = header.style().pixelMetric(QStyle.PixelMetric.PM_HeaderMargin, None, header)
    text = header.fontMetrics().horizontalAdvance(title)
    return text + 2 * margin + view.fontMetrics().averageCharWidth()


def _cannot_elide(view: RowView, index: int) -> bool:
    """Return whether the column shows buttons, tick boxes or icons (in its first rows), which cannot be elided."""
    model = view.model()
    rows = min(model.rowCount(), FIT_SAMPLE_ROWS)
    for row in range(rows):
        cell = model.index(row, index)
        drawn = [cell.data(role) for role in DRAWN_ROLES]
        if view.indexWidget(cell) is not None:
            return True
        if any(shown is not None for shown in drawn):
            return True
    return False


def _remembered(view: RowView, index: int) -> Column:
    natural = column_header(view).sectionSize(index)
    if _cannot_elide(view, index):
        return Column(index, natural, natural)
    return Column(index, natural, min(natural, _title_width(view, index)))


def _dragged(column: Column, index: int, width: int) -> Column:
    """Return the column with `width` as its natural width if it is column `index`."""
    if column.index != index:
        return column
    return replace(column, natural=width, floor=min(column.floor, width))


class ColumnFitter(QObject):
    """Fits a view's columns into its width on every resize, keeping widths the user dragged (see the module)."""

    def __init__(self, view: RowView, stretch: int) -> None:
        """Follow `view`'s viewport and header; `stretch` is the column that takes the width the others leave."""
        super().__init__(view)
        self._view = view
        self._stretch = stretch
        self._columns: list[Column] = []
        # The fitter is resizing sections itself (not the user).
        self._fitting = False
        view.viewport().installEventFilter(self)
        column_header(view).sectionResized.connect(self._resized)

    def remember(self) -> None:
        """Take the columns' current widths as their natural ones (after sizing to contents), then fit."""
        view = self._view
        kept = self._kept(column_header(view))
        self._columns = [_remembered(view, index) for index in kept]
        self.fit()

    def natural_width(self, index: int) -> int | None:
        """Return a column's natural width (None: not remembered, as the stretched one)."""
        found = [column.natural for column in self._columns if column.index == index]
        return found[0] if found else None

    def widths(self) -> tuple[int, int]:
        """Return the narrowest viewport that never scrolls sideways (floors and room), and the columns' natural sum."""
        floors = sum(column.floor for column in self._columns)
        naturals = sum(column.natural for column in self._columns)
        return floors + stretch_room(self._view), naturals

    def fit(self) -> None:
        """Give each remembered column its natural width, narrowed as far as needed to leave the stretched one room."""
        view = self._view
        budget = view.viewport().width() - stretch_room(view)
        widths = capped(self._columns, budget)
        # An `ExitStack` callback: the style checks refuse try/finally without `except` (their rule 501).
        with ExitStack() as done:
            self._fitting = True
            done.callback(self._fitted)
            self._apply(column_header(view), widths)

    @override
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Fit again when the viewport changes its size."""
        if event.type() == QEvent.Type.Resize:
            self.fit()
        return False

    def _fitted(self) -> None:
        self._fitting = False

    def _apply(self, header: QHeaderView, widths: list[int]) -> None:
        for column, width in zip(self._columns, widths, strict=True):
            if header.sectionSize(column.index) != width:
                header.resizeSection(column.index, width)

    def _resized(self, index: int, _old: int, new: int) -> None:
        """A width the user (or Qt, outside a fit) gave a column becomes its natural width."""
        if self._fitting:
            return
        self._columns = [_dragged(column, index, new) for column in self._columns]

    def _kept(self, header: QHeaderView) -> list[int]:
        """Return the shown columns but the stretched one."""
        indexes = range(header.count())
        shown = [index for index in indexes if not header.isSectionHidden(index)]
        return [index for index in shown if index != self._stretch]


def fitter_of(view: RowView) -> ColumnFitter | None:
    """Return the view's fitter (`set_up_columns` gives every table one)."""
    return view.findChild(ColumnFitter)
