"""The `QApplication` of the GUI, created once with the window icon (M8.3), and its appearance (M8.7)."""

from contextlib import ExitStack
from typing import override

from PySide6.QtCore import QEvent, Signal
from PySide6.QtWidgets import QApplication

from transcribe_ui.api.classes import AppearanceChoice
from transcribe_ui.gui.appearance import AccentSource, Appearance, platform_accent
from transcribe_ui.gui.constants import QT_APPLICATION_ARGUMENTS
from transcribe_ui.gui.icon import app_icon


class GuiApplication(QApplication):
    """The GUI's application object: it also tells when the application palette changed.

    Qt sends `ApplicationPaletteChange` to the application object only (Qt 6 deprecates the
    `paletteChanged` signal); an event filter on the application would see every event of
    every object.
    """

    # The application palette changed (the platform's, such as a new accent colour, or the app's own).
    palette_changed = Signal()

    @override
    def event(self, event: QEvent) -> bool:
        """Tell `palette_changed` about a palette change, then handle the event as `QApplication` does."""
        if event.type() == QEvent.Type.ApplicationPaletteChange:
            self.palette_changed.emit()
        return super().event(event)


def application() -> QApplication:
    """Return the running `QApplication`, creating it (a `GuiApplication`, with the window icon) on the first call."""
    existing = QApplication.instance()
    if isinstance(existing, QApplication):
        return existing
    app = GuiApplication(list(QT_APPLICATION_ARGUMENTS))
    app.setWindowIcon(app_icon())
    return app


def use_appearance(choice: AppearanceChoice, stack: ExitStack, accent: AccentSource = platform_accent) -> Appearance:
    """Paint the application in `choice`'s scheme and tint until `stack` closes (then the platform's own again).

    `accent` picks the accent colour (the platform's; the README's screenshots: a fixed one).
    """
    app = application()
    appearance = Appearance(app, accent)
    # Tests run several GUIs in one process: each gives the platform its palette back.
    stack.callback(appearance.close)
    if isinstance(app, GuiApplication):
        # A new accent colour of the OS while the app runs (the tests' application is pytest-qt's).
        app.palette_changed.connect(appearance.platform_changed)
        stack.callback(app.palette_changed.disconnect, appearance.platform_changed)
    appearance.apply(choice)
    return appearance
