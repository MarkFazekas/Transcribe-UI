"""The real wiring of the appearance (plan m8 M8.7): `GuiApplication`, `palette_changed`, `use_appearance`.

A subprocess, because the test session's own `QApplication` is pytest-qt's, not the GUI's.
"""

import json
import os
import subprocess
import sys

# Starts the GUI's application and appearance offscreen, changes the platform's palette, and
# prints how often `palette_changed` fired and the palette was rebuilt, and the signal's
# receivers before, during and after `use_appearance`.
PROBE = """
import contextlib, json
from PySide6.QtCore import SIGNAL, QEventLoop, QTimer
from PySide6.QtGui import QPalette
from transcribe_ui.api.classes import AppearanceChoice
from transcribe_ui.gui.appearance import Appearance
from transcribe_ui.gui.application import application, use_appearance

app = application()
signal = SIGNAL("palette_changed()")
fired, rebuilt = [], []
original = Appearance.refresh

def counted(self):
    rebuilt.append(1)
    original(self)

def settle():
    loop = QEventLoop()
    QTimer.singleShot(100, loop.quit)
    loop.exec()

Appearance.refresh = counted
before = app.receivers(signal)
app.palette_changed.connect(lambda: fired.append(1))
with contextlib.ExitStack() as stack:
    use_appearance(AppearanceChoice(appearance="dark", tinted_backgrounds=True), stack)
    settle()
    during = app.receivers(signal)
    rebuilt.clear()
    fired.clear()
    app.setPalette(QPalette())
    settle()
    changed = {"fired": len(fired), "rebuilt": len(rebuilt)}
after = app.receivers(signal)
print(json.dumps({"type": type(app).__name__, "before": before, "during": during, "after": after, **changed}))
"""
# How long the probe process may run, in seconds.
PROBE_TIMEOUT_S = 60


def test_a_platform_palette_change_rebuilds_once() -> None:
    """A platform palette change fires `palette_changed` and rebuilds once; closing the stack disconnects it.

    `application()` is a `GuiApplication`; the rebuild's own palette change starts no other.
    """
    probe = subprocess.run(  # noqa: S603  # fixed arguments: this interpreter and a constant script
        [sys.executable, "-c", PROBE],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        check=False,
        timeout=PROBE_TIMEOUT_S,
    )
    assert probe.returncode == 0, probe.stderr
    report = json.loads(probe.stdout.strip().splitlines()[-1])
    # Exact counts: Qt (pinned 6.12) sends no ApplicationPaletteChange when a palette equal to the current is set.
    # The test's own receiver is connected after `before` and stays; the appearance's goes with the stack.
    assert report == {"type": "GuiApplication", "before": 0, "during": 2, "after": 1, "fired": 2, "rebuilt": 1}
