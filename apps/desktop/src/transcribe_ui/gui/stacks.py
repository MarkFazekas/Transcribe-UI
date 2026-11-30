"""A stack of pages that asks only for the room of the page it shows (requirements F50).

Qt's `QStackedWidget` asks for the largest size of all its pages, the hidden ones too, and a page
in a scroll area (`gui/pages.py` `scrolled`) takes that as its least height: the job's table at
step 4 then scrolled inside a page that scrolled too, sized for the download page of step 5. Here
the hidden pages' size policy is `Ignored` (Qt's stacked layout then leaves out their sizes), and
the stack's height for a width is the shown page's (asked by a scroll area whose widget the
stack is, as the Jobs page). Qt's stacked layout still asks every page for its height for a
width when the stack sits in a layout (the job page's step stack), so a step page answers none
while hidden (`hidden_height_for_width`). A page of the stack keeps Qt's default size policy:
the stack sets it.
"""

from typing import override

from PySide6.QtWidgets import QSizePolicy, QStackedWidget, QWidget


def hidden_height_for_width(page: QWidget, height: int) -> int:
    """Return a page's `height` for a width, or -1 (none) while the page is hidden in its stack."""
    return -1 if page.isHidden() else height


class PageStack(QStackedWidget):
    """A `QStackedWidget` whose sizes are those of the page it shows."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Start empty; a change of the shown page asks the layout around it again."""
        super().__init__(parent)
        self.currentChanged.connect(self._fit_pages)

    def add_page(self, page: QWidget) -> None:
        """Add `page` (the first one added shows; the others take no room until shown).

        The page must not set its own size policy: the stack sets it on every change of the shown page.
        """
        self.addWidget(page)
        self._fit_pages()

    @override
    def heightForWidth(self, width: int) -> int:
        """Return the shown page's height for `width` (-1: it has none)."""
        shown = self.currentWidget()
        return -1 if shown is None else shown.heightForWidth(width)

    def _fit_pages(self, *_qt_arguments: object) -> None:
        shown = self.currentWidget()
        pages = [self.widget(index) for index in range(self.count())]
        for page in filter(None, pages):
            # Hidden: its sizes are left out; shown: Qt's default.
            policy = QSizePolicy.Policy.Preferred if page is shown else QSizePolicy.Policy.Ignored
            page.setSizePolicy(policy, policy)
        self.updateGeometry()
