"""Screenshots of the GUI for the README (plan m8 M8.6); run by `scripts/screenshots.py`, not by the test run.

The real window runs offscreen in English over the demo library's leg (`support/demo.py`: seeded
backend, fake media tools, moto, the fake Runpod API), and a user takes a job from the files to the
download (`support/demo_tour.py`), pictured on the way. The first start (the set-up wizard) has its
own fresh state. The pictures go to the folder `SCREENSHOTS_VARIABLE` names. The demo library lies
in pytest's base folder, which the script fixes, so the paths the pictures show stay the same.
"""

import os
from collections.abc import Iterator, Mapping
from contextlib import closing
from functools import partial
from pathlib import Path
from types import MappingProxyType

import pytest
from PySide6.QtGui import QImageWriter
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from support.batches import FIRST_BATCH_ID
from support.cloud import ManualTimers
from support.credentials import moto_bucket
from support.demo import build_library, demo_ports, library
from support.demo_tour import (
    Demo,
    create_confirmed,
    download_dialog,
    new_job,
    reviewed,
    shown_texts,
    start,
    transcribed,
    transcribing,
    upload,
)
from support.fakes import seeded_ports
from support.flow_window import open_job, planned_start, settle, started, wait
from support.launch_legs import LaunchLegs
from support.selection_window import settled_and_closed, settled_window
from transcribe_ui.api.backend import Backend
from transcribe_ui.gui import areas
from transcribe_ui.gui.cloud.install import install_cloud
from transcribe_ui.gui.settings.wizard import SetupWizard
from transcribe_ui.gui.shell import MainWindow

# Environment variable naming the folder the pictures are written to.
SCREENSHOTS_VARIABLE = "TRANSCRIBE_UI_SCREENSHOTS"
# Size of the main window in the pictures, in pixels.
WINDOW_SIZE = (1200, 760)
# Width of the start dialog in the pictures, in pixels (its table needs it).
START_WIDTH = 720
# Size of the download dialog in the pictures, in pixels (its plan's columns and a few rows).
DOWNLOAD_SIZE = (940, 520)
# Quality Qt's PNG writer turns into the highest zlib level: the smallest file.
SMALLEST_PNG = 0
# Texts the README quotes from each picture (its captions and its cost example).
QUOTED: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "review": ("Embedded subtitles (2)", "Audio tracks (2)"),
        "start": ("18 transcriptions in 1 job, 15 h 50 min of audio", "0.24 USD to 0.94 USD"),
        "cloud": ("6/18", "1 h 3 min left", "0.18 USD"),
        "job": ("Failed", "No speech"),
        "download": ("15 subtitles will be placed, 3 skipped",),
    }
)
# Prefix of the demo leg's bucket.
DEMO_BUCKET_PREFIX = "transcribe-demo-"


def picture(widget: QWidget, name: str) -> None:
    """Write what the widget shows now as `<name>.png` into the pictures' folder, compressed as far as PNG goes.

    The texts the README quotes from the picture (`QUOTED`) must be shown, so the README cannot drift.
    """
    shown = shown_texts(widget)
    unseen = [text for text in QUOTED.get(name, ()) if text not in shown]
    assert not unseen, f"{name}: the README quotes {unseen}, the picture shows:\n{shown}"
    folder = os.environ.get(SCREENSHOTS_VARIABLE)
    if not folder:
        pytest.fail(f"set {SCREENSHOTS_VARIABLE} to the folder of the pictures (scripts/screenshots.py does)")
    QApplication.processEvents()
    path = Path(folder) / f"{name}.png"
    # The writer takes the format from the suffix: `QImage.save` refuses the format as the bytes its stubs ask for.
    writer = QImageWriter(str(path))
    writer.setQuality(SMALLEST_PNG)
    assert writer.write(widget.grab().toImage()), f"cannot write {path}: {writer.errorString()}"


def _window(qtbot: QtBot, backend: Backend, log_dir: Path) -> MainWindow:
    window = settled_window(qtbot, backend, log_dir)
    window.resize(*WINDOW_SIZE)
    return window


@pytest.fixture
def demo(
    qtbot: QtBot, tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Demo]:
    """Return the shown window over the demo leg (credentials stored, cloud set up); every call has answered afterwards.

    The Cloud area gets manual timers, so the poll's interval passes only when the tour says so,
    and the leg's clock for its countdown.
    """
    root = tmp_path_factory.getbasetemp()
    build_library(root)
    with moto_bucket():
        legs = LaunchLegs(bucket_prefix=DEMO_BUCKET_PREFIX, base_ports=demo_ports)
        ports = legs(root)
        timers = ManualTimers()
        clock = legs.clouds[0].clock
        monkeypatch.setattr(areas, "install_cloud", partial(install_cloud, timers=timers, clock=clock.now))
        with closing(ports.state):
            window = _window(qtbot, Backend(ports), tmp_path / "log")
            yield Demo(window, ports, legs, timers, library(root))
            settled_and_closed(qtbot, window)


def test_setup_wizard(qtbot: QtBot, tmp_path: Path) -> None:
    """The first start: no credential is stored, so the set-up wizard opens at the accounts."""
    ports = seeded_ports(tmp_path / "fresh")
    with closing(ports.state):
        window = _window(qtbot, Backend(ports), tmp_path / "log")
        started(qtbot, window)
        wizard = window.findChild(SetupWizard)
        assert isinstance(wizard, SetupWizard)
        wait(qtbot, wizard.isVisible)
        picture(wizard, "setup-wizard")
        wizard.reject()
        settled_and_closed(qtbot, window)


def _files(qtbot: QtBot, demo: Demo, monkeypatch: pytest.MonkeyPatch) -> None:
    """New job (pictured), the job created; its review (pictured) and upload."""
    window = demo.window
    page = new_job(qtbot, demo, monkeypatch)
    picture(window, "new-job")
    create_confirmed(qtbot, window, page)
    review = reviewed(qtbot, window)
    picture(window, "review")
    upload(qtbot, window, review)


def _cloud(qtbot: QtBot, demo: Demo) -> None:
    """The start dialog (pictured), Start; the Cloud page while the worker transcribes (pictured), then its end."""
    window = demo.window
    dialog = planned_start(qtbot, window)
    dialog.resize(START_WIDTH, dialog.height())
    picture(dialog, "start")
    start(qtbot, window, dialog)
    transcribing(qtbot, demo)
    picture(window, "cloud")
    transcribed(qtbot, demo)


def _downloads(qtbot: QtBot, window: MainWindow) -> None:
    """The finished job's page (pictured) and its download dialog (pictured, then closed)."""
    open_job(qtbot, window, FIRST_BATCH_ID)
    settle(qtbot, window)
    picture(window, "job")
    dialog = download_dialog(qtbot, window)
    dialog.resize(*DOWNLOAD_SIZE)
    picture(dialog, "download")
    dialog.reject()


def test_a_job(qtbot: QtBot, demo: Demo, monkeypatch: pytest.MonkeyPatch) -> None:
    """A job from the files to the download, pictured on the way."""
    started(qtbot, demo.window)
    _files(qtbot, demo, monkeypatch)
    _cloud(qtbot, demo)
    _downloads(qtbot, demo.window)
