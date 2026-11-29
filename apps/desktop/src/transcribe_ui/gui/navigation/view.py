"""The left navigation list: the pages, and below a page at most one indented entry of what it shows.

The Jobs page's entry gets the open job below it (`gui/navigation/job_entry.py`), so the job's
part of the navigation reads as a level of its own under Jobs. The indentation is the style's
tree indentation; the selected entry keeps the accent look of `NavigationDelegate` (its tint and
mark follow the indented entry). The list never scrolls sideways: an entry wider than the list
is elided in the middle (an entry below a page has its full text as tooltip).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import override

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QListView,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyleOptionViewItem,
    QWidget,
)

from transcribe_ui.gui.accent import ItemIndex, NavigationDelegate
from transcribe_ui.gui.navigation.constants import KEY_ROLE, LEVEL_ROLE, PAGE_LEVEL, SUB_LEVEL


@dataclass
class _Flag:
    """A flag raised for the duration of a block (`_raised`)."""

    up: bool = False


@contextmanager
def _raised(flag: _Flag) -> Iterator[None]:
    before = flag.up
    flag.up = True
    try:
        yield
    finally:
        flag.up = before


def _level(index: ItemIndex) -> int:
    level = index.data(LEVEL_ROLE)
    return level if isinstance(level, int) else PAGE_LEVEL


def _indentation(option: QStyleOptionViewItem, index: ItemIndex) -> int:
    """Return how far an entry is moved in: the style's tree indentation per level."""
    widget = option.widget
    if widget is None:
        return 0
    metric = QStyle.PixelMetric.PM_TreeViewIndentation
    return widget.style().pixelMetric(metric, None, widget) * _level(index)


class IndentedNavigationDelegate(NavigationDelegate):
    """Paints an entry below a page indented by the style's tree indentation per level."""

    @override
    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: ItemIndex) -> None:
        """Paint the entry in its rectangle moved in by its indentation (at the leading edge)."""
        indent = _indentation(option, index)
        if not indent:
            super().paint(painter, option, index)
            return
        moved = QStyleOptionViewItem(option)
        rect = option.rect
        if option.direction == Qt.LayoutDirection.RightToLeft:
            moved.rect = rect.adjusted(0, 0, -indent, 0)
        else:
            moved.rect = rect.adjusted(indent, 0, 0, 0)
        super().paint(painter, moved, index)

    @override
    def sizeHint(self, option: QStyleOptionViewItem, index: ItemIndex) -> QSize:
        """Return the entry's size with its indentation, never wider than the list (the rest is elided)."""
        size = super().sizeHint(option, index)
        width = size.width() + _indentation(option, index)
        view = option.widget
        if isinstance(view, QAbstractItemView):
            width = min(width, view.viewport().width())
        return QSize(width, size.height())


class NavigationList(QListWidget):
    """The pages' entries in order; below a page's entry, at most one indented entry (`show_sub_entry`).

    Choosing a page's own entry while an entry below it is shown emits `page_entry_chosen`; the
    list's own moves of the selection (`select_page`, `show_sub_entry`) emit nothing.
    """

    # The user chose the page's own entry (its key) while an entry below it is shown.
    page_entry_chosen = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        """Start without entries."""
        super().__init__(parent)
        # The selected entry in the accent colour (`gui/accent.py`), entries below a page indented.
        self.setItemDelegate(IndentedNavigationDelegate(self))
        # Entries as wide as the list, laid out again when it is resized; a longer text is elided.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        # Raised while the list moves the selection itself.
        self._moving = _Flag()
        self.currentRowChanged.connect(self._chosen)

    def add_page(self, key: str, title: str) -> None:
        """Add the entry of the page `key` at the end."""
        self.addItem(_entry(key, title, PAGE_LEVEL))

    def key_at(self, row: int) -> str:
        """Return the key of the page an entry belongs to (an entry below a page: that page)."""
        return str(self.item(row).data(KEY_ROLE))

    def is_sub_entry(self, row: int) -> bool:
        """Return whether the entry at `row` is one below a page."""
        return bool(self.item(row).data(LEVEL_ROLE) == SUB_LEVEL)

    def page_row(self, key: str) -> int:
        """Return the row of the page's own entry."""
        for row in range(self.count()):
            if self.key_at(row) == key and not self.is_sub_entry(row):
                return row
        message = f"No navigation entry for the page {key!r}."
        raise KeyError(message)

    def sub_row(self, key: str) -> int | None:
        """Return the row of the entry below the page `key`, or None without one."""
        row = self.page_row(key) + 1
        if row < self.count() and self.is_sub_entry(row):
            return row
        return None

    def select_page(self, key: str) -> None:
        """Select the page `key`: the entry below it while it has one."""
        row = self.sub_row(key)
        with _raised(self._moving):
            self.setCurrentRow(self.page_row(key) if row is None else row)

    def show_sub_entry(self, key: str, title: str | None) -> None:
        """Show `title` as the entry below the page `key` (None removes it); a selected page keeps its selection.

        While the page is selected, the entry is selected once it shows, and the page's own entry
        before the entry goes.
        """
        current = self.currentRow()
        selected = current >= 0 and self.key_at(current) == key
        with _raised(self._moving):
            if title is None and selected:
                self.setCurrentRow(self.page_row(key))
            self._put(key, title)
            row = self.sub_row(key)
            if row is not None and selected:
                self.setCurrentRow(row)

    def _put(self, key: str, title: str | None) -> None:
        row = self.sub_row(key)
        if title is None:
            if row is not None:
                self.takeItem(row)
        elif row is None:
            below = self.page_row(key) + 1
            self.insertItem(below, _entry(key, title, SUB_LEVEL))
        else:
            entry = self.item(row)
            entry.setText(title)
            entry.setToolTip(title)

    def _chosen(self, row: int) -> None:
        if row < 0 or self._moving.up or self.is_sub_entry(row):
            return
        key = self.key_at(row)
        if self.sub_row(key) is not None:
            self.page_entry_chosen.emit(key)


def _entry(key: str, title: str, level: int) -> QListWidgetItem:
    entry = QListWidgetItem(title)
    entry.setData(KEY_ROLE, key)
    entry.setData(LEVEL_ROLE, level)
    if level == SUB_LEVEL:
        entry.setToolTip(title)
    return entry
