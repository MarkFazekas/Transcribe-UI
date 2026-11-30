"""The step header widget: the five steps of a job across its full width; each title opens its step (plan m8 §M8.14).

The pages of the steps (New job, the job page) hand theirs to the window's step bar
(`gui/steps/dock.py`), which shows it at the window's bottom across its full width. A page gives
it the job's flow (`gui/steps/flow.py`) and the step it shows; a title whose step can be opened
is a button that asks the page to open it, the others are disabled with the reason as tooltip.
It decides nothing: the flow is the backend's summary rendered, the navigation the page's.
"""

from collections.abc import Callable
from functools import partial
from typing import override

from PySide6.QtCore import QEvent, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QFont, QPainter, QPaintEvent, QPalette, QResizeEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLayout,
    QLayoutItem,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from transcribe_ui.batches.responses import BatchStage
from transcribe_ui.gui.appearance import active, high_contrast, qt_colour, rgb
from transcribe_ui.gui.steps.colours import track_colour
from transcribe_ui.gui.steps.constants import (
    DONE_MARK,
    FIRST_STEP,
    STEPS,
    TITLE_LEAST_TEXT,
    TRACK_GAP,
    TRACK_HEIGHT,
    TRACK_RADIUS,
    StepKey,
    StepState,
)
from transcribe_ui.gui.steps.flow import FlowStep, JobFlow, job_flow, stage_flow
from transcribe_ui.gui.steps.widths import share_widths

# Opens a step of the shown job (None: the titles open nothing).
type OpenStep = Callable[[StepKey], object] | None


def step_text(step: FlowStep) -> str:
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


def _button_margin(button: QWidget) -> int:
    """Return the style's margin between a button's frame and its text, in pixels."""
    return button.style().pixelMetric(QStyle.PixelMetric.PM_ButtonMargin, None, button)


def _text_inset(button: QWidget) -> int:
    """Return how far a step's text keeps from each side: the style's frame, never more than its button margin."""
    frame = button.style().pixelMetric(QStyle.PixelMetric.PM_DefaultFrameWidth, None, button)
    return max(min(frame, _button_margin(button)), 0)


def _asked_width(button: QWidget, text: str) -> int:
    """Return the width a step's title asks for to show `text` whole: the text and its button margins."""
    return 2 * _button_margin(button) + button.fontMetrics().horizontalAdvance(text)


def _margin_room(button: QWidget) -> int:
    """Return the width inside a button's margins on both sides: where a cut title's text goes."""
    return max(button.width() - 2 * _button_margin(button), 0)


class StepTitle(QPushButton):  # noqa: WPS214 -- its title's accessors, its sizes and Qt's event handlers of one button
    """A step's title, a flat button that opens its step; cut at its end with "…" while too narrow.

    It never makes the header (and so the window) wider than its share: its least width is
    `TITLE_LEAST_TEXT`. Its tooltip is the full title while it is cut, and why the step cannot be
    opened while it is disabled. The style paints the button without its text (focus frame and
    hover as any flat button); the title paints its text itself, centred in its width less the
    style's frame on each side. Its size hint asks for the style's button margin on each side
    besides the text, at least that frame, so a title as wide as it asks is never cut, whatever
    margins a style would put around a button's text; a cut title keeps that margin on each side
    too, clear of the focus frame. The button's own text stays empty: the title is plain text
    (an `&` shows as typed, no mnemonic or shortcut), its accessible name the full title, and it
    is cut again when its font or style changes.
    """

    def __init__(self, parent: QWidget) -> None:
        """Start empty and flat; Tab and a click reach it while it is enabled."""
        # Set first: the button's own construction sends events `changeEvent` handles.
        self._title = ""
        self._hint = ""
        # The text shown: the title, or the title cut.
        self._shown = ""
        super().__init__(parent)
        self.setFlat(True)
        self.setAutoDefault(False)
        # Wants its whole title, takes less down to `TITLE_LEAST_TEXT`.
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def show_reach(self, *, reachable: bool, navigable: bool) -> None:
        """Open the step while `reachable` on a header that opens steps (`navigable`).

        A step that cannot be opened is disabled, its reason the accessible description too; on
        a header that opens nothing (New job, the download dialog) every title reads as text: not
        greyed, no Tab stop, no hand cursor.
        """
        self.setEnabled(reachable or not navigable)
        opens = reachable and navigable
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if opens else Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor if opens else Qt.CursorShape.ArrowCursor)
        self.setAccessibleDescription("" if reachable else self._hint)

    def title(self) -> str:
        """Return the full title (the button may show it cut)."""
        return self._title

    def shown_text(self) -> str:
        """Return the text shown: the full title, or the title cut with "…"."""
        return self._shown

    def show_title(self, text: str, font: QFont, hint: str) -> None:
        """Show `text` in `font`; `hint` (why the step cannot be opened) is the tooltip of a disabled title."""
        self._title = text
        self._hint = hint
        self.setFont(font)
        self.setAccessibleName(text)
        # Its size hint follows the title.
        self.updateGeometry()
        self._fit()

    def text_room(self) -> int:
        """Return the width the title's text has: the button's width less its frame on each side."""
        return max(self.width() - 2 * _text_inset(self), 0)

    @override
    def sizeHint(self) -> QSize:
        """Return the size of the full title."""
        height = super().sizeHint().height()
        return QSize(_asked_width(self, self._title), height)

    @override
    def minimumSizeHint(self) -> QSize:
        """Return the least size: the width of `TITLE_LEAST_TEXT`, the full height."""
        height = super().minimumSizeHint().height()
        return QSize(_asked_width(self, TITLE_LEAST_TEXT), height)

    @override
    def resizeEvent(self, event: QResizeEvent) -> None:
        """Cut the title to the new width."""
        super().resizeEvent(event)
        self._fit()

    @override
    def changeEvent(self, event: QEvent) -> None:
        """Cut the title again for a new font or style (the width may stay, the text's width does not)."""
        super().changeEvent(event)
        if event.type() in {QEvent.Type.FontChange, QEvent.Type.StyleChange}:
            self._fit()

    @override
    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint the flat button without text (the style's hover, press and focus), then the shown text in its room."""
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        inset = _text_inset(self)
        room = self.rect().adjusted(inset, 0, -inset, 0)
        role = QPalette.ColorRole.ButtonText
        text = (option.palette, self.isEnabled(), self._shown, role)
        painter.drawItemText(room, Qt.AlignmentFlag.AlignCenter, *text)
        painter.end()

    def _fit(self) -> None:
        # Cut only when the whole title is wider than its room (the measure of `sizeHint`); a cut
        # title keeps the button margins, as a whole one at its asked width does.
        metrics = self.fontMetrics()
        title = self._title
        cut = metrics.horizontalAdvance(title) > self.text_room()
        if cut:
            title = metrics.elidedText(title, Qt.TextElideMode.ElideRight, _margin_room(self))
        if title != self._shown:
            self._shown = title
            self.update()
        tooltip = self._title if cut else ""
        if self._hint:
            tooltip = f"{self._title}: {self._hint}" if cut else self._hint
        self.setToolTip(tooltip)


class StepsLayout(QHBoxLayout):
    """The header's row of steps, each as wide as `share_widths` gives it.

    Its size hint and least size are the box layout's: the steps' together with the gaps. It
    places the steps itself: equal shares while every title fits one, else by need (the
    shorter titles share the rest), the widest titles cut first when the row is narrower.
    """

    @override
    def setGeometry(self, rect: QRect) -> None:
        """Place the steps in `rect` from the leading edge, each as wide as its share."""
        QLayout.setGeometry(self, rect)
        area = rect.marginsRemoved(self.contentsMargins())
        steps = _laid_out(self)
        gap = self._gap()
        widths = share_widths(
            area.width() - gap * (len(steps) - 1),
            [step.sizeHint().width() for step in steps],
            [step.minimumSize().width() for step in steps],
        )
        owner = self.parentWidget()
        direction = Qt.LayoutDirection.LeftToRight if owner is None else owner.layoutDirection()
        left = area.left()
        for step, width in zip(steps, widths, strict=True):
            placed = QRect(left, area.top(), width, area.height())
            step.setGeometry(QStyle.visualRect(direction, area, placed))
            left += width + gap

    def _gap(self) -> int:
        """Return the space between two steps: the layout's spacing (a style without one: its spacing of controls)."""
        spacing = self.spacing()
        owner = self.parentWidget()
        if spacing >= 0 or owner is None:
            return max(spacing, 0)
        control = QSizePolicy.ControlType.DefaultType
        horizontal = Qt.Orientation.Horizontal
        spacing = owner.style().layoutSpacing(control, control, horizontal, None, owner)
        return max(spacing, 0)


def _laid_out(layout: QLayout) -> list[QLayoutItem]:
    """Return the layout's steps in order: its items that take room (a hidden step takes none, as in `QBoxLayout`)."""
    found = (layout.itemAt(index) for index in range(layout.count()))
    return [step for step in found if step is not None and not step.isEmpty()]


class StepHeader(QWidget):
    """A track and a title per step, sharing its full width (the current one bold, the shown one underlined).

    A title whose step can be opened calls `open_step` with the step; the others are disabled.
    """

    def __init__(self, parent: QWidget | None = None, open_step: OpenStep = None) -> None:
        """Start at the first step of a job not created yet; a title calls `open_step` (None: nothing)."""
        super().__init__(parent)
        layout = StepsLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tracks: list[StepTrack] = []
        self.step_labels: list[StepTitle] = []
        self.titles: dict[StepKey, StepTitle] = {}
        for key in STEPS:
            # Equal shares while every title fits one, else by need (`StepsLayout`).
            layout.addWidget(self._step(key))
        self._open_step = open_step
        self.steps: tuple[FlowStep, ...] = ()
        self.shown: StepKey = FIRST_STEP
        self.show_flow(job_flow(None), FIRST_STEP)

    def show_flow(self, flow: JobFlow, shown: StepKey) -> None:
        """Show a job's flow, the page showing the step `shown`.

        On a header whose titles open nothing, no title says why its step cannot be opened.
        """
        self.steps = flow.steps
        self.shown = shown
        navigable = self._open_step is not None
        for index, step in enumerate(flow.steps):
            title = self.step_labels[index]
            font = title.font()
            font.setBold(step.state == "current")
            font.setUnderline(step.key == shown)
            title.show_title(step_text(step), font, step.hint if navigable else "")
            title.show_reach(reachable=step.reachable, navigable=navigable)
            self.tracks[index].show_state(step.state)

    def show_stage(self, stage: BatchStage | None, shown: StepKey | None = None) -> None:
        """Show a job at `stage` (None: not created yet) showing `shown` (default: its step); its titles open nothing."""
        flow = stage_flow(stage)
        self.show_flow(flow, flow.landing if shown is None else shown)

    def _step(self, key: StepKey) -> QWidget:
        step = QWidget(self)
        # Named by its step (`STEPS`), for tests and accessibility tools.
        step.setObjectName(key)
        column = QVBoxLayout(step)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(TRACK_GAP)
        track = StepTrack(step)
        title = StepTitle(step)
        title.clicked.connect(partial(self._chosen, key))
        column.addWidget(track)
        column.addWidget(title)
        self.tracks.append(track)
        self.step_labels.append(title)
        self.titles[key] = title
        return step

    def _chosen(self, key: StepKey, *_checked: object) -> None:
        if self._open_step is not None:
            self._open_step(key)
