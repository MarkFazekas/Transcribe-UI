"""The job page's table as the architect saw it, and a style that pads cells as the windows11 style does (M8.8)."""

from typing import override

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication, QProxyStyle, QStyle, QStyleFactory, QStyleOption, QWidget
from pytestqt.qtbot import QtBot

from transcribe_ui.gui.jobs.constants import FILE_COLUMN, PATH_COLUMN
from transcribe_ui.gui.tables import RowTable, fill_table, row_table, size_columns

# The job page's columns (`gui/jobs/view.py`).
JOB_COLUMNS = ("Retry", "File", "Language", "Kind", "Status", "Reason", "File status", "Problem", "Path")
# A long folder, as on the architect's batch page.
FOLDER = "C:/Users/Someone/Videos/Courses/2026/A very long course name with many words/Module 07 - Advanced topics"
# Rows of the architect's batch page.
JOB_ROWS = 32
# Size of a normal window's table, in pixels.
TABLE_WIDTH = 1000
TABLE_HEIGHT = 600
# Extra width per cell and header section that makes the job table as wide as on Windows CI
# (1307 px of columns in a 984 px viewport), in pixels.
WINDOWS_PADDING = 80
# No padding: plain Fusion.
NO_PADDING = 0
# What the padded style widens: cells and header sections.
PADDED_KINDS = frozenset((QStyle.ContentsType.CT_ItemViewItem, QStyle.ContentsType.CT_HeaderSection))


class PaddedStyle(QProxyStyle):
    """Fusion, with every cell and header section `padding` pixels wider (as the windows11 style pads them).

    Fusion on every platform, so the sizes a test expects do not follow the native style.
    """

    def __init__(self, padding: int) -> None:
        """Pad cells and header sections by `padding` pixels (0: plain Fusion)."""
        super().__init__(QStyleFactory.create("Fusion"))
        self._padding = padding

    @override
    def sizeFromContents(
        self,
        kind: QStyle.ContentsType,
        option: QStyleOption,
        size: QSize,
        widget: QWidget | None = None,
    ) -> QSize:
        """Return the base size, wider for a cell or a header section."""
        # Qt passes no widget at times; the stub of QProxyStyle (unlike QStyle's) does not say so.
        grown = super().sizeFromContents(kind, option, size, widget)  # type: ignore[arg-type]
        if kind in PADDED_KINDS:
            return QSize(grown.width() + self._padding, grown.height())
        return grown


def padded(widget: QWidget, padding: int = WINDOWS_PADDING) -> None:
    """Draw the widget and, for a table, its header with a `PaddedStyle` the widget owns (deleted with it)."""
    style = PaddedStyle(padding)
    style.setParent(widget)
    widget.setStyle(style)
    header = getattr(widget, "horizontalHeader", None)
    if header is not None:
        header().setStyle(style)


def name(index: int) -> str:
    """Return a file name of the batch page."""
    return f"Lecture {index:02d} - a fairly long title of the lecture.mp4"


def path(index: int) -> str:
    """Return a file's path on the batch page."""
    return f"{FOLDER}/{name(index)}"


def job_rows() -> list[list[str]]:
    """Return the batch page's rows: 32 files with long paths."""
    return [
        ["", name(index), "English", "Transcription", "Done", "", "Uploaded", "", path(index)]
        for index in range(JOB_ROWS)
    ]


def job_table(qtbot: QtBot, *, padding: int | None = NO_PADDING, fit: bool = False) -> RowTable:
    """Return the job page's table with 32 long paths, shown at a normal window's size.

    `padding`: drawn with a `PaddedStyle` of that padding (Fusion: the same sizes on every
    platform); None: the native style. `fit`: the table fits its rows (`fit_rows`).
    """
    middle = frozenset((FILE_COLUMN, PATH_COLUMN))
    table = row_table(list(JOB_COLUMNS), None, stretch=PATH_COLUMN, middle=middle, fit=fit)
    if padding is not None:
        padded(table, padding)
    qtbot.addWidget(table)
    fill_table(table, job_rows())
    table.resize(TABLE_WIDTH, TABLE_HEIGHT)
    table.show()
    qtbot.waitExposed(table)
    size_columns(table)
    QApplication.processEvents()
    return table
