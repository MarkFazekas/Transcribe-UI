"""Screenshots of the GUI for the README (plan m8 M8.6); run by `scripts/screenshots.py`, not by the test run.

The real window runs offscreen in English over the demo library's leg (`support/demo.py`: seeded
backend, fake media tools, moto, the fake Runpod API), and a user takes a job from the files to the
download (`support/demo_tour.py`), pictured on the way. The first start (the set-up wizard) has its
own fresh state. The pictures go to the folder `SCREENSHOTS_VARIABLE` names. The demo library lies
in pytest's base folder, which the script fixes, so the paths the pictures show stay the same.
"""

import os
import re
from collections.abc import Iterator, Mapping
from contextlib import closing
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

import pytest
from PySide6.QtGui import QImage, QImageWriter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from support.actions import scenario_batch_id
from support.batches import FIRST_BATCH_ID
from support.cloud import ManualTimers
from support.credentials import moto_bucket
from support.demo import build_library, demo_ports, library
from support.demo_tour import (
    Demo,
    create_confirmed,
    download_step,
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
from support.painting import pictured_look
from support.selection_window import settled_and_closed, settled_window
from support.step_window import jobs_of, scenario_window
from transcribe_ui.api.backend import Backend
from transcribe_ui.gui import areas
from transcribe_ui.gui.cloud.install import install_cloud
from transcribe_ui.gui.settings.wizard import SetupWizard
from transcribe_ui.gui.shell import MainWindow


class Quote(NamedTuple):
    """Words of the README about a picture, and the window's text that must show the same."""

    readme: str
    shown: str


# Environment variable naming the folder the pictures are written to.
SCREENSHOTS_VARIABLE = "TRANSCRIBE_UI_SCREENSHOTS"
# Size of the main window in the pictures, in pixels.
WINDOW_SIZE = (1200, 760)
# Width of the start dialog in the pictures, in pixels (its table needs it).
START_WIDTH = 720
# How often a picture is taken again until two in a row are the same.
SETTLE_ATTEMPTS = 20
# Milliseconds the event loop runs between two pictures of one widget.
SETTLE_WAIT_MS = 50
# Quality Qt's PNG writer turns into the highest zlib level: the smallest file.
SMALLEST_PNG = 0
# The README, whose captions and cost example quote the pictures.
README = Path(__file__).resolve().parents[3] / "README.md"
# Per picture: what the README says about it, and the text of the window that says the same.
QUOTED: Mapping[str, tuple[Quote, ...]] = MappingProxyType(
    {
        "review": (
            Quote("an embedded English subtitle and two audio tracks", "Embedded subtitles (2)"),
            Quote("an embedded English subtitle and two audio tracks", "Audio tracks (2)"),
        ),
        "start": (
            Quote("18 transcriptions, 15 h 50 min of audio", "18 transcriptions in 1 job, 15 h 50 min of audio"),
            Quote("estimated at 0.15 to 0.52 USD", "0.15 USD to 0.52 USD"),
        ),
        "cloud": (
            Quote("6 of 18 transcriptions done", "6/18"),
            Quote("1 h 3 min left", "1 h 3 min left"),
            Quote("0.18 USD so far", "0.18 USD"),
        ),
        "job": (
            Quote("one transcription failed", "Failed"),
            Quote("one found no speech", "No speech"),
        ),
        "download": (Quote("15 subtitles to place and 3 skipped", "15 subtitles will be placed, 3 skipped"),),
    }
)
# The job opened in the navigation's picture (at step 4, every step open), and the scenario
# jobs' names there (their default names are all the same).
OPEN_SCENARIO = "ready"
NAVIGATION_NAMES: Mapping[str, str] = MappingProxyType(
    {
        "ready": "Physics lectures",
        "reviewing_open": "Holiday 2025",
        "composing": "Drafts",
        "uploading_done": "Interviews",
        "transcribed_flagged": "Conference talks",
    },
)
# Prefix of the demo leg's bucket.
DEMO_BUCKET_PREFIX = "transcribe-demo-"


def settled_image(widget: QWidget) -> QImage:
    """Return the widget's picture once laid out afresh and two pictures in a row are the same.

    A resize back and forth lays every row out again at the final width: a wrapped label laid
    out while its width was still changing otherwise keeps a height that differs between runs.
    """
    size = widget.size()
    widget.resize(size.width() + 1, size.height())
    QApplication.processEvents()
    widget.resize(size)
    QApplication.processEvents()
    assert widget.size() == size, f"{widget!r} did not go back to {size}"
    image = widget.grab().toImage()
    for _ in range(SETTLE_ATTEMPTS):
        QTest.qWait(SETTLE_WAIT_MS)
        again = widget.grab().toImage()
        if again == image:
            return image
        image = again
    pytest.fail(f"{widget!r} kept changing; no stable picture")


def shows(shown: str, text: str) -> bool:
    """Return whether `shown` holds `text` as whole words: "6/18" is not found in "16/18", "0.18" not in "10.18"."""
    return re.search(rf"(?<![\w.]){re.escape(text)}(?!\w)", shown) is not None


def _check_quotes(widget: QWidget, name: str) -> None:
    """The README says what `QUOTED` lists about the picture, and the widget shows the matching texts."""
    readme = " ".join(README.read_text(encoding="utf-8").split())
    shown = shown_texts(widget)
    quotes = QUOTED.get(name, ())
    unsaid = [quote.readme for quote in quotes if quote.readme not in readme]
    assert not unsaid, f"{name}: the README no longer says {unsaid}; update QUOTED with it"
    unseen = [quote.shown for quote in quotes if not shows(shown, quote.shown)]
    assert not unseen, f"{name}: the window does not show {unseen} (the README says so); it shows:\n{shown}"


def picture(widget: QWidget, name: str) -> None:
    """Write what the widget shows now as `<name>.png` into the pictures' folder, compressed as far as PNG goes.

    What the README says about the picture must match what it shows (`QUOTED`).
    """
    _check_quotes(widget, name)
    folder = os.environ.get(SCREENSHOTS_VARIABLE)
    if not folder:
        pytest.fail(f"set {SCREENSHOTS_VARIABLE} to the folder of the pictures (scripts/screenshots.py does)")
    path = Path(folder) / f"{name}.png"
    # The writer takes the format from the suffix: `QImage.save` refuses the format as the bytes its stubs ask for.
    writer = QImageWriter(str(path))
    writer.setQuality(SMALLEST_PNG)
    assert writer.write(settled_image(widget)), f"cannot write {path}: {writer.errorString()}"


def _window(qtbot: QtBot, backend: Backend, log_dir: Path) -> MainWindow:
    window = settled_window(qtbot, backend, log_dir)
    window.resize(*WINDOW_SIZE)
    return window


@pytest.fixture(autouse=True)
def _pictured_look(qapp: QApplication) -> Iterator[None]:
    """Paint every window of the tour as `run_gui` does (`pictured_look`); `qapp` creates the application first."""
    assert qapp is QApplication.instance()
    with pictured_look():
        yield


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


def _step(qtbot: QtBot, window: MainWindow, step: str, name: str) -> None:
    """Open the job's step `step` as the sidebar does, then picture the window as `name`."""
    window.context.signals.open_step.emit(FIRST_BATCH_ID, step)
    page = jobs_of(window).page_view
    wait(qtbot, lambda: page.navigator.shown == step and page.navigator.requested is None)
    settle(qtbot, window)
    picture(window, name)


def _files(qtbot: QtBot, demo: Demo, monkeypatch: pytest.MonkeyPatch) -> None:
    """New job (pictured), the job created (its step 1 pictured); its check (pictured), upload and step 4 (pictured)."""
    window = demo.window
    page = new_job(qtbot, demo, monkeypatch)
    picture(window, "new-job")
    create_confirmed(qtbot, window, page)
    _step(qtbot, window, "files", "step-1-files")
    review = reviewed(qtbot, window)
    picture(window, "review")
    upload(qtbot, window, review)
    _step(qtbot, window, "transcription", "step-4-transcription")
    _step(qtbot, window, "upload", "step-3-upload")


def _cloud(qtbot: QtBot, demo: Demo) -> None:
    """The start dialog (pictured), Start; the Cloud page while the worker transcribes (pictured), then its end."""
    window = demo.window
    dialog = planned_start(qtbot, window)
    dialog.resize(START_WIDTH, dialog.height())
    picture(dialog, "start")
    start(qtbot, window, dialog)
    transcribing(qtbot, demo)
    picture(window, "cloud")
    _step(qtbot, window, "transcription", "step-4-running")
    transcribed(qtbot, demo)


def _cloud_sections(qtbot: QtBot, window: MainWindow) -> None:
    """The Cloud page's sections below its navigation entry (pictured): the earlier runs, other computers' jobs, the machines."""
    for section in ("history", "others", "machines"):
        window.context.signals.open_cloud.emit(section)
        settle(qtbot, window)
        picture(window, f"cloud-{section}")


def _downloads(qtbot: QtBot, window: MainWindow) -> None:
    """The finished job at its step 5: its results (pictured) and its download (pictured)."""
    open_job(qtbot, window, FIRST_BATCH_ID)
    page = download_step(qtbot, window)
    for tab, name in ((page.transcriptions, "job"), (page.views, "download")):
        page.tabs.setCurrentWidget(tab)
        settle(qtbot, window, tab.isVisible)
        picture(window, name)
    _step(qtbot, window, "check", "step-2-check-done")


def test_the_jobs_in_the_navigation(qtbot: QtBot, tmp_path: Path) -> None:
    """Several jobs in the navigation, the open one with its five steps (only the navigation: no paths)."""
    with scenario_window(qtbot, tmp_path / "jobs", NAVIGATION_NAMES) as window:
        window.resize(*WINDOW_SIZE)
        window.context.signals.open_job.emit(scenario_batch_id(OPEN_SCENARIO))
        page = jobs_of(window).page_view
        wait(qtbot, lambda: page.model.header is not None and page.navigator.requested is None)
        settle(qtbot, window)
        picture(window.pages.navigation, "navigation")


def test_a_job(qtbot: QtBot, demo: Demo, monkeypatch: pytest.MonkeyPatch) -> None:
    """A job from the files to the download, pictured on the way."""
    started(qtbot, demo.window)
    _files(qtbot, demo, monkeypatch)
    _cloud(qtbot, demo)
    _cloud_sections(qtbot, demo.window)
    _downloads(qtbot, demo.window)
