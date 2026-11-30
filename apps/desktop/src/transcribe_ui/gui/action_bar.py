"""The action row every step page ends with (plan m8 §M8.14; requirements T2, T5).

Left: Back (to the previous step that can be opened), then the page's other buttons; after a
gap the destructive ones (Delete, the cleanups), apart from the rest; then a stretch; right: at
most one `PrimaryButton`, the step's one next step. A hint line above the row says what the
primary waits for while it is disabled. The row holds no rule: the page fills it from the job
flow (`gui/steps/flow.py`) and its own display data.

Its widgets are made in the order they are laid out (the buttons a page puts in later go into
the two groups, which sit at their place), so Tab reads the row from left to right.
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from transcribe_ui.gui.accent import PrimaryButton
from transcribe_ui.gui.constants import ACTION_GAP
from transcribe_ui.gui.dialogs import wrapped_label
from transcribe_ui.gui.steps.flow import StepActions
from transcribe_ui.i18n.catalog import tr

# What a button does when clicked.
type OnClick = Callable[[], object]
# What a button does when clicked, if anything.
type Pressed = OnClick | None
# Called with the key of the button clicked.
type OnPress = Callable[[str], object]


def _call(on_click: OnClick, *_checked: object) -> None:
    """Call `on_click` without the `checked` argument of `clicked`."""
    on_click()


def _never_default(button: QPushButton) -> QPushButton:
    """Return the button so that it never reacts to a stray Enter (no default, no auto-default)."""
    button.setAutoDefault(False)
    button.setDefault(False)
    return button


@dataclass(frozen=True)
class BarButton:
    """A button of the action row: its key (passed back on a click), its text, whether it can be pressed."""

    key: str
    text: str
    enabled: bool = True


def _labels(buttons: "BarButtons") -> list[tuple[str, str]]:
    """Return each button's key and text (what makes a widget of its own)."""
    return [(button.key, button.text) for button in buttons]


# The buttons of a group, in order.
type BarButtons = tuple[BarButton, ...]


class ButtonGroup(QWidget):
    """A run of buttons of the action row, rebuilt from display data only when it changes."""

    def __init__(self, parent: QWidget) -> None:
        """Start empty."""
        super().__init__(parent)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self.buttons: dict[str, QPushButton] = {}
        self._shown: BarButtons | None = None

    def show_buttons(self, buttons: BarButtons, on_press: OnPress) -> None:
        """Show a button per entry; a click calls `on_press` with its key.

        Nothing is rebuilt while the buttons stay the same, so a click that lands during a reload
        still reaches its button.
        """
        if buttons == self._shown:
            return
        same_keys = _labels(buttons) == _labels(self._shown or ())
        self._shown = buttons
        if same_keys:
            # Only what can be pressed changed: the same widgets, so a click in flight still lands.
            for shown in buttons:
                self.buttons[shown.key].setEnabled(shown.enabled)
            return
        for old in self.buttons.values():
            self._layout.removeWidget(old)
            old.deleteLater()
        self.buttons = {}
        for shown in buttons:
            button = _never_default(QPushButton(shown.text, self))
            button.setEnabled(shown.enabled)
            button.clicked.connect(partial(_call, partial(on_press, shown.key)))
            self._layout.addWidget(button)
            self.buttons[shown.key] = button
        self.setVisible(bool(buttons))

    def add_fixed(self, key: str, text: str, on_click: OnClick) -> QPushButton:
        """Add a button that stays (its page shows or hides it), for a page whose buttons are always the same."""
        button = _never_default(QPushButton(text, self))
        button.clicked.connect(partial(_call, on_click))
        self._layout.addWidget(button)
        self.buttons[key] = button
        return button


class ActionBar(QWidget):
    """Back, the page's buttons, the destructive ones apart, a stretch, and the one primary on the right."""

    def __init__(self, parent: QWidget) -> None:
        """Start without Back and without a primary."""
        super().__init__(parent)
        self.hint = wrapped_label("", self)
        self.hint.setVisible(False)
        self.back_button = _never_default(QPushButton(tr("Back"), self))
        self.back_button.clicked.connect(self._go_back)
        self.secondary = ButtonGroup(self)
        self.destructive = ButtonGroup(self)
        self.primary_button = _never_default(PrimaryButton("", self))
        self.primary_button.clicked.connect(self._press_primary)
        self._lay_out()
        self._back: OnClick | None = None
        self._primary: OnClick | None = None
        self.show_back(None)
        self.show_primary(None)

    def show_back(self, on_back: OnClick | None) -> None:
        """Show Back with what it does (None hides it: the first step)."""
        self._back = on_back
        self.back_button.setVisible(on_back is not None)

    def show_primary(self, text: str | None, on_press: Pressed = None, *, enabled: bool = True) -> None:
        """Show the primary with `text`, enabled or not (None hides it: the step has no next step now)."""
        self._primary = on_press
        self.primary_button.setVisible(text is not None)
        if text is not None:
            self.primary_button.setText(text)
            self.primary_button.setEnabled(enabled and on_press is not None)

    def show_flow(self, actions: StepActions, *, ready: bool = True, waits_for: str = "") -> None:
        """Show the flow's Back and primary; the page adds whether it is `ready` for the primary, else what it `waits_for`.

        The hint line says what a disabled primary waits for: the page's reason first, else the flow's.
        """
        self.show_back(actions.back)
        primary = actions.primary
        if primary is None:
            self.show_primary(None)
            self.show_hint("")
            return
        enabled = primary.enabled and ready
        self.show_primary(primary.label, actions.press, enabled=enabled)
        if enabled:
            self.show_hint("")
        else:
            self.show_hint(waits_for or primary.hint)

    def show_hint(self, text: str) -> None:
        """Show what the primary waits for ("" hides the line)."""
        self.hint.setText(text)
        self.hint.setVisible(bool(text))

    def _lay_out(self) -> None:
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.hint)
        row = QHBoxLayout()
        column.addLayout(row)
        row.addWidget(self.back_button)
        row.addWidget(self.secondary)
        row.addSpacing(ACTION_GAP)
        row.addWidget(self.destructive)
        row.addStretch()
        row.addWidget(self.primary_button)

    def _go_back(self) -> None:
        if self._back is not None:
            self._back()

    def _press_primary(self) -> None:
        if self._primary is not None and self.primary_button.isEnabled():
            self._primary()
