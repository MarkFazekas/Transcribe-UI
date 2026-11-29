"""The tables' shared set-up and the progress bars that keep their space (pytest-qt, offscreen; plan m8 M8.8).

Regressions of the architect's first app-flow test on Windows: tables whose header ends before
the right edge or trails an empty section, huge empty tables, a horizontal scroll bar that
jumps a whole column per step on the job page (32 long paths), and an upload box whose texts
move as the bar of each file comes and goes.
"""

from typing import override

from PySide6.QtCore import QEvent, QPointF, QSize, Qt
from PySide6.QtGui import QHelpEvent, QMouseEvent
from PySide6.QtGui import Qt as GuiQt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHeaderView,
    QProxyStyle,
    QPushButton,
    QStyle,
    QStyleOption,
    QStyleOptionViewItem,
    QToolTip,
    QVBoxLayout,
    QWidget,
)
from pytestqt.qtbot import QtBot

from transcribe_ui.gui.constants import STRETCH_MIN_CHARS, TABLE_MAX_ROWS
from transcribe_ui.gui.jobs.constants import FILE_COLUMN, PATH_COLUMN
from transcribe_ui.gui.review.status import UploadView
from transcribe_ui.gui.review.widgets import UploadBox
from transcribe_ui.gui.tables import (
    NO_WRAP,
    ElidingDelegate,
    RowTable,
    fill_table,
    fitted_height,
    row_table,
    size_columns,
)

# The job page's columns (`gui/jobs/view.py`).
JOB_COLUMNS = ("Retry", "File", "Language", "Kind", "Status", "Reason", "File status", "Problem", "Path")
# A column of the job page that is not elided in the middle (the language).
LANGUAGE_COLUMN = 2
# A long folder, as on the architect's batch page.
FOLDER = "C:/Users/Someone/Videos/Courses/2026/A very long course name with many words/Module 07 - Advanced topics"
# Rows of the architect's batch page.
JOB_ROWS = 32
# Size of a normal window's table, in pixels.
TABLE_WIDTH = 1000
TABLE_HEIGHT = 600
# A narrower table's width, in pixels.
SHORT_WIDTH = 700
# A file name too long for its column.
LONG_NAME = "a very long name of a lecture recorded in the spring term" * 4
# A mouse move with no button or modifier held.
NO_BUTTONS = (Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
# Extra width per cell and header section that makes the job table as wide as on Windows CI
# (1307 px of columns in a 984 px viewport), in pixels.
WINDOWS_PADDING = 80
# What the padded style widens: cells and header sections.
PADDED_KINDS = frozenset((QStyle.ContentsType.CT_ItemViewItem, QStyle.ContentsType.CT_HeaderSection))
# The current file's line of an upload, and its share sent.
PART = "Current file: 5.2 MB of 10.5 MB sent"
HALF = 50


def _name(index: int) -> str:
    return f"Lecture {index:02d} - a fairly long title of the lecture.mp4"


def _path(index: int) -> str:
    return f"{FOLDER}/{_name(index)}"


def _job_rows() -> list[list[str]]:
    return [
        ["", _name(index), "English", "Transcription", "Done", "", "Uploaded", "", _path(index)]
        for index in range(JOB_ROWS)
    ]


def _job_table(qtbot: QtBot) -> RowTable:
    """Return the job page's table with 32 long paths, shown at a normal window's size."""
    table = row_table(list(JOB_COLUMNS), None, stretch=PATH_COLUMN, middle=frozenset((FILE_COLUMN, PATH_COLUMN)))
    qtbot.addWidget(table)
    fill_table(table, _job_rows())
    table.resize(TABLE_WIDTH, TABLE_HEIGHT)
    table.show()
    qtbot.waitExposed(table)
    size_columns(table)
    QApplication.processEvents()
    return table


class PaddedStyle(QProxyStyle):
    """Pads every cell and header section as the windows11 style does (wider than Qt's own styles)."""

    @override
    def sizeFromContents(  # type: ignore[override]  # the stubs of QStyle and QProxyStyle disagree on the widget
        self,
        kind: QStyle.ContentsType,
        option: QStyleOption,
        size: QSize,
        widget: QWidget,
    ) -> QSize:
        """Return the base size, wider for a cell or a header section."""
        grown = super().sizeFromContents(kind, option, size, widget)
        if kind in PADDED_KINDS:
            return QSize(grown.width() + WINDOWS_PADDING, grown.height())
        return grown


def _padded_job_table(qtbot: QtBot, style: QStyle) -> RowTable:
    """Return the job page's table (32 long paths) drawn with `style`, shown at a normal window's size."""
    table = row_table(list(JOB_COLUMNS), None, stretch=PATH_COLUMN, middle=frozenset((FILE_COLUMN, PATH_COLUMN)))
    for widget in (table, table.horizontalHeader()):
        widget.setStyle(style)
    qtbot.addWidget(table)
    fill_table(table, _job_rows())
    table.resize(TABLE_WIDTH, TABLE_HEIGHT)
    table.show()
    qtbot.waitExposed(table)
    size_columns(table)
    QApplication.processEvents()
    return table


def test_windows_padding_still_fits(qtbot: QtBot) -> None:
    """With Windows' wider cells the other columns are narrowed (widest first) so the path keeps its room."""
    style = PaddedStyle()
    table = _padded_job_table(qtbot, style)
    header = table.horizontalHeader()
    room = table.fontMetrics().averageCharWidth() * STRETCH_MIN_CHARS
    assert (table.horizontalScrollBar().maximum(), header.length()) == (0, table.viewport().width())
    assert header.sectionSize(PATH_COLUMN) >= room
    narrowed = header.sectionSize(FILE_COLUMN)
    table.resize(2 * TABLE_WIDTH, TABLE_HEIGHT)
    QApplication.processEvents()
    assert header.sectionSize(FILE_COLUMN) > narrowed


def _fitted(qtbot: QtBot, columns: list[str]) -> RowTable:
    table = row_table(columns, None, stretch=len(columns) - 1, fit=True)
    qtbot.addWidget(table)
    table.resize(SHORT_WIDTH, table.height())
    table.show()
    qtbot.waitExposed(table)
    return table


def _ask_tooltip(table: RowTable, column: int) -> None:
    cell = table.visualRect(table.model().index(0, column)).center()
    viewport = table.viewport()
    QApplication.sendEvent(viewport, QHelpEvent(QHelpEvent.Type.ToolTip, cell, viewport.mapToGlobal(cell)))


def test_the_job_page_needs_no_horizontal_bar(qtbot: QtBot) -> None:
    """32 long paths fit a normal window: the path column takes the width left; scrolling is per pixel."""
    table = _job_table(qtbot)
    header = table.horizontalHeader()
    per_pixel = QAbstractItemView.ScrollMode.ScrollPerPixel
    assert (table.horizontalScrollMode(), table.verticalScrollMode()) == (per_pixel, per_pixel)
    assert (table.horizontalScrollBar().maximum(), header.length()) == (0, table.viewport().width())
    shown = (header.sectionResizeMode(PATH_COLUMN), header.stretchLastSection(), header.highlightSections())
    # No bold header after a click on a row (the architect took it for a fault).
    assert shown == (QHeaderView.ResizeMode.Stretch, False, False)


def test_a_narrow_table_scrolls_by_pixels(qtbot: QtBot) -> None:
    """Narrower than its columns, the table scrolls sideways in steps of pixels, never a whole column."""
    table = _job_table(qtbot)
    table.resize(SHORT_WIDTH // 2, TABLE_HEIGHT)
    QApplication.processEvents()
    scroll = table.horizontalScrollBar()
    widest_column = max(table.columnWidth(column) for column in range(table.columnCount()))
    assert scroll.singleStep() < widest_column < scroll.maximum()


def test_paths_are_elided_in_the_middle(qtbot: QtBot) -> None:
    """The path and the file name are elided in the middle; an elided cell shows its whole text as its tooltip."""
    table = _job_table(qtbot)
    delegate = table.itemDelegate()
    assert isinstance(delegate, ElidingDelegate)
    modes = []
    for column in (FILE_COLUMN, PATH_COLUMN, LANGUAGE_COLUMN):
        option = QStyleOptionViewItem()
        # As the view prepares it (`QStyleOptionViewItem` itself starts at ElideMiddle).
        option.textElideMode = table.textElideMode()
        delegate.initStyleOption(option, table.model().index(0, column))
        modes.append(option.textElideMode)
    assert modes == [Qt.TextElideMode.ElideMiddle, Qt.TextElideMode.ElideMiddle, Qt.TextElideMode.ElideRight]
    table.resize(SHORT_WIDTH, TABLE_HEIGHT)
    QApplication.processEvents()
    _ask_tooltip(table, PATH_COLUMN)
    assert QToolTip.text() == GuiQt.convertFromPlainText(_path(0), NO_WRAP)
    QToolTip.hideText()


def test_a_tooltip_shows_markup_literally(qtbot: QtBot) -> None:
    """A file named like rich text shows its name in the tooltip, not formatted text."""
    table = _job_table(qtbot)
    name = f"<b>{LONG_NAME}</b>.mp4"
    fill_table(table, [["", name, "English", "", "", "", "", "", name]])
    QApplication.processEvents()
    _ask_tooltip(table, PATH_COLUMN)
    assert "&lt;b&gt;" in QToolTip.text()
    QToolTip.hideText()


def test_the_tooltip_leaves_with_the_cell(qtbot: QtBot) -> None:
    """The tooltip belongs to its cell: moved off the cell, it hides."""
    table = _job_table(qtbot)
    table.resize(SHORT_WIDTH, TABLE_HEIGHT)
    QApplication.processEvents()
    _ask_tooltip(table, PATH_COLUMN)
    assert QToolTip.isVisible()
    away = QPointF(1, 1)
    QApplication.sendEvent(table, QMouseEvent(QEvent.Type.MouseMove, away, table.mapToGlobal(away), *NO_BUTTONS))
    qtbot.waitUntil(lambda: not QToolTip.isVisible())


def test_a_refill_drops_the_old_rows_buttons(qtbot: QtBot) -> None:
    """A button set in a row does not survive a refill with as many rows (it would act on the old row)."""
    table = _fitted(qtbot, ["Kind", "Name", "Action"])
    fill_table(table, [["Pod", "first", ""]])
    table.setCellWidget(0, 2, QPushButton("Terminate", table))
    fill_table(table, [["Pod", "second", ""]])
    assert table.cellWidget(0, 2) is None


def test_a_short_text_shows_no_tooltip(qtbot: QtBot) -> None:
    """A cell whose text fits shows no tooltip."""
    table = _job_table(qtbot)
    QToolTip.hideText()
    _ask_tooltip(table, LANGUAGE_COLUMN)
    assert not QToolTip.isVisible()


def test_the_main_column_fills_the_width(qtbot: QtBot) -> None:
    """Short contents in a wide table: the main column takes the rest, the header ends at the right edge."""
    table = _fitted(qtbot, ["Kind", "Name", "Status"])
    fill_table(table, [["Pod", "transcribe-ui-1", "RUNNING"]])
    size_columns(table)
    QApplication.processEvents()
    header = table.horizontalHeader()
    assert header.length() == table.viewport().width()
    assert header.sectionSizeHint(2) < header.sectionSize(2)
    assert header.sectionSize(0) < header.sectionSize(2)


def _heights(table: RowTable, counts: tuple[int, ...]) -> list[int]:
    heights = []
    for rows in counts:
        fill_table(table, [["today", f"run {index}", "finished"] for index in range(rows)])
        QApplication.processEvents()
        heights.append(table.height())
    return heights


def test_an_empty_table_is_one_line_high(qtbot: QtBot) -> None:
    """Empty: the header and one line with the empty text; then one line per row, up to the cap."""
    table = _fitted(qtbot, ["Started", "Run", "Outcome"])
    table.show_empty_text("No run yet.")
    line = table.verticalHeader().defaultSectionSize()
    empty = table.height()
    assert empty == fitted_height(table)
    assert empty < 3 * line + table.horizontalHeader().height()
    assert not table.grab().isNull()
    capped = empty + (TABLE_MAX_ROWS - 1) * line
    assert _heights(table, (1, 3, TABLE_MAX_ROWS, TABLE_MAX_ROWS + 5)) == [empty, empty + 2 * line, capped, capped]
    assert table.verticalScrollBar().maximum() > 0


def _upload(*, running: bool, sending: bool) -> UploadView:
    return UploadView(
        state="Running",
        running=running,
        files="Files uploaded: 1 of 3",
        part=PART if sending else "",
        percent=HALF if sending else None,
        can_cancel=running,
        can_resume=not running,
        resume_enabled=True,
        blocked="",
        error=None,
    )


def _upload_box(qtbot: QtBot) -> tuple[QWidget, UploadBox]:
    """Return a shown window holding an upload box (both, so the window lives as long as the test)."""
    holder = QWidget()
    qtbot.addWidget(holder)
    box = UploadBox((lambda: None, lambda: None, lambda: None), holder)
    QVBoxLayout(holder).addWidget(box)
    holder.show()
    qtbot.waitExposed(holder)
    return holder, box


def test_the_upload_box_keeps_its_height(qtbot: QtBot) -> None:
    """While the upload runs, the current file's line and bar keep their space between two files."""
    holder, box = _upload_box(qtbot)
    box.show_upload(_upload(running=True, sending=True))
    QApplication.processEvents()
    sending = box.sizeHint().height()
    box.show_upload(_upload(running=True, sending=False))
    QApplication.processEvents()
    assert (box.current.isHidden(), box.sizeHint().height(), holder.isVisible()) == (True, sending, True)
    box.show_upload(_upload(running=False, sending=False))
    QApplication.processEvents()
    assert box.sizeHint().height() < sending
