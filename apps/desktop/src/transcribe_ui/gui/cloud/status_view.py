"""The status bar line of the window: the cloud run, a machine needing attention, a failed check (links)."""

from collections.abc import Callable
from html import escape

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel, QWidget

from transcribe_ui.gui.cloud.area import CloudModels
from transcribe_ui.gui.cloud.constants import COUNTDOWN_TICK_MS, STATUS_SEPARATOR
from transcribe_ui.gui.cloud.ports import Clock
from transcribe_ui.gui.cloud.status import StatusItem, status_items

# Follows a status bar link: its target (`StatusTarget`).
type FollowLink = Callable[[str], object]


def _link(shown: StatusItem) -> str:
    target = escape(shown.target)
    text = escape(shown.text)
    return f'<a href="{target}">{text}</a>'


def _timer(parent: QWidget, interval_ms: int, tick: Callable[[], None]) -> QTimer:
    timer = QTimer(parent)
    timer.setInterval(interval_ms)
    timer.timeout.connect(tick)
    return timer


class StatusLine(QLabel):
    """The linked items of `status_items`, repainted on every change and each second while a run counts down."""

    def __init__(
        self,
        models: CloudModels,
        clock: Clock,
        on_link: FollowLink,
        parent: QWidget | None = None,
    ) -> None:
        """Show the items of the models; a click on a link calls `on_link(target)`."""
        super().__init__(parent)
        self._runs = models.runs
        self._clock = clock
        self._on_link = on_link
        self._models = models
        self.shown: tuple[StatusItem, ...] = ()
        self.linkActivated.connect(self._follow)
        self.timer = _timer(self, COUNTDOWN_TICK_MS, self.refresh)
        for model in (models.runs, models.poll, models.machines, models.key):
            model.subscribe(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        """Show the current items."""
        now = self._clock()
        self.shown = status_items(self._models, now)
        links = [_link(shown) for shown in self.shown]
        self.setText(STATUS_SEPARATOR.join(links))
        current = self._runs.current
        finish = None if current is None else current.estimated_finish_at
        counting = finish is not None and self._runs.run_active()
        if not counting:
            self.timer.stop()
        elif not self.timer.isActive():
            self.timer.start()

    def _follow(self, link: str) -> None:
        self._on_link(link)
