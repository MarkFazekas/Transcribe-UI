"""The columns fit their table's width whatever the style's padding (`gui/column_fit.py`; pytest-qt, offscreen; M8.8).

Windows CI showed the job page's table with 1307 px of columns in a 984 px viewport: the
windows11 style pads every cell. `PaddedStyle` (Fusion on every platform, so sizes do not follow
the native style) pads as much here. The fitter narrows the widest columns first, never below
their floors, keeps widths the user dragged (also across refills), never narrows a column of
buttons, tick boxes or icons, does not nest, and the start dialog's least width is what it needs.
"""

from collections.abc import Callable

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QPushButton, QTableWidgetItem
from pytestqt.qtbot import QtBot

from support.tables import NO_PADDING, TABLE_HEIGHT, TABLE_WIDTH, WINDOWS_PADDING, job_rows, job_table, padded
from transcribe_ui.gui.column_fit import Column, ColumnFitter, RowView, fit_into, fitter_of, stretch_room
from transcribe_ui.gui.constants import FIT_PASSES, TABLE_MAX_ROWS
from transcribe_ui.gui.jobs.constants import FILE_COLUMN, PATH_COLUMN
from transcribe_ui.gui.tables import RowTable, fill_table, keep_columns_shown, row_table, set_up_columns, size_columns

# Room left beyond the natural widths when a table is widened to show them whole, in pixels.
SLACK = 40
# The fitter's pass over a view, as the tests replace it.
FIT_INTO = "transcribe_ui.gui.column_fit.fit_into"
# Passes of a fit whose own write resized the viewport: the first and the one it asked for.
NESTED_PASSES = 2
# Milliseconds the event loop runs for a fit scheduled later.
SETTLE_MS = 100
# Fits asked for from outside before the event loop runs.
EXTERNAL_FITS = 3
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


def _narrowed(table: RowTable) -> None:
    _resized(table, NARROW_WIDTH)


def _floor(table: RowTable, column: int) -> int:
    """Return the column's width in a narrow table (its floor), then give the table a normal width back."""
    _narrowed(table)
    narrowed = table.horizontalHeader().sectionSize(column)
    _resized(table, TABLE_WIDTH)
    return narrowed


def _widen(table: RowTable) -> None:
    """Widen the table until every column shows at its natural width (failing clearly if the platform clamps it)."""
    wide = _wide_enough(table)
    _resized(table, wide)
    assert table.width() == wide, f"the platform kept the window at {table.width()} px, not {wide} px"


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
    _widen(table)
    widened = _widths(table)
    assert (widened, widened == narrowed) == (_naturals(table), False)
    _narrowed(table)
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
    _widen(table)
    shown = table.horizontalHeader().sectionSize(DRAGGED_COLUMN)
    assert (shown, _natural(table, DRAGGED_COLUMN)) == (DRAGGED_WIDTH, DRAGGED_WIDTH)


def test_a_drag_below_the_floor_lowers_it(qtbot: QtBot) -> None:
    """A column dragged narrower than its floor (its title) keeps that width, even in a very narrow table."""
    table = job_table(qtbot, padding=NO_PADDING)
    header = table.horizontalHeader()
    tiny = header.minimumSectionSize()
    header.resizeSection(FILE_STATUS_COLUMN, tiny)
    _narrowed(table)
    assert header.sectionSize(FILE_STATUS_COLUMN) == tiny


def test_a_column_shown_again_forgets_its_drag(qtbot: QtBot) -> None:
    """Hidden at a fill (as a button column without buttons) and shown again, a column is measured afresh.

    Dragged below its floor first, it gets back both its measured width and its measured floor.
    """
    table = job_table(qtbot, padding=NO_PADDING)
    header = table.horizontalHeader()
    measured = _natural(table, FILE_STATUS_COLUMN)
    floor = _floor(table, FILE_STATUS_COLUMN)
    assert floor > header.minimumSectionSize()
    header.resizeSection(FILE_STATUS_COLUMN, header.minimumSectionSize())
    table.hideColumn(FILE_STATUS_COLUMN)
    _refilled(table)
    table.showColumn(FILE_STATUS_COLUMN)
    _refilled(table)
    assert (_natural(table, FILE_STATUS_COLUMN), _floor(table, FILE_STATUS_COLUMN)) == (measured, floor)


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


def _shown_special_table(qtbot: QtBot) -> RowTable:
    """Return a padded table with a button, a tick box and an icon column, shown but not sized yet."""
    table = row_table(list(SPECIAL_COLUMNS), None, stretch=NAME_COLUMN)
    padded(table)
    qtbot.addWidget(table)
    _special_row(table)
    table.resize(TABLE_WIDTH, TABLE_HEIGHT)
    table.show()
    qtbot.waitExposed(table)
    return table


def _sized(table: RowTable) -> RowTable:
    size_columns(table)
    QApplication.processEvents()
    return table


def _special_table(qtbot: QtBot) -> RowTable:
    """Return a padded table with a button, a tick box and an icon column, sized to its contents."""
    return _sized(_shown_special_table(qtbot))


def test_buttons_ticks_and_icons_are_never_narrowed(qtbot: QtBot) -> None:
    """Narrowed to its floors, the table keeps its button, tick box and icon columns whole."""
    table = _special_table(qtbot)
    whole = (ACTION_COLUMN, TICK_COLUMN, ICON_COLUMN)
    naturals = [_natural(table, column) for column in whole]
    _narrowed(table)
    assert [table.horizontalHeader().sectionSize(column) for column in whole] == naturals


def test_a_button_column_dragged_early_stays_whole(qtbot: QtBot) -> None:
    """Dragged before its first measure, a button column's floor is the dragged width, not its title's."""
    table = _shown_special_table(qtbot)
    table.horizontalHeader().resizeSection(ACTION_COLUMN, DRAGGED_WIDTH)
    _narrowed(_sized(table))
    assert table.horizontalHeader().sectionSize(ACTION_COLUMN) == DRAGGED_WIDTH


def test_set_up_again_keeps_one_fitter(qtbot: QtBot) -> None:
    """Set up twice, a table has one fitter, and it forgets the dragged widths."""
    table = job_table(qtbot, padding=NO_PADDING)
    measured = _natural(table, DRAGGED_COLUMN)
    table.horizontalHeader().resizeSection(DRAGGED_COLUMN, DRAGGED_WIDTH)
    set_up_columns(table, PATH_COLUMN)
    _refilled(table)
    assert (len(table.findChildren(ColumnFitter)), _natural(table, DRAGGED_COLUMN)) == (1, measured)


class CountedPasses:
    """Counts the fitter's passes over a view (`_fit_into`), passing each one on."""

    def __init__(self, passed: Callable[[RowView, list[Column]], None]) -> None:
        """Count the passes, then run them with `passed`."""
        self._passed = passed
        self.calls = 0

    def __call__(self, view: RowView, columns: list[Column]) -> None:
        """Count a pass and run it."""
        self.calls += 1
        self._passed(view, columns)


class Unsettled:
    """A pass that never settles: each one asks for another fit, as a scroll bar that keeps coming and going."""

    def __init__(self, table: RowTable) -> None:
        """Ask `table`'s fitter again at every pass."""
        self._table = table
        self.calls = 0

    def __call__(self, _view: RowView, _columns: list[Column]) -> None:
        """Count the pass and ask for another fit."""
        self.calls += 1
        _fitter(self._table).fit()


def test_an_unsettled_fit_stops(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    """A fit that never settles runs its passes, one more fit later, and no further: the event loop goes on."""
    table = job_table(qtbot)
    unsettled = Unsettled(table)
    monkeypatch.setattr(FIT_INTO, unsettled)
    _fitter(table).fit()
    qtbot.wait(SETTLE_MS)
    assert unsettled.calls == 2 * FIT_PASSES


def test_unsettled_fits_schedule_one_more_fit(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Several unsettled fits before the event loop runs schedule one later fit between them, not one each."""
    table = job_table(qtbot)
    unsettled = Unsettled(table)
    monkeypatch.setattr(FIT_INTO, unsettled)
    for _ in range(EXTERNAL_FITS):
        _fitter(table).fit()
    qtbot.wait(SETTLE_MS)
    assert unsettled.calls == (EXTERNAL_FITS + 1) * FIT_PASSES


def test_a_refill_keeps_the_measured_floor(qtbot: QtBot) -> None:
    """Dragged below its floor, filled again, then dragged wider: a narrow table keeps the column at its title."""
    table = job_table(qtbot)
    header = table.horizontalHeader()
    floor = _floor(table, FILE_STATUS_COLUMN)
    # Not vacuous: the drag below goes under the floor.
    assert floor > header.minimumSectionSize()
    header.resizeSection(FILE_STATUS_COLUMN, header.minimumSectionSize())
    _refilled(table)
    header.resizeSection(FILE_STATUS_COLUMN, DRAGGED_WIDTH)
    assert _floor(table, FILE_STATUS_COLUMN) == floor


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


def test_a_fit_caused_by_a_fit_does_not_nest(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    """A viewport resized while a fit writes (as a scroll bar appearing) refits; no write is taken for a drag."""
    table = job_table(qtbot, padding=WINDOWS_PADDING)
    naturals = _naturals(table)
    passes = CountedPasses(fit_into)
    monkeypatch.setattr(FIT_INTO, passes)
    nudge = Nudge(table)
    table.horizontalHeader().sectionResized.connect(nudge)
    _narrowed(table)
    table.horizontalHeader().sectionResized.disconnect(nudge)
    # The fit nudged by its own write ran a second pass instead of nesting.
    assert passes.calls >= NESTED_PASSES
    _widen(table)
    assert (nudge.done, _naturals(table), _widths(table)) == (True, naturals, naturals)


def _at_least_width(table: RowTable, rows: int) -> tuple[bool, bool, int]:
    """Return, for the table fitting `rows` rows at its least width: vertical bar, no horizontal bar, the width."""
    fill_table(table, job_rows()[:rows])
    size_columns(table)
    keep_columns_shown(table)
    assert table.sizeHint().width() > table.minimumWidth()
    _resized(table, table.minimumWidth())
    vertical = table.verticalScrollBar().maximum() > 0
    return vertical, table.horizontalScrollBar().maximum() == 0, table.minimumWidth()


def test_the_least_width_shows_every_column(qtbot: QtBot) -> None:
    """At its least width a table needs no sideways scrolling, also when its rows pass the cap and a vertical bar shows."""
    tables = [job_table(qtbot, padding=WINDOWS_PADDING, fit=True) for _rows in range(2)]
    few = _at_least_width(tables[0], TABLE_MAX_ROWS)
    many = _at_least_width(tables[1], TABLE_MAX_ROWS + 1)
    assert (few[:2], many[:2], many[2] > few[2]) == ((False, True), (True, True), True)


def test_a_drag_back_restores_the_floor(qtbot: QtBot) -> None:
    """Dragged below its floor and back, a column is again never narrowed below its title."""
    table = job_table(qtbot)
    header = table.horizontalHeader()
    floor = _floor(table, FILE_STATUS_COLUMN)
    header.resizeSection(FILE_STATUS_COLUMN, header.minimumSectionSize())
    header.resizeSection(FILE_STATUS_COLUMN, DRAGGED_WIDTH)
    assert _floor(table, FILE_STATUS_COLUMN) == floor
