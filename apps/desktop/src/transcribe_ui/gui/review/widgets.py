"""Widgets of the check's page: the review tables (architecture §3.1 "GUI" "Check").

They hold no rule: each shows display data and passes the user's input to its view-model. A
table is a view over `models.ReviewTableModel` (reset only by a new review, repainted per changed
row by an edit), with no widget per row.
"""

from collections.abc import Callable
from functools import partial
from typing import override

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QAbstractItemDelegate,
    QComboBox,
    QHeaderView,
    QPushButton,
    QTableView,
    QWidget,
)

from transcribe_ui.gui.accent import PrimaryButton
from transcribe_ui.gui.review.constants import CHOICE_COLUMN, FOLDER_COLUMN, MIDDLE_COLUMNS
from transcribe_ui.gui.review.index import TableRows
from transcribe_ui.gui.review.table import ChoiceDelegate, ReviewTableModel
from transcribe_ui.gui.tables import set_up_columns, size_columns

# What the upload box's Cancel, Resume and Details do.
type UploadActions = tuple[Callable[[], object], Callable[[], object], Callable[[], object]]


def _call(on_click: Callable[[], object], *_ignored: object) -> None:
    """Call `on_click` without the arguments of the signal (`clicked` passes `checked`)."""
    on_click()


def action_button(
    text: str,
    on_click: Callable[[], object],
    parent: QWidget,
    *,
    primary: bool = False,
) -> QPushButton:
    """Return a button that never reacts to a stray Enter (no default, no auto-default)."""
    button = PrimaryButton(text, parent) if primary else QPushButton(text, parent)
    button.setAutoDefault(False)
    button.setDefault(False)
    button.clicked.connect(partial(_call, on_click))
    return button


class WheelSafeCombo(QComboBox):
    """A combo box the mouse wheel changes only while it has the focus (scrolling past it changes nothing)."""

    def __init__(self, parent: QWidget) -> None:
        """Take the focus by click or Tab only."""
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    @override
    def wheelEvent(self, event: QWheelEvent) -> None:
        """Change the choice only while focused; otherwise let the page scroll."""
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


def _fixed_rows(header: QHeaderView) -> None:
    """Hide the row numbers and keep every row at one height, so no row is measured."""
    header.setVisible(False)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)


def _set_up(table: QTableView) -> None:
    """Fill the width with the folder column (file and folder elided in the middle); one row selected; edit on click."""
    set_up_columns(table, FOLDER_COLUMN, MIDDLE_COLUMNS)
    table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
    triggers = QTableView.EditTrigger.SelectedClicked | QTableView.EditTrigger.EditKeyPressed
    table.setEditTriggers(triggers)


# A row's transcription (item id, language), or its file (item id, None) for a file that needs attention.
type RowKey = tuple[str, str | None]


def _row_of(rows: TableRows, kept: RowKey) -> int | None:
    """Return the row of a transcription, or the first row of a file, in `rows`."""
    item_id, language = kept
    if language is not None:
        return rows.by_key.get((item_id, language))
    return next(iter(rows.by_item.get(item_id, ())), None)


class ReviewTable(QTableView):
    """A review table: a row per transcription (its choice edited in place) or per file that needs attention.

    No widget is made per row: rows have a fixed height and the choice column's combo box exists
    only while a cell is edited (a click on it).
    """

    def __init__(self, model: ReviewTableModel, parent: QWidget) -> None:
        """Show `model`; a click on a choice starts editing it."""
        super().__init__(parent)
        self.setModel(model)
        self.rows = model
        _set_up(self)
        self.setItemDelegateForColumn(CHOICE_COLUMN, ChoiceDelegate(self))
        _fixed_rows(self.verticalHeader())
        self.clicked.connect(self._clicked)
        # The job whose first load sized the columns (later reviews keep the user's widths).
        self._sized_for: str | None = None

    def show_rows(self, batch_id: str | None, *, editable: bool) -> int:
        """Show the latest review's rows, keeping the current row and the scroll position; return their count.

        An open choice editor is closed once choices cannot change (its pick would not be kept).
        """
        if not editable:
            self._close_editor()
        kept = self._current_key()
        scroll = self.verticalScrollBar().value()
        if self.rows.show_rows():
            if batch_id != self._sized_for and self.rows.rowCount():
                self._sized_for = batch_id
                size_columns(self)
            self._restore(kept, scroll)
        return self.rows.rowCount()

    def _current_key(self) -> RowKey | None:
        current = self.currentIndex()
        shapes = self.rows.shown_rows.shapes
        if not current.isValid() or current.row() >= len(shapes):
            return None
        shape = shapes[current.row()]
        return shape.item_id, shape.language

    def _restore(self, kept: RowKey | None, scroll: int) -> None:
        """Select the row of the kept transcription (or file) again, and scroll back to where the table was."""
        found = None if kept is None else _row_of(self.rows.shown_rows, kept)
        if found is not None:
            self.setCurrentIndex(self.rows.index(found, 0))
        self.verticalScrollBar().setValue(scroll)

    def _close_editor(self) -> None:
        editor = self.indexWidget(self.currentIndex())
        if editor is not None:
            self.closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint)

    def _clicked(self, index: QModelIndex) -> None:
        editable = bool(index.flags() & Qt.ItemFlag.ItemIsEditable)
        if index.column() == CHOICE_COLUMN and editable:
            self.edit(index)
