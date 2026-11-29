"""The set-up every table of the GUI shares (architecture §3.1 "GUI" "Tables").

One rule for every table: the columns fill the table's width (its main column stretches, so
the header reaches the right edge and no empty section trails the last column), the other
columns are sized to their contents once per fill, capped at `COLUMN_MAX_CHARS`, and stay
resizable by the user; text that does not fit is elided (paths and file names in the middle)
and shows in full as its tooltip; scrolling moves by pixels, not by whole columns or rows.
A table that is not the main content of its page fits its rows (`fit_rows`): its height is
the header and its rows, at most `TABLE_MAX_ROWS`, and one line while it is empty.
"""

from typing import override

import shiboken6
from PySide6.QtCore import QEvent, QModelIndex, QObject, QPersistentModelIndex, QSize, Qt
from PySide6.QtGui import QHelpEvent, QPainter, QPaintEvent, QPalette
from PySide6.QtGui import Qt as GuiQt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QToolTip,
    QWidget,
)

from transcribe_ui.gui.column_fit import ColumnFitter, RowView, column_header, fitter_of, stretch_room
from transcribe_ui.gui.constants import COLUMN_MAX_CHARS, NO_COLUMNS, TABLE_MAX_ROWS

# A model index as Qt passes it.
type AnyIndex = QModelIndex | QPersistentModelIndex
# The text of a tooltip is one line, as the cell shows it.
NO_WRAP = GuiQt.WhiteSpaceMode.WhiteSpaceNoWrap
# The resize mode of the column that takes the width the others leave.
STRETCH = QHeaderView.ResizeMode.Stretch


class ElidingDelegate(QStyledItemDelegate):
    """Elides the chosen columns' text in the middle; a cell whose text does not fit shows it in full as its tooltip."""

    def __init__(self, middle: frozenset[int], parent: QAbstractItemView) -> None:
        """Elide the text of the columns `middle` in the middle (the others at the right, as Qt does)."""
        super().__init__(parent)
        self._middle = middle

    @override
    def initStyleOption(self, option: QStyleOptionViewItem, index: AnyIndex) -> None:
        """Set the elide mode of the cell's column."""
        super().initStyleOption(option, index)
        if index.column() in self._middle:
            option.textElideMode = Qt.TextElideMode.ElideMiddle

    @override
    def helpEvent(
        self,
        event: QHelpEvent,
        view: QAbstractItemView,
        option: QStyleOptionViewItem,
        index: AnyIndex,
    ) -> bool:
        """Show an elided cell's full text as its tooltip (a cell's own tooltip goes first)."""
        is_tooltip = event.type() == QEvent.Type.ToolTip
        own_tooltip = index.data(Qt.ItemDataRole.ToolTipRole)
        if not is_tooltip or own_tooltip or not self._elided(view, option, index):
            return super().helpEvent(event, view, option, index)
        # As plain text (a file named `<b>x</b>.mp4` shows literally); hidden once the mouse leaves the cell.
        shown = str(index.data(Qt.ItemDataRole.DisplayRole))
        text = GuiQt.convertFromPlainText(shown, NO_WRAP)
        QToolTip.showText(event.globalPos(), text, view, option.rect)
        return True

    def _elided(self, view: QAbstractItemView, option: QStyleOptionViewItem, index: AnyIndex) -> bool:
        shown = QStyleOptionViewItem(option)
        self.initStyleOption(shown, index)
        if not shown.text:
            return False
        style = view.style()
        text_rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, shown, view)
        # The style draws the text inside this margin on each side (`QCommonStyle`).
        margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, None, view) + 1
        room = text_rect.width() - 2 * margin
        return shown.fontMetrics.horizontalAdvance(shown.text) > room


def _set_delegate(view: RowView, delegate: "ElidingDelegate") -> None:
    """Give the view its delegate; one of an earlier set-up is deleted."""
    old = view.itemDelegate()
    view.setItemDelegate(delegate)
    if isinstance(old, ElidingDelegate) and old is not delegate:
        old.deleteLater()


def _fit_columns(view: RowView, stretch: int) -> None:
    """Keep the other columns within the width on every resize (`gui/column_fit.py`); one fitter per view."""
    fitter = fitter_of(view)
    if fitter is None:
        ColumnFitter(view, stretch)
    else:
        fitter.reset(stretch)


def _navigation(view: RowView) -> None:
    """Scroll by pixels both ways (Qt's default on Windows moves a whole column or row per step); Tab leaves the view.

    Qt's tables take Tab for moving between cells and wrap from the last cell to the first, so a
    keyboard user could not leave them; the arrow keys still move between cells.
    """
    view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    view.setTabKeyNavigation(False)


def set_up_columns(view: RowView, stretch: int, middle: frozenset[int] = NO_COLUMNS) -> None:
    """Make the column `stretch` take the width the others leave, elide `middle` in the middle, scroll by pixels.

    Tab moves the focus out of the view (not from cell to cell).

    The model (or the column count) must be set first.
    """
    header = column_header(view)
    header.setStretchLastSection(False)
    # A click selects a row; the header is not drawn bold for it (the architect took it for a fault).
    header.setHighlightSections(False)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    header.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    _navigation(view)
    view.setWordWrap(False)
    _set_delegate(view, ElidingDelegate(middle, view))
    _fit_columns(view, stretch)


def size_columns(view: RowView) -> None:
    """Size every column but the stretched one to its contents, at most `COLUMN_MAX_CHARS` wide (once per fill).

    A width the user dragged is kept (`gui/column_fit.py`).
    """
    fitter = fitter_of(view)
    if fitter is None:
        _measure(view, frozenset())
        return
    with fitter.measuring() as dragged:
        _measure(view, dragged)
    fitter.remember()


def _measure(view: RowView, dragged: frozenset[int]) -> None:
    """Size the columns but the stretched one and those the user dragged to their contents (capped)."""
    header = column_header(view)
    widest = view.fontMetrics().averageCharWidth() * COLUMN_MAX_CHARS
    for column in range(header.count()):
        if header.sectionResizeMode(column) == STRETCH or column in dragged:
            continue
        view.resizeColumnToContents(column)
        if header.sectionSize(column) > widest:
            header.resizeSection(column, widest)


def _stretch_need(view: QTableView) -> int:
    """Return the width the stretched column wants: its contents (at most `COLUMN_MAX_CHARS`), at least its room."""
    header = view.horizontalHeader()
    widest = view.fontMetrics().averageCharWidth() * COLUMN_MAX_CHARS
    needs = [stretch_room(view)]
    for index in range(header.count()):
        if header.sectionResizeMode(index) == STRETCH:
            needed = max(view.sizeHintForColumn(index), header.sectionSizeHint(index))
            needs.append(min(needed, widest))
    return max(needs)


def keep_columns_shown(view: "RowTable") -> None:
    """Make the table never scroll sideways (after `size_columns`): at least as wide as the fitter needs.

    Its least width is the columns' floors and the stretched column's room (what `fit` needs, so
    no column is narrowed past its floor and no horizontal scroll bar shows); it prefers the
    natural widths, so a dialog opens showing the columns whole where the screen allows. Its fitted
    height then does not depend on its width.
    """
    fitter = fitter_of(view)
    if fitter is None:
        return
    outside = 2 * view.frameWidth()
    if view.model().rowCount() > TABLE_MAX_ROWS:
        outside += view.verticalScrollBar().sizeHint().width()
    least, naturals = fitter.widths()
    view.setMinimumWidth(outside + least)
    view.preferred_width = outside + naturals + _stretch_need(view)
    view.updateGeometry()


def fitted_height(view: QTableView) -> int:
    """Return the height that shows the header and the rows, at most `TABLE_MAX_ROWS`, one line when empty."""
    rows = view.model().rowCount()
    # An empty table keeps one line (for its empty text).
    lines = view.verticalHeader().defaultSectionSize()
    if rows:
        shown = range(min(rows, TABLE_MAX_ROWS))
        lines = sum(view.rowHeight(row) for row in shown)
    header = view.horizontalHeader()
    height = 2 * view.frameWidth() + lines
    if not header.isHidden():
        height += header.sizeHint().height()
    scroll_bar = view.horizontalScrollBar()
    if scroll_bar.maximum() > scroll_bar.minimum():
        height += scroll_bar.sizeHint().height()
    return height


class _RowFitter(QObject):
    """Keeps a table's height at `fitted_height` as its rows, header and scroll bar change."""

    def __init__(self, view: QTableView) -> None:
        super().__init__(view)
        self._view = view
        model = view.model()
        for signal in (model.rowsInserted, model.rowsRemoved, model.modelReset, model.layoutChanged):
            signal.connect(self.fit)
        view.horizontalHeader().geometriesChanged.connect(self.fit)
        view.horizontalScrollBar().rangeChanged.connect(self.fit)
        self.fit()

    def fit(self, *_qt_arguments: object) -> None:
        """Set the table's height to what its rows need (not while the table is being deleted: its model goes last)."""
        view = self._view
        if not shiboken6.isValid(view):
            return
        height = fitted_height(view)
        if (view.minimumHeight(), view.maximumHeight()) != (height, height):
            view.setFixedHeight(height)


def fit_rows(view: QTableView) -> None:
    """Keep the table as high as its header and rows (at most `TABLE_MAX_ROWS`; one line when empty).

    The model must be set first; a table that replaces its model calls this again.
    """
    _RowFitter(view)


class RowTable(QTableWidget):
    """A table of texts that shows `empty_text` in its first line while it has no rows."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Start without columns and without an empty text."""
        super().__init__(parent)
        self.empty_text = ""
        # The width the table asks for (`keep_columns_shown`: its columns whole), 0 for Qt's own hint.
        self.preferred_width = 0

    @override
    def sizeHint(self) -> QSize:
        """Return Qt's hint, at least as wide as `preferred_width`."""
        hint = super().sizeHint()
        return QSize(max(hint.width(), self.preferred_width), hint.height())

    def show_empty_text(self, text: str) -> None:
        """Show `text` while the table has no rows ("" shows nothing)."""
        if text != self.empty_text:
            self.empty_text = text
            self.viewport().update()

    @override
    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint the rows, or the empty text in the first line while there is none."""
        super().paintEvent(event)
        if self.rowCount() or not self.empty_text:
            return
        viewport = self.viewport()
        margin = self.fontMetrics().averageCharWidth()
        line = viewport.rect().adjusted(margin, 0, -margin, 0)
        line.setHeight(self.verticalHeader().defaultSectionSize())
        painter = QPainter(viewport)
        painter.setPen(self.palette().color(QPalette.ColorRole.PlaceholderText))
        elide = Qt.TextElideMode.ElideRight
        shown = self.fontMetrics().elidedText(self.empty_text, elide, line.width())
        aligned = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(line, aligned, shown)
        painter.end()


def read_only_cell(text: str) -> QTableWidgetItem:
    """Return a table cell the user can select but neither edit nor tick."""
    cell = QTableWidgetItem(text)
    cell.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
    return cell


def fill_table(table: QTableWidget, rows: list[list[str]]) -> None:
    """Replace the table's rows with read-only cells (the old rows' cell widgets, such as buttons, go with them)."""
    # `setItem` keeps a row's cell widget: emptied first, no button stays wired to an old row's action.
    table.setRowCount(0)
    table.setRowCount(len(rows))
    for row_index, row in enumerate(rows):
        for column_index, text in enumerate(row):
            table.setItem(row_index, column_index, read_only_cell(text))


def row_table(
    columns: list[str],
    parent: QWidget | None,
    *,
    stretch: int,
    middle: frozenset[int] = NO_COLUMNS,
    fit: bool = False,
) -> RowTable:
    """Return a table of whole-row single selection with these column titles (`set_up_columns`; `fit`: `fit_rows`)."""
    table = RowTable(parent)
    table.setColumnCount(len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    set_up_columns(table, stretch, middle)
    if fit:
        fit_rows(table)
    return table
