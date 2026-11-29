"""Watch-only mode in the window with a run and a left-over machine (plan m8 M8.10; architecture §3.6).

A computer with a read-only Runpod key follows the run and lists the machines, but Stop and the
machines' stops are disabled with the reason, and the machines' note never asks to stop one.
Storing a key with write permission in Settings enables them again once its probe answers.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

from support.cloud import RecordingRunner
from support.gated import wait_for
from support.gui import window_over
from support.launch import launch_run, set_up_cloud
from support.runpod import READ_ONLY_SCOPES
from support.runpod_api import FAKE_API_KEY
from support.runs import OTHER_RUN_ID, RunsWorld, app_pod_name, seed_ready
from transcribe_ui.gui.cloud.view import CloudPage
from transcribe_ui.gui.constants import PAGE_CLOUD, PAGE_SETTINGS
from transcribe_ui.gui.settings.view import SettingsPage
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.i18n.credential_texts import write_permission_hint

pytestmark = pytest.mark.usefixtures("no_credential_logs")

RUNPOD_KEY = "runpod_api_key"


@pytest.fixture
def watching(qtbot: QtBot, runs_world: RunsWorld, tmp_path: Path) -> Iterator[MainWindow]:
    """Return the window, started up, over a running run and another run's machine, with a read-only key."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    launch_run(runs_world)
    runs_world.cloud.api.pods.add(app_pod_name(OTHER_RUN_ID, runs_world.now()))
    runs_world.cloud.api.settings.scopes = READ_ONLY_SCOPES
    created = window_over(qtbot, RecordingRunner(runs_world.leg.backend), tmp_path)
    done: list[bool] = []
    created.context.hooks.run(lambda: done.append(True))
    wait_for(qtbot, lambda: bool(done) and not created.busy() and created.context.runpod_access.read_only)
    yield created
    wait_for(qtbot, lambda: not created.busy())


def _cloud_page(window: MainWindow) -> CloudPage:
    page = window.pages.page(PAGE_CLOUD)
    assert isinstance(page, CloudPage)
    return page


def test_stops_are_disabled_with_the_reason(watching: MainWindow) -> None:
    """Stop and the machine's Terminate are disabled with the hint; the note says who can stop the machine."""
    page = _cloud_page(watching)
    stop = page.run_panel.buttons.stop_button
    hint = write_permission_hint()
    assert (stop.isHidden(), stop.isEnabled(), stop.toolTip()) == (False, False, hint)
    machines = page.machines
    stops = list(machines.stop_buttons.values())
    assert stops
    assert all((button.isEnabled(), button.toolTip()) == (False, hint) for button in stops)
    note = machines.state.text()
    assert "write permission can stop it" in note
    assert "stop it, so" not in note


def test_a_writing_key_enables_the_stops(qtbot: QtBot, runs_world: RunsWorld, watching: MainWindow) -> None:
    """A key with write permission stored in Settings: once its probe answers, Stop is enabled again."""
    runs_world.cloud.api.settings.scopes = None
    settings = watching.pages.page(PAGE_SETTINGS)
    assert isinstance(settings, SettingsPage)
    watching.pages.show_page(PAGE_SETTINGS)
    accounts = settings.accounts
    QTest.keyClicks(accounts.fields[RUNPOD_KEY].edit, FAKE_API_KEY)
    accounts.controls.save_button.click()
    access = watching.context.runpod_access
    wait_for(qtbot, lambda: access.access == "full" and not watching.busy())
    stop = _cloud_page(watching).run_panel.buttons.stop_button
    assert (stop.isEnabled(), stop.toolTip()) == (True, "")
