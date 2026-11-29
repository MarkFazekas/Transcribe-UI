"""The columns fit their table's width whatever the style's padding (`gui/column_fit.py`; pytest-qt, offscreen; M8.8).

Windows CI showed the job page's table with 1307 px of columns in a 984 px viewport: the
windows11 style pads every cell. `PaddedStyle` (Fusion on every platform, so sizes do not follow
the native style) pads as much here. The fitter narrows the widest columns first, never below
their floors, keeps widths the user dragged (also across refills), never narrows a column of
buttons, tick boxes or icons, does not nest, and the start dialog's least width is what it needs.
"""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QPushButton, QTableWidgetItem
from pytestqt.qtbot import QtBot

from support.tables import NO_PADDING, TABLE_HEIGHT, TABLE_WIDTH, WINDOWS_PADDING, job_rows, job_table, padded
from transcribe_ui.gui.column_fit import ColumnFitter, fitter_of, stretch_room
from transcribe_ui.gui.constants import TABLE_MAX_ROWS
from transcribe_ui.gui.jobs.constants import FILE_COLUMN, PATH_COLUMN
from transcribe_ui.gui.tables import RowTable, fill_table, keep_columns_shown, row_table, set_up_columns, size_columns

# Room left beyond the natural widths when a table is widened to show them whole, in pixels.
SLACK = 40
# Width of a table too narrow for anything but the columns' floors, in pixels.
NARROW_WIDTH = 300
# A column dragged by the user, and the width it is dragged to (it fits a normal window).
DRAGGED_COLUMN = 3
DRAGGED_WIDTH = 150
# A column whose title ("File status") is wider than the narrowest section.
FILE_STATUS_COLUMN = 6
# Columns of a table with a button, a tick box and an icon column (as the Cloud page's machines).
SPECIAL_COLUMNS = ("Kind", "Name", "Status (Runpod)", "Action", "Keep", "Icon")
# The stretched column, and the button, tick box and icon columns.
NAME_COLUMN = 1
ACTION_COLUMN = 3
TICK_COLUMN = 4
ICON_COLUMN = 5
# Side of the icon, in pixels.
ICON_SIDE = 16


def _fitter(table: RowTable) -> ColumnFitter:
    fitter = fitter_of(table)
    assert fitter is not None
    return fitter


def _naturals(table: RowTable) -> dict[int, int]:
    found = {column: _fitter(table).natural_width(column) for column in range(table.columnCount())}
    return {column: width for column, width in found.items() if width is not None}


def _natural(table: RowTable, column: int) -> int:
    natural = _fitter(table).natural_width(column)
    assert natural is not None
    return natural


def _widths(table: RowTable) -> dict[int, int]:
    header = table.horizontalHeader()
    return {column: header.sectionSize(column) for column in _naturals(table)}


def _resized(table: RowTable, width: int) -> None:
    table.resize(width, TABLE_HEIGHT)
    QApplication.processEvents()


def _wide_enough(table: RowTable) -> int:
    """Return a table width that shows every column at its natural width (derived from the table, not the screen)."""
    outside = table.width() - table.viewport().width()
    return outside + sum(_naturals(table).values()) + stretch_room(table) + SLACK


def _refilled(table: RowTable) -> None:
    fill_table(table, job_rows())
    size_columns(table)
    QApplication.processEvents()


def test_windows_padding_still_fits(qtbot: QtBot) -> None:
    """The padded columns overflow at their natural widths; narrowed, the path keeps its room and no bar shows."""
    table = job_table(qtbot, padding=WINDOWS_PADDING)
    header = table.horizontalHeader()
    viewport = table.viewport().width()
    assert sum(_naturals(table).values()) + stretch_room(table) > viewport
    assert (table.horizontalScrollBar().maximum(), header.length()) == (0, viewport)
    assert header.sectionSize(PATH_COLUMN) >= stretch_room(table)


def test_a_wider_table_gives_the_widths_back(qtbot: QtBot) -> None:
    """Widened, every narrowed column has its natural width again; very narrow, they stop at their floors."""
    table = job_table(qtbot, padding=WINDOWS_PADDING)
    narrowed = _widths(table)
    _resized(table, _wide_enough(table))
    widened = _widths(table)
    assert (widened, widened == narrowed) == (_naturals(table), False)
    _resized(table, NARROW_WIDTH)
    floors = _widths(table)
    _resized(table, NARROW_WIDTH // 2)
    assert floors == _widths(table)
    assert table.horizontalScrollBar().maximum() > 0


@pytest.mark.parametrize("padding", [NO_PADDING, WINDOWS_PADDING], ids=["fusion", "windows-padding"])
def test_a_dragged_width_is_kept(qtbot: QtBot, padding: int) -> None:
    """A width the user drags stays its natural width across resizes and refills, shown whole where it fits.

    With Windows' padding the columns do not fit at 1000 px, so the dragged one may be narrowed
    there like the others; in a table wide enough it shows at the dragged width again.
    """
    table = job_table(qtbot, padding=padding)
    table.horizontalHeader().resizeSection(DRAGGED_COLUMN, DRAGGED_WIDTH)
    _resized(table, TABLE_WIDTH + 1)
    _resized(table, TABLE_WIDTH)
    _refilled(table)
    _resized(table, _wide_enough(table))
    shown = table.horizontalHeader().sectionSize(DRAGGED_COLUMN)
    assert (shown, _natural(table, DRAGGED_COLUMN)) == (DRAGGED_WIDTH, DRAGGED_WIDTH)


def test_a_drag_below_the_floor_lowers_it(qtbot: QtBot) -> None:
    """A column dragged narrower than its floor (its title) keeps that width, even in a very narrow table."""
    table = job_table(qtbot, padding=NO_PADDING)
    header = table.horizontalHeader()
    tiny = header.minimumSectionSize()
    header.resizeSection(FILE_STATUS_COLUMN, tiny)
    _resized(table, NARROW_WIDTH)
    assert header.sectionSize(FILE_STATUS_COLUMN) == tiny


def test_a_column_shown_again_forgets_its_drag(qtbot: QtBot) -> None:
    """Hidden at a fill (as a button column without buttons) and shown again, a dragged column is measured afresh."""
    table = job_table(qtbot, padding=NO_PADDING)
    measured = _natural(table, DRAGGED_COLUMN)
    table.horizontalHeader().resizeSection(DRAGGED_COLUMN, DRAGGED_WIDTH)
    table.hideColumn(DRAGGED_COLUMN)
    _refilled(table)
    table.showColumn(DRAGGED_COLUMN)
    _refilled(table)
    assert _natural(table, DRAGGED_COLUMN) == measured


def test_hidden_columns_are_left_alone(qtbot: QtBot) -> None:
    """A hidden column is neither fitted nor shown again."""
    table = job_table(qtbot, padding=WINDOWS_PADDING)
    table.hideColumn(FILE_COLUMN)
    size_columns(table)
    _resized(table, TABLE_WIDTH)
    assert (FILE_COLUMN in _naturals(table), table.isColumnHidden(FILE_COLUMN)) == (False, True)
    assert table.horizontalScrollBar().maximum() == 0


def _special_row(table: RowTable) -> None:
    """Fill one row with a button, a tick box and an icon."""
    fill_table(table, [["Pod", "transcribe-ui-run", "RUNNING", "", "", ""]])
    table.setCellWidget(0, ACTION_COLUMN, QPushButton("Terminate", table))
    tick = QTableWidgetItem()
    tick.setCheckState(Qt.CheckState.Checked)
    table.setItem(0, TICK_COLUMN, tick)
    table.setItem(0, ICON_COLUMN, QTableWidgetItem(QIcon(QPixmap(ICON_SIDE, ICON_SIDE)), ""))


def _special_table(qtbot: QtBot) -> RowTable:
    """Return a padded table with a button, a tick box and an icon column."""
    table = row_table(list(SPECIAL_COLUMNS), None, stretch=NAME_COLUMN)
    padded(table)
    qtbot.addWidget(table)
    _special_row(table)
    table.resize(TABLE_WIDTH, TABLE_HEIGHT)
    table.show()
    qtbot.waitExposed(table)
    size_columns(table)
    QApplication.processEvents()
    return table


def test_buttons_ticks_and_icons_are_never_narrowed(qtbot: QtBot) -> None:
    """Narrowed to its floors, the table keeps its button, tick box and icon columns whole."""
    table = _special_table(qtbot)
    whole = (ACTION_COLUMN, TICK_COLUMN, ICON_COLUMN)
    naturals = [_natural(table, column) for column in whole]
    _resized(table, NARROW_WIDTH)
    assert [table.horizontalHeader().sectionSize(column) for column in whole] == naturals


def test_set_up_again_keeps_one_fitter(qtbot: QtBot) -> None:
    """Set up twice, a table has one fitter, and it forgets the dragged widths."""
    table = job_table(qtbot, padding=NO_PADDING)
    measured = _natural(table, DRAGGED_COLUMN)
    table.horizontalHeader().resizeSection(DRAGGED_COLUMN, DRAGGED_WIDTH)
    set_up_columns(table, PATH_COLUMN)
    _refilled(table)
    assert (len(table.findChildren(ColumnFitter)), _natural(table, DRAGGED_COLUMN)) == (1, measured)


class Nudge:
    """At the first section resize, narrows the table by a pixel: its viewport resizes inside a fit."""

    def __init__(self, table: RowTable) -> None:
        """Nudge `table` once."""
        self._table = table
        self.done = False

    def __call__(self, *_qt_arguments: object) -> None:
        """Narrow the table, the first time only."""
        if not self.done:
            self.done = True
            _resized(self._table, self._table.width() - 1)


def test_a_fit_caused_by_a_fit_does_not_nest(qtbot: QtBot) -> None:
    """A viewport resized while a fit writes (as a scroll bar appearing) refits; no write is taken for a drag."""
    table = job_table(qtbot, padding=WINDOWS_PADDING)
    naturals = _naturals(table)
    nudge = Nudge(table)
    table.horizontalHeader().sectionResized.connect(nudge)
    _resized(table, NARROW_WIDTH)
    table.horizontalHeader().sectionResized.disconnect(nudge)
    _resized(table, _wide_enough(table))
    assert (nudge.done, _naturals(table), _widths(table)) == (True, naturals, naturals)


def _at_least_width(qtbot: QtBot, rows: int) -> tuple[bool, bool, int]:
    """Return, for a padded table fitting `rows` rows at its least width: vertical bar, no horizontal bar, the width."""
    table = job_table(qtbot, padding=WINDOWS_PADDING, fit=True)
    fill_table(table, job_rows()[:rows])
    size_columns(table)
    keep_columns_shown(table)
    assert table.sizeHint().width() > table.minimumWidth()
    _resized(table, table.minimumWidth())
    vertical = table.verticalScrollBar().maximum() > 0
    return vertical, table.horizontalScrollBar().maximum() == 0, table.minimumWidth()


def test_the_least_width_shows_every_column(qtbot: QtBot) -> None:
    """At its least width a table needs no sideways scrolling, also when its rows pass the cap and a vertical bar shows."""
    few = _at_least_width(qtbot, TABLE_MAX_ROWS)
    many = _at_least_width(qtbot, TABLE_MAX_ROWS + 1)
    assert (few[:2], many[:2], many[2] > few[2]) == ((False, True), (True, True), True)


def test_a_drag_back_restores_the_floor(qtbot: QtBot) -> None:
    """Dragged below its floor and back, a column is again never narrowed below its title."""
    table = job_table(qtbot)
    header = table.horizontalHeader()
    _resized(table, NARROW_WIDTH)
    floor = header.sectionSize(FILE_STATUS_COLUMN)
    _resized(table, TABLE_WIDTH)
    header.resizeSection(FILE_STATUS_COLUMN, header.minimumSectionSize())
    header.resizeSection(FILE_STATUS_COLUMN, DRAGGED_WIDTH)
    _resized(table, NARROW_WIDTH)
    assert header.sectionSize(FILE_STATUS_COLUMN) == floor
