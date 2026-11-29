"""Keeps a table's columns within its width, whatever the platform's fonts and item padding (M8.8).

`size_columns` (`gui/tables.py`) sizes each column but the stretched one to its contents once
per fill; those are the columns' natural widths. A width the user drags becomes that column's
natural width and stays across refills (`size_columns` no longer measures it) until the column
is hidden at a fill (shown again, it is measured afresh) or the table is set up again.

The style decides how wide a cell is: the windows11 style pads every cell, so the same columns
that fit on Linux overflowed on Windows and a horizontal scroll bar appeared. Whenever the view
is resized (and after each sizing), the fitter gives the stretched column at least
`STRETCH_MIN_CHARS` and, when the natural widths do not fit in the rest, narrows the widest
columns first (one common cap) but none below its floor: its title's text with the header's
margins and one character more, or its whole natural width for a column of buttons, tick boxes
or icons, which cannot be elided. The floors are kept as measured: a dragged column, which
`size_columns` leaves alone, keeps the floor of its last measure, and a drag below the floor
lowers it only while that drag lasts. A dragged column never measured (dragged before its first
fill) takes its width at the fill as its floor if it shows buttons, tick boxes or icons, else
the smaller of that width and its title's width. Text that no longer fits is elided. Only a
view too narrow even for the floors scrolls sideways.

A fit never nests: a fit asked for while one runs (its writes resized the viewport, as a scroll
bar that appears) makes the running fit fit again (at most `FIT_PASSES` times, then once more
in the next event loop pass, no further), and one asked for while `size_columns` measures waits
for the fit that follows the measuring.
"""

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from typing import override

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QHeaderView, QStyle, QTableView, QTreeView

from transcribe_ui.gui.constants import FIT_PASSES, FIT_SAMPLE_ROWS, STRETCH_MIN_CHARS

# A view the set-up applies to: a table, or a tree shown as a list of rows.
type RowView = QTableView | QTreeView
# What a cell draws that is never elided: a tick box, an icon (here, not in `gui/constants.py`, which stays
# free of Qt for the modules that must not load it).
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
    for row in range(min(model.rowCount(), FIT_SAMPLE_ROWS)):
        cell = model.index(row, index)
        if view.indexWidget(cell) is not None:
            return True
        if any(cell.data(role) is not None for role in DRAWN_ROLES):
            return True
    return False


def _remembered(view: RowView, index: int) -> Column:
    natural = column_header(view).sectionSize(index)
    if _cannot_elide(view, index):
        return Column(index, natural, natural)
    return Column(index, natural, min(natural, _title_width(view, index)))


def _measured(view: RowView, index: int, earlier: Column | None, *, dragged: bool) -> Column:
    """Return a column as measured at a fill; a dragged one (`size_columns` left it alone) keeps its earlier measure.

    A dragged column's width is the drag, never its measure: its floor stays the one measured
    before, so a drag below the floor does not outlive itself. Never measured, it is taken as it
    is now (its floor its title's, or its whole width for a column that cannot be elided).
    """
    if dragged and earlier is not None:
        return earlier
    return _remembered(view, index)


def _with_width(column: Column, width: int) -> Column:
    """Return the column with `width` as its natural width (its floor lowered to it if wider)."""
    return replace(column, natural=width, floor=min(column.floor, width))


def _shown_columns(header: QHeaderView, stretch: int) -> list[int]:
    """Return the shown columns but the stretched one."""
    indexes = range(header.count())
    shown = [index for index in indexes if not header.isSectionHidden(index)]
    return [index for index in shown if index != stretch]


def _with_drag(column: Column, drags: dict[int, int]) -> Column:
    width = drags.get(column.index)
    return column if width is None else _with_width(column, width)


def _dragged(measured: list[Column], drags: dict[int, int]) -> list[Column]:
    """Return the fitted columns: the measured ones (their own floors) with the drags applied."""
    return [_with_drag(column, drags) for column in measured]


class Depth:
    """How many times a section of code is entered and not left yet (a guard that nests)."""

    def __init__(self) -> None:
        """Start outside."""
        self.count = 0

    @contextmanager
    def inside(self) -> Iterator[None]:
        """Count the block as entered while it runs."""
        # An `ExitStack` callback: the style checks refuse try/finally without `except` (their rule 501).
        with ExitStack() as done:
            self.count += 1
            done.callback(self._left)
            yield

    def _left(self) -> None:
        self.count -= 1


def fit_into(view: RowView, columns: list[Column]) -> None:
    """Size the columns for the view's width as it is now (narrowed to the common cap where needed)."""
    budget = view.viewport().width() - stretch_room(view)
    _apply(column_header(view), columns, capped(columns, budget))


def _apply(header: QHeaderView, columns: list[Column], widths: list[int]) -> None:
    for column, width in zip(columns, widths, strict=True):
        if header.sectionSize(column.index) != width:
            header.resizeSection(column.index, width)


class ColumnFitter(QObject):
    """Fits a view's columns into its width on every resize, keeping widths the user dragged (see the module)."""

    def __init__(self, view: RowView, stretch: int) -> None:
        """Follow `view`'s viewport and header; `stretch` is the column that takes the width the others leave."""
        super().__init__(view)
        self._view = view
        self._stretch = stretch
        # The columns as measured (their own floors), and as fitted: those with the drags applied.
        self._measured: list[Column] = []
        self._columns: list[Column] = []
        # Widths the user dragged, by column: kept across refills.
        self._drags: dict[int, int] = {}
        # Sections are being resized by the app (a fit, a measuring), not by the user.
        self._writing = Depth()
        # A fit is running; a fit asked for meanwhile makes it fit again (`_refit`).
        self._fitting = Depth()
        # `size_columns` measures: no fit until it is done (`remember` fits).
        self._measuring = Depth()
        self._refit = False
        # One more fit is scheduled (a fit stayed unsettled); none is scheduled from that one.
        self._retry_pending = False
        # The scheduled fit runs (it schedules none).
        self._retrying = Depth()
        view.viewport().installEventFilter(self)
        column_header(view).sectionResized.connect(self._resized)

    def reset(self, stretch: int) -> None:
        """Start afresh (the table is set up again): `stretch` stretches, no dragged width or measure is kept."""
        self._stretch = stretch
        self._measured = []
        self._columns = []
        self._drags = {}

    @contextmanager
    def measuring(self) -> Iterator[frozenset[int]]:
        """Let `size_columns` size the columns (not taken as drags); yields the dragged columns it leaves alone."""
        header = column_header(self._view)
        # A column hidden at a fill forgets its drag: shown again, it is measured afresh (`remember`
        # keeps an earlier measure only for a dragged column).
        hidden = [index for index in self._drags if header.isSectionHidden(index)]
        for index in hidden:
            self._drags.pop(index)
        with self._writing.inside(), self._measuring.inside():
            yield frozenset(self._drags)

    def remember(self) -> None:
        """Take the columns' current widths as their natural ones (after sizing to contents), then fit."""
        view = self._view
        kept = _shown_columns(column_header(view), self._stretch)
        earlier = {column.index: column for column in self._measured}
        measured = []
        for index in kept:
            dragged = index in self._drags
            column = _measured(view, index, earlier.get(index), dragged=dragged)
            measured.append(column)
        self._measured = measured
        self._columns = _dragged(measured, self._drags)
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
        """Give each remembered column its natural width, narrowed as far as needed to leave the stretched one room.

        Asked for while a fit runs (the viewport resized by its writes), it makes that fit run again.
        """
        if self._measuring.count:
            return
        if self._fitting.count:
            self._refit = True
            return
        passes = 0
        self._refit = True
        with self._fitting.inside(), self._writing.inside():
            while self._refit and passes < FIT_PASSES:
                self._refit = False
                passes += 1
                fit_into(self._view, self._columns)
        if self._refit and not self._retrying.count and not self._retry_pending:
            # Still unsettled after its passes (a scroll bar that comes and goes): one more fit later,
            # and no further one from that (a layout that never settles keeps its sideways scroll bar).
            self._retry_pending = True
            QTimer.singleShot(0, self, self._retry)

    @override
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Fit again when the viewport changes its size."""
        if event.type() == QEvent.Type.Resize:
            self.fit()
        return False

    def _retry(self) -> None:
        self._retry_pending = False
        with self._retrying.inside():
            self.fit()

    def _resized(self, index: int, old: int, new: int) -> None:
        """A width the user gave a column becomes its natural width; a column hidden or shown forgets its drag."""
        if self._writing.count:
            return
        hidden = column_header(self._view).isSectionHidden(index)
        if hidden or 0 in {old, new}:
            self._drags.pop(index, None)
            return
        if index == self._stretch:
            return
        self._drags[index] = new
        self._columns = _dragged(self._measured, self._drags)


def fitter_of(view: RowView) -> ColumnFitter | None:
    """Return the view's fitter (`set_up_columns` gives every table one)."""
    return view.findChild(ColumnFitter)
