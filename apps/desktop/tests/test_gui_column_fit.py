"""The columns fit their table's width whatever the style's padding (`gui/column_fit.py`; pytest-qt, offscreen; M8.8).

Windows CI showed the job page's table with 1307 px of columns in a 984 px viewport: the
windows11 style pads every cell. `PaddedStyle` pads as much here. The fitter narrows the widest
columns first, never below their floors, keeps widths the user dragged, never narrows a column of
buttons or tick boxes, and the start dialog's least width is what the fitter needs.
"""

from PySide6.QtWidgets import QApplication, QPushButton
from pytestqt.qtbot import QtBot

from support.tables import JOB_COLUMNS, TABLE_HEIGHT, TABLE_WIDTH, job_table, padded
from transcribe_ui.gui.column_fit import fitter_of, stretch_room
from transcribe_ui.gui.jobs.constants import FILE_COLUMN, PATH_COLUMN
from transcribe_ui.gui.tables import RowTable, fill_table, keep_columns_shown, row_table, size_columns

# Width of a table too narrow for anything but the columns' floors, in pixels.
NARROW_WIDTH = 300
# A column dragged by the user, and the width it is dragged to (it fits a normal window).
DRAGGED_COLUMN = 3
DRAGGED_WIDTH = 150
# Columns of a table with a button column (as the Cloud page's machines).
BUTTON_COLUMNS = ("Kind", "Name", "Status (Runpod)", "Role", "Action")
# The column holding the buttons, and the stretched one.
ACTION_COLUMN = 4
NAME_COLUMN = 1


def _naturals(table: RowTable) -> dict[int, int]:
    fitter = fitter_of(table)
    assert fitter is not None
    found = {column: fitter.natural_width(column) for column in range(table.columnCount())}
    return {column: width for column, width in found.items() if width is not None}


def _widths(table: RowTable) -> dict[int, int]:
    header = table.horizontalHeader()
    return {column: header.sectionSize(column) for column in _naturals(table)}


def _resized(table: RowTable, width: int) -> None:
    table.resize(width, TABLE_HEIGHT)
    QApplication.processEvents()


def test_windows_padding_still_fits(qtbot: QtBot) -> None:
    """The padded columns overflow at their natural widths; narrowed, the path keeps its room and no bar shows."""
    table = job_table(qtbot, windows_padding=True)
    header = table.horizontalHeader()
    viewport = table.viewport().width()
    assert sum(_naturals(table).values()) + stretch_room(table) > viewport
    assert (table.horizontalScrollBar().maximum(), header.length()) == (0, viewport)
    assert header.sectionSize(PATH_COLUMN) >= stretch_room(table)


def test_a_wider_table_gives_the_widths_back(qtbot: QtBot) -> None:
    """Widened, every narrowed column has its natural width again; very narrow, they stop at their floors."""
    table = job_table(qtbot, windows_padding=True)
    narrowed = _widths(table)
    _resized(table, 2 * TABLE_WIDTH)
    widened = _widths(table)
    assert (widened, widened == narrowed) == (_naturals(table), False)
    _resized(table, NARROW_WIDTH)
    floors = _widths(table)
    _resized(table, NARROW_WIDTH // 2)
    assert floors == _widths(table)
    assert table.horizontalScrollBar().maximum() > 0


def test_a_dragged_width_is_kept(qtbot: QtBot) -> None:
    """A width the user drags stays when the table is resized (while it fits)."""
    table = job_table(qtbot)
    table.horizontalHeader().resizeSection(DRAGGED_COLUMN, DRAGGED_WIDTH)
    _resized(table, TABLE_WIDTH + 1)
    _resized(table, TABLE_WIDTH)
    assert table.horizontalHeader().sectionSize(DRAGGED_COLUMN) == DRAGGED_WIDTH


def test_hidden_columns_are_left_alone(qtbot: QtBot) -> None:
    """A hidden column is neither fitted nor shown again."""
    table = job_table(qtbot, windows_padding=True)
    table.hideColumn(FILE_COLUMN)
    size_columns(table)
    _resized(table, TABLE_WIDTH)
    assert FILE_COLUMN not in _naturals(table)
    assert table.isColumnHidden(FILE_COLUMN)
    assert table.horizontalScrollBar().maximum() == 0


def _button_table(qtbot: QtBot) -> RowTable:
    table = row_table(list(BUTTON_COLUMNS), None, stretch=NAME_COLUMN)
    padded(table)
    qtbot.addWidget(table)
    fill_table(table, [["Pod", "transcribe-ui-run", "RUNNING", "left over", ""]])
    table.setCellWidget(0, ACTION_COLUMN, QPushButton("Terminate", table))
    table.resize(TABLE_WIDTH, TABLE_HEIGHT)
    table.show()
    qtbot.waitExposed(table)
    size_columns(table)
    QApplication.processEvents()
    return table


def test_a_button_column_is_never_narrowed(qtbot: QtBot) -> None:
    """Narrowed to its floors, the table keeps its button column whole."""
    table = _button_table(qtbot)
    natural = _naturals(table)[ACTION_COLUMN]
    _resized(table, NARROW_WIDTH)
    assert table.horizontalHeader().sectionSize(ACTION_COLUMN) == natural


def test_the_least_width_shows_every_column(qtbot: QtBot) -> None:
    """At the least width `keep_columns_shown` gives, the fitter needs no horizontal scroll bar."""
    table = job_table(qtbot, windows_padding=True)
    keep_columns_shown(table)
    assert table.sizeHint().width() > table.minimumWidth()
    _resized(table, table.minimumWidth())
    assert table.horizontalScrollBar().maximum() == 0
    assert len(JOB_COLUMNS) == table.columnCount()
