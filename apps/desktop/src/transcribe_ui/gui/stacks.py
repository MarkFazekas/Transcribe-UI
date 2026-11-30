"""A stack of pages that asks only for the room of the page it shows (requirements F50).

Qt's `QStackedWidget` asks for the largest size of all its pages, the hidden ones too, and a page
in a scroll area (`gui/pages.py` `scrolled`) takes that as its least height: the job's table at
step 4 then scrolled inside a page that scrolled too, sized for the download page of step 5. Here
the hidden pages' size policy is `Ignored` (Qt's stacked layout then leaves out their sizes), and
the stack's height for a width is the shown page's. Qt's stacked layout still asks every page for
its height for a width when the stack sits in a layout, so a page with wrapped text answers none
while hidden (`hidden_height_for_width`).
"""

from typing import override

from PySide6.QtWidgets import QSizePolicy, QStackedWidget, QWidget

# The size policy of a hidden page: its sizes are left out.
_IGNORED = QSizePolicy.Policy.Ignored


def hidden_height_for_width(page: QWidget, height: int) -> int:
    """Return a page's `height` for a width, or -1 (none) while the page is hidden in its stack."""
    return -1 if page.isHidden() else height


class PageStack(QStackedWidget):
    """A `QStackedWidget` whose sizes are those of the page it shows."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Start empty; a change of the shown page asks the layout around it again."""
        super().__init__(parent)
        # Each page's own size policy, given back while it shows.
        self._policies: dict[QWidget, QSizePolicy] = {}
        self.currentChanged.connect(self._fit_pages)

    def add_page(self, page: QWidget) -> None:
        """Add `page` (the first one added shows; the others take no room until shown)."""
        self._policies[page] = page.sizePolicy()
        self.addWidget(page)
        self._fit_pages()

    @override
    def heightForWidth(self, width: int) -> int:
        """Return the shown page's height for `width` (-1: it has none)."""
        shown = self.currentWidget()
        return -1 if shown is None else shown.heightForWidth(width)

    def _fit_pages(self, *_qt_arguments: object) -> None:
        shown = self.currentWidget()
        for page, policy in self._policies.items():
            page.setSizePolicy(policy if page is shown else QSizePolicy(_IGNORED, _IGNORED))
        self.updateGeometry()
