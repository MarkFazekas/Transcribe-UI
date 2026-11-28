"""The `QApplication` of the GUI, created once with the window icon (M8.3), and its appearance (M8.7)."""

from contextlib import ExitStack

from PySide6.QtWidgets import QApplication

from transcribe_ui.api.classes import AppearanceSetting
from transcribe_ui.gui.appearance import Appearance
from transcribe_ui.gui.constants import QT_APPLICATION_ARGUMENTS
from transcribe_ui.gui.icon import app_icon


def application() -> QApplication:
    """Return the running `QApplication`, creating it (with the window icon) on the first call."""
    existing = QApplication.instance()
    if isinstance(existing, QApplication):
        return existing
    app = QApplication(list(QT_APPLICATION_ARGUMENTS))
    app.setWindowIcon(app_icon())
    return app


def use_appearance(setting: AppearanceSetting, stack: ExitStack) -> Appearance:
    """Paint the application in `setting`'s scheme until `stack` closes (then the platform's own again)."""
    appearance = Appearance(application())
    # Tests run several GUIs in one process: each gives the platform its palette back.
    stack.callback(appearance.close)
    appearance.apply(setting)
    return appearance
