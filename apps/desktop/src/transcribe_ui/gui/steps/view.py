"""The step header widget: the four steps of a job across its full width, with Back and Next (plan m6 §1 "Layout").

The pages of the steps (New job, review and upload, the job page) hand theirs to the window's
step bar (`gui/steps/dock.py`), which shows it at the window's bottom across its full width; the
dialogs of the steps (start transcription, download) place it at their bottom. A page gives it
the job's stage; Back and Next show only when the page connects them. It decides nothing: the
stage is the backend's, the navigation the page's.
"""

from collections.abc import Callable
from typing import override

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from transcribe_ui.batches.responses import BatchStage
from transcribe_ui.gui.appearance import active, high_contrast, qt_colour, rgb
from transcribe_ui.gui.steps.colours import track_colour
from transcribe_ui.gui.steps.constants import DONE_MARK, STEPS, TRACK_GAP, TRACK_HEIGHT, TRACK_RADIUS, StepState
from transcribe_ui.gui.steps.viewmodel import StepView, step_views
from transcribe_ui.i18n.catalog import tr

# What Back or Next does (None: the button is hidden).
type Navigate = Callable[[], object] | None


def step_text(step: StepView) -> str:
    """Return a step's label: its number and title, a check mark when done."""
    text = f"{step.number}. {step.title}"
    return f"{DONE_MARK} {text}" if step.state == "done" else text


class StepTrack(QWidget):
    """The bar above a step's title: in the accent colour up to the job's step, a faint line after it.

    In high contrast mode the filled bars take the window's text colour instead of the accent.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """Start as an upcoming step's bar, as wide as its step."""
        super().__init__(parent)
        self.state: StepState = "upcoming"
        self.setFixedHeight(TRACK_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def show_state(self, state: StepState) -> None:
        """Paint the bar of a step in `state`."""
        if state != self.state:
            self.state = state
            self.update()

    @override
    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint the bar with rounded ends, in the colour of its state on the window's background."""
        palette = self.palette()
        window = rgb(active(palette, QPalette.ColorRole.Window))
        text = rgb(active(palette, QPalette.ColorRole.WindowText))
        accent = text
        if not high_contrast():
            accent = rgb(active(palette, QPalette.ColorRole.Accent))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qt_colour(track_colour(self.state, accent, window, text)))
        painter.drawRoundedRect(QRectF(self.rect()), TRACK_RADIUS, TRACK_RADIUS)
        painter.end()


class StepHeader(QWidget):
    """A track and a title per step, sharing its full width (the current one bold, the shown one underlined).

    Back and Next sit at its ends.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """Start at the first step, without Back and Next."""
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.back_button = self._button(tr("Back"), self._go_back)
        layout.addWidget(self.back_button)
        self.tracks: list[StepTrack] = []
        self.step_labels: list[QLabel] = []
        for key in STEPS:
            # Every step gets the same share of the width.
            layout.addWidget(self._step(key), 1)
        self.next_button = self._button(tr("Next"), self._go_next)
        layout.addWidget(self.next_button)
        self._back: Navigate = None
        self._next: Navigate = None
        self.steps: tuple[StepView, ...] = ()
        self.show_stage(None)
        self.set_navigation(None, None)

    def show_stage(self, stage: BatchStage | None, shown: str | None = None) -> None:
        """Show a job at `stage` (None: a job not created yet), the page showing step `shown` (default: the stage's)."""
        self.steps = step_views(stage, shown)
        for index, step in enumerate(self.steps):
            label = self.step_labels[index]
            label.setText(step_text(step))
            font = label.font()
            font.setBold(step.state == "current")
            font.setUnderline(step.shown)
            label.setFont(font)
            self.tracks[index].show_state(step.state)

    def set_navigation(self, back: Navigate, forward: Navigate) -> None:
        """Show Back and Next with what they do; None hides the button."""
        self._back = back
        self._next = forward
        self.back_button.setVisible(back is not None)
        self.next_button.setVisible(forward is not None)

    def _button(self, text: str, on_click: Callable[[], None]) -> QPushButton:
        button = QPushButton(text, self)
        button.clicked.connect(on_click)
        return button

    def _step(self, key: str) -> QWidget:
        step = QWidget(self)
        # Named by its step (`STEPS`), for tests and accessibility tools.
        step.setObjectName(key)
        column = QVBoxLayout(step)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(TRACK_GAP)
        track = StepTrack(step)
        label = QLabel(step)
        label.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        column.addWidget(track)
        column.addWidget(label)
        self.tracks.append(track)
        self.step_labels.append(label)
        return step

    def _go_back(self) -> None:
        if self._back is not None:
            self._back()

    def _go_next(self) -> None:
        if self._next is not None:
            self._next()
