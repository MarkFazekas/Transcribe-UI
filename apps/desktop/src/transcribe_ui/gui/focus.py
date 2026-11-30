"""Tab stops of a part of the window, in the order it lays them out (Qt-only helpers, no state).

Qt's focus chain keeps a widget's place from when it was made and appends the controls made or
given a parent later (a job's buttons, the languages offered, a section another area adds) at
its end, so Tab would reach them last. `tab_stops` gives a part's stops in the order of its
widget tree, and `chain_after` puts stops right after another one.
"""

from collections.abc import Iterator
from itertools import pairwise

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTabWidget, QWidget


def is_stop(widget: QWidget) -> bool:
    """Return whether Tab can stop at `widget` itself (a widget with a focus proxy passes it on)."""
    tab = Qt.FocusPolicy.TabFocus
    tabbed = widget.focusPolicy() & tab == tab
    return tabbed and widget.focusProxy() is None


def stops_from(start: QWidget, count: int) -> list[QWidget]:
    """Return `start` and the Tab stops that follow it in the window's focus chain, `count` in all."""
    found = [start]
    widget = start.nextInFocusChain()
    while widget is not None and widget is not start and len(found) < count:
        if is_stop(widget):
            found.append(widget)
        widget = widget.nextInFocusChain()
    return found


def tab_stops(page: QWidget) -> list[QWidget]:
    """Return the widgets of `page` Tab can stop at, in the order of the page's widget tree (`_tree`).

    That is the order the page lays them out in, also for the controls it builds later, which
    the window's focus chain appends at its end. Hidden and disabled ones count too: Tab skips
    them while they are, and they keep their place. Chaining them (`chain_after`, the step bar's
    `order_tabs`) overrides any order the page set with `setTabOrder` itself (no page sets one).
    """
    return [widget for widget in _tree(page) if is_stop(widget)]


def _tree(parent: QWidget) -> Iterator[QWidget]:
    """Yield the widgets below `parent`, each before its children, children in `children()` order.

    That is the order they were created in (a widget given another parent moves to the end of its
    new parent's list), not their layout's: a page creates its controls in the order it lays them
    out. A tab widget's tab bar comes before its pages (Qt adds the bar after the pages' stack).
    Popups (a combo box's list, a button's menu) are windows of their own: neither they nor
    their children are yielded.
    """
    widgets = (child for child in parent.children() if isinstance(child, QWidget))
    children = [child for child in widgets if not child.isWindow()]
    if isinstance(parent, QTabWidget):
        tab_bar = parent.tabBar()
        # A stable sort: the bar first, the others in their order.
        children.sort(key=lambda child: child is not tab_bar)
    for child in children:
        yield child
        yield from _tree(child)


def chain_after(previous: QWidget, widgets: list[QWidget]) -> None:
    """Chain `widgets` one after the other right after `previous` in the window's focus chain."""
    for earlier, widget in pairwise([previous, *widgets]):
        QWidget.setTabOrder(earlier, widget)
