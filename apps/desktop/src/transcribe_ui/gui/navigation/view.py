"""The left navigation list: the pages, and below a page indented entries of what it shows.

The Jobs page's entry gets the unfinished jobs below it, and the open job's steps below that job
(`gui/navigation/job_steps.py`), so the jobs read as a level of their own under Jobs; the Cloud
page's entry gets its sections below it (`gui/navigation/cloud_entries.py`). The indentation is the style's
tree indentation; the selected entry keeps the accent look of `NavigationDelegate` (its tint and
mark follow the indented entry). The list never scrolls sideways: an entry wider than the list
is elided in the middle (an entry below a page has a tooltip with its full text and an accessible
name of its own).
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import override

from PySide6.QtCore import QEvent, QModelIndex, QPersistentModelIndex, QSize, Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent, QPainter
from PySide6.QtGui import Qt as GuiQt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QListView,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyleOptionViewItem,
    QWidget,
)

from transcribe_ui.gui.accent import ItemIndex, NavigationDelegate
from transcribe_ui.gui.navigation.constants import (
    CHOOSING_KEYS,
    KEY_ROLE,
    LEVEL_ROLE,
    MS_PER_S,
    PAGE_LEVEL,
    SUB_LEVEL,
    TARGET_ROLE,
)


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


# Where an entry below a page leads, as its page reads it: below Jobs a job's id and one of its steps
# ("": the job at its current step); below Cloud the page's key and a section.
type Target = tuple[str, str]


@dataclass(frozen=True)
class SubEntry:
    """An entry below a page: where it leads, its text, what screen readers say for it, its tooltip (plain text).

    `level` indents it (`SUB_LEVEL`, `STEP_LEVEL`); a disabled entry cannot be chosen (its tooltip says why).
    """

    target: Target
    title: str
    accessible_name: str
    tooltip: str
    level: int = SUB_LEVEL
    enabled: bool = True


# The entries below a page, in order.
type SubEntries = tuple[SubEntry, ...]
# Seconds of a monotonic clock (`time.monotonic`; tests pass their own).
type Clock = Callable[[], float]


class NavigationList(QListWidget):  # noqa: WPS214 -- the entries' lookups, the choices and Qt's event handlers of one list
    """The pages' entries in order; below a page's entry, indented entries of what it shows (`show_sub_entries`).

    Choosing a page's own entry (a click, or Enter, the platform's activation, or Space) while
    entries below it are shown emits `page_entry_chosen`. Choosing an entry below a page (a click,
    Enter or Space) emits `sub_entry_chosen` with its page's key and its target, once per click
    (also where the style activates on a single click, and on a double click); the arrow keys only
    move the highlight (and show the page it belongs to). A Space typed within the platform's
    keyboard input interval after a character is part of a type-ahead search ("New j"), not a
    choice; a held Space chooses once. A screen reader's action on an entry (Qt's "Toggle" of a
    list item) only selects it, as in any Qt list: screen readers follow the focus, and Enter or
    Space chooses. A highlight the user moved and did not choose stays while the entries are
    shown again (a refresh), until the user chooses or the list loses focus to another widget;
    then it goes back to the selected entry. The list's own changes (`select_page`,
    `show_sub_entries`) emit nothing.
    """

    # The user chose the page's own entry (its key) while entries below it are shown.
    page_entry_chosen = Signal(str)
    # The user chose an entry below a page (the page's key, the entry's `Target`).
    sub_entry_chosen = Signal(str, object)
    # The user moved the current entry (a click or the keyboard; not the list's own changes).
    moved_by_user = Signal()

    def __init__(self, parent: QWidget | None = None, clock: Clock = time.monotonic) -> None:
        """Start without entries; `clock` times the type-ahead search."""
        super().__init__(parent)
        self._clock = clock
        # When the user last typed a character of a type-ahead search (`clock` seconds; None: never).
        self._typed_at: float | None = None
        # The selected entry in the accent colour (`gui/accent.py`), entries below a page indented.
        self.setItemDelegate(IndentedNavigationDelegate(self))
        # Entries as wide as the list, laid out again when it is resized; a longer text is elided.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        # The entries below each page, and the one selected while the page is (None: the page's own).
        self._sub_entries: dict[str, SubEntries] = {}
        self._selected: dict[str, Target | None] = {}
        # Set while the list changes its own current entry: nothing is chosen then.
        self._quiet = False
        # The user moved the highlight and has not chosen since: a refresh leaves it where it is.
        self._pending = False
        # Set while a mouse release or double click is handled: its `clicked` chooses, not `activated`.
        self._in_mouse = False
        self.clicked.connect(self._chosen)
        self.activated.connect(self._activated)
        self.currentRowChanged.connect(self._moved)

    def add_page(self, key: str, title: str) -> None:
        """Add the entry of the page `key` at the end; the first page's entry is selected (no user move)."""
        self.addItem(_entry(key, title, PAGE_LEVEL))
        if self.currentRow() < 0:
            self.select_page(key)

    def key_at(self, row: int) -> str:
        """Return the key of the page an entry belongs to (an entry below a page: that page)."""
        return str(self.item(row).data(KEY_ROLE))

    def target_at(self, row: int) -> Target | None:
        """Return where the entry at `row` leads (None: a page's own entry)."""
        target = self.item(row).data(TARGET_ROLE)
        return target if isinstance(target, tuple) else None

    def page_row(self, key: str) -> int:
        """Return the row of the page's own entry."""
        for row in range(self.count()):
            own = _level_of(self.item(row)) == PAGE_LEVEL
            if own and self.key_at(row) == key:
                return row
        message = f"No navigation entry for the page {key!r}."
        raise KeyError(message)

    def sub_row(self, key: str, target: Target | None = None) -> int | None:
        """Return the row of the entry below the page `key` leading to `target` (None: the first one), or None."""
        first = self.page_row(key) + 1
        count = len(self._sub_entries.get(key, ()))
        for row in range(first, first + count):
            if target is None or self.target_at(row) == target:
                return row
        return None

    def select_page(self, key: str) -> None:
        """Select the page `key`: the entry below it chosen for it (`show_sub_entries`), else its own entry."""
        self._pending = False
        target = self._selected.get(key)
        row = None if target is None else self.sub_row(key, target)
        self._quiet = True
        self.setCurrentRow(self.page_row(key) if row is None else row)
        self._quiet = False

    def show_sub_entries(self, key: str, entries: SubEntries, selected: Target | None) -> None:
        """Show `entries` below the page `key`; `selected` is the one selected while the page is (None: its own).

        The rows are rebuilt only when the entries changed. While the page is selected, the
        selection moves to `selected` (or to the page's own entry), unless the user moved the
        highlight within the page's entries and has not chosen yet: it stays on that entry while
        the entry is still shown and can be chosen.
        """
        current = self.currentRow()
        page_selected = current >= 0 and self.key_at(current) == key
        highlighted = self.target_at(current) if page_selected else None
        self._selected[key] = selected
        if entries != self._sub_entries.get(key, ()):
            self._quiet = True
            if page_selected:
                self.setCurrentRow(self.page_row(key))
            old_count = len(self._sub_entries.get(key, ()))
            _put(self, key, (old_count, entries))
            self._sub_entries[key] = entries
            self._quiet = False
        if not page_selected:
            return
        held = _row_of(self, key, highlighted) if self._pending else None
        if held is not None and not _enabled(self.item(held)):
            # The entry can no longer be chosen (a step that cannot be opened now): as if it were gone.
            held = None
        if held is None:
            self.select_page(key)
            return
        self._quiet = True
        self.setCurrentRow(held)
        self._quiet = False

    @override
    def viewportEvent(self, event: QEvent) -> bool:
        """Handle the viewport's event; a click's `clicked` chooses, its `activated` does not choose again.

        A release emits `clicked` (and `activated` too where the style activates on a single click);
        a double click emits `activated` after its first click chose already. The release that ends
        a double click emits no `clicked` on any platform (Qt's item view marks it as the double
        click's release), so a double click chooses once.
        """
        mouse = event.type() in {QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick}
        # An event sent while the click is handled (the viewport resized as entries are rebuilt) keeps it.
        outer = self._in_mouse
        self._in_mouse = outer or mouse
        try:
            return super().viewportEvent(event)
        finally:
            self._in_mouse = outer

    @override
    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Choose the current entry on Space (or Select), as Enter does; Qt's list would only select it.

        A Space while the user types a type-ahead search goes on with the search; a held one
        chooses once.
        """
        now = self._clock()
        plain = event.modifiers() == Qt.KeyboardModifier.NoModifier
        if event.key() in CHOOSING_KEYS and plain and not self._typing(now):
            event.accept()
            current = self.currentIndex()
            if current.isValid() and not event.isAutoRepeat():
                self._chosen(current)
            return
        if _types(event):
            self._typed_at = now
        super().keyPressEvent(event)

    @override
    def focusOutEvent(self, event: QFocusEvent) -> None:
        """Put a highlight the user moved and did not choose back on the selected entry (focus went elsewhere).

        The window losing its activation or a popup opening keeps the highlight: the user comes back to it.
        """
        super().focusOutEvent(event)
        kept = {Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason}
        row = self.currentRow()
        if self._pending and event.reason() not in kept and row >= 0:
            self.select_page(self.key_at(row))

    def _typing(self, now: float) -> bool:
        """Return whether a character was typed within the keyboard input interval (a type-ahead search runs)."""
        typed_at = self._typed_at
        interval_s = QApplication.keyboardInputInterval() / MS_PER_S
        return typed_at is not None and now - typed_at < interval_s

    def _moved(self, row: int) -> None:
        if self._quiet or row < 0:
            return
        self._pending = True
        self.moved_by_user.emit()

    def _activated(self, index: QModelIndex | QPersistentModelIndex) -> None:
        # A click chose already (`clicked`): a style that activates on a single click, or a double
        # click, would choose the same entry a second time (a job's check would run twice).
        if not self._in_mouse:
            self._chosen(index)

    def _chosen(self, index: QModelIndex | QPersistentModelIndex) -> None:
        self._pending = False
        row = index.row()
        if row < 0:
            return
        target = self.target_at(row)
        key = self.key_at(row)
        if target is not None:
            self.sub_entry_chosen.emit(key, target)
            return
        if self._sub_entries.get(key):
            self.page_entry_chosen.emit(key)


def _types(event: QKeyEvent) -> bool:
    """Return whether the key types a character of a type-ahead search (no Ctrl, Alt or Meta held)."""
    text = event.text()
    modifier = Qt.KeyboardModifier
    held = modifier.ControlModifier | modifier.AltModifier | modifier.MetaModifier
    if event.modifiers() & held:
        return False
    return bool(text) and text.isprintable()


def _row_of(navigation: "NavigationList", key: str, target: Target | None) -> int | None:
    """Return the row of the page's own entry (None `target`) or of its entry leading to `target`."""
    if target is None:
        return navigation.page_row(key)
    return navigation.sub_row(key, target)


def _put(navigation: "NavigationList", key: str, change: tuple[int, SubEntries]) -> None:
    """Replace the `change`'s count of entries below the page `key` with its entries (each indented by its level)."""
    first = navigation.page_row(key) + 1
    old_count, entries = change
    for _ in range(old_count):
        navigation.takeItem(first)
    for offset, shown in enumerate(entries):
        entry = _entry(key, shown.title, shown.level)
        entry.setData(TARGET_ROLE, shown.target)
        # As plain text: a job named `<b>x</b>` shows literally.
        entry.setToolTip(GuiQt.convertFromPlainText(shown.tooltip))
        entry.setData(Qt.ItemDataRole.AccessibleTextRole, shown.accessible_name)
        if not shown.enabled:
            usable = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            entry.setFlags(entry.flags() & ~usable)
        navigation.insertItem(first + offset, entry)


def _enabled(entry: QListWidgetItem) -> bool:
    return bool(entry.flags() & Qt.ItemFlag.ItemIsEnabled)


def _level_of(entry: QListWidgetItem) -> int:
    level = entry.data(LEVEL_ROLE)
    return level if isinstance(level, int) else PAGE_LEVEL


def _entry(key: str, title: str, level: int) -> QListWidgetItem:
    entry = QListWidgetItem(title)
    entry.setData(KEY_ROLE, key)
    entry.setData(LEVEL_ROLE, level)
    return entry
