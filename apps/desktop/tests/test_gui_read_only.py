"""Watch-only mode and the backup volume's delete in the GUI (plan m8 M8.10; architecture §3.6, §3.7).

A typed read-only Runpod key is asked about once (Keep read-only key stores it, Enter another key
stores nothing); a stored read-only key disables Start, Stop, Set up and the delete with one
explanation, while the cloud's state stays visible. Delete backup volume asks with a red Delete
button (Cancel the default) and checks the setup again afterwards. The view-models run on the
backend over the fake Runpod API; the window tests run offscreen.
"""

from collections.abc import Callable, Iterator
from contextlib import ExitStack, closing
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

from support.cloud import RecordingRunner
from support.gated import wait_for
from support.gui import window_over
from support.gui_settings import Heard, Recorded
from support.runpod import NO_CREDENTIALS, READ_ONLY_SCOPES, TEST_R2, Cloud
from support.runpod_api import FAKE_API_KEY, FakeSettings
from support.runs import RunsWorld
from transcribe_ui.api.backend import Backend
from transcribe_ui.credentials.classes import CredentialName, StoreCredentialsRequest
from transcribe_ui.gui.activity import Activity
from transcribe_ui.gui.cloud.sections import KeyBanner
from transcribe_ui.gui.cloud.view import CloudPage
from transcribe_ui.gui.constants import PAGE_CLOUD, PAGE_SETTINGS
from transcribe_ui.gui.dialogs import DestructiveConfirmation
from transcribe_ui.gui.feedback import ConfirmationView
from transcribe_ui.gui.settings.accounts import AccountsViewModel
from transcribe_ui.gui.settings.cloud_setup import CloudSetupViewModel
from transcribe_ui.gui.settings.cloud_view import CloudSetupView
from transcribe_ui.gui.settings.view import SettingsPage
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.i18n.credential_texts import read_only_text, write_permission_hint
from transcribe_ui.runpod.constants import GLOBAL_VOLUME_NAME

pytestmark = pytest.mark.usefixtures("no_credential_logs")

RUNPOD_KEY = "runpod_api_key"
BUCKET = "r2_bucket"
OTHER_BUCKET = "another-bucket"
STORE = "store_credentials"
PROBE = "check_runpod_key"


@dataclass
class Asked:
    """The delete questions the page would show, and their confirmations."""

    questions: list[ConfirmationView] = field(default_factory=list)
    confirms: list[Callable[[], None]] = field(default_factory=list)

    def __call__(self, question: ConfirmationView, on_confirm: Callable[[], None]) -> None:
        """Keep the question and what confirms it."""
        self.questions.append(question)
        self.confirms.append(on_confirm)


@dataclass(frozen=True)
class Area:
    """The accounts and cloud setup view-models over a backend on the fake Runpod API."""

    executor: Recorded
    accounts: AccountsViewModel
    cloud: CloudSetupViewModel
    api: Cloud


@dataclass
class Areas:
    """Builds the area of a test over a cloud (one per test); its backend closes with the stack."""

    root: Path
    stack: ExitStack

    def __call__(self, cloud: Cloud) -> Area:
        """Return the accounts and cloud setup view-models over a new backend on `cloud`."""
        ports = cloud.ports(self.root)
        backend = self.stack.enter_context(closing(Backend(ports)))
        executor = Recorded(backend)
        accounts = AccountsViewModel(executor, Heard().hooks())
        accounts.load()
        cloud_model = CloudSetupViewModel(executor, Activity(executor), accounts)
        return Area(executor, accounts, cloud_model, cloud)


@pytest.fixture
def make_area(tmp_path: Path) -> Iterator[Areas]:
    """Return a factory of areas over a cloud; their backends are closed afterwards."""
    with ExitStack() as stack:
        yield Areas(tmp_path, stack)


def _read_only_cloud() -> Cloud:
    """Return an account whose key is read-only; nothing is stored on this computer yet."""
    return Cloud(credentials=NO_CREDENTIALS, settings=FakeSettings(scopes=READ_ONLY_SCOPES))


def _stores(area: Area) -> list[dict[CredentialName, str]]:
    return [request.given() for request in area.executor.sent if isinstance(request, StoreCredentialsRequest)]


def test_save_asks_about_a_read_only_key(make_area: Areas) -> None:
    """Save probes the typed key first; a read-only one is stored only after Keep read-only key."""
    area = make_area(_read_only_cloud())
    accounts = area.accounts
    accounts.type_value(RUNPOD_KEY, FAKE_API_KEY)
    accounts.save()
    assert (accounts.shown.read_only_question, _stores(area)) == (True, [])
    accounts.key_check.keep()
    assert (accounts.shown.read_only_question, _stores(area)) == (False, [{RUNPOD_KEY: FAKE_API_KEY}])
    # The shared access follows the stored key: watch-only mode from now on.
    assert (accounts.shown.message, accounts.access.read_only) == ("Saved.", True)


def test_enter_another_key_stores_nothing(make_area: Areas) -> None:
    """Enter another key drops the typed key and stores nothing, not even the other typed values."""
    area = make_area(_read_only_cloud())
    accounts = area.accounts
    accounts.type_value(BUCKET, OTHER_BUCKET)
    accounts.type_value(RUNPOD_KEY, FAKE_API_KEY)
    accounts.save()
    accounts.key_check.enter_another()
    shown = accounts.shown
    assert (shown.read_only_question, shown.typed, _stores(area)) == (False, frozenset((BUCKET,)), [])


def test_a_kept_key_is_asked_about_once(make_area: Areas) -> None:
    """Test finds the typed key read-only and asks; once kept, Save stores it without a probe or a question."""
    area = make_area(_read_only_cloud())
    accounts = area.accounts
    accounts.type_value(RUNPOD_KEY, FAKE_API_KEY)
    accounts.test()
    runpod = [check for check in accounts.shown.checks if check.service == "Runpod"]
    assert ([check.outcome_label for check in runpod], accounts.shown.read_only_question) == (
        ["Read-only key"],
        True,
    )
    assert runpod[0].text.startswith("Status only:")
    accounts.key_check.keep()
    sent_before = len(area.executor.sent)
    accounts.save()
    assert area.executor.actions()[sent_before] == STORE
    assert (accounts.shown.read_only_question, _stores(area)) == (False, [{RUNPOD_KEY: FAKE_API_KEY}])


def test_a_writing_key_is_stored_after_its_probe(make_area: Areas) -> None:
    """A key with write permission is probed and stored without a question."""
    area = make_area(Cloud(credentials=NO_CREDENTIALS))
    accounts = area.accounts
    accounts.type_value(RUNPOD_KEY, FAKE_API_KEY)
    accounts.save()
    assert area.executor.actions()[-4:] == [PROBE, STORE, PROBE, "credentials_status"]
    assert (accounts.shown.read_only_question, accounts.access.access) == (False, "full")


def _set_up_cloud(*, seed_volume: bool) -> Cloud:
    cloud = Cloud(credentials={**TEST_R2, RUNPOD_KEY: FAKE_API_KEY})
    if seed_volume:
        cloud.api.volumes.add(GLOBAL_VOLUME_NAME)
    return cloud


def test_delete_asks_then_checks_again(make_area: Areas) -> None:
    """The backend's question is asked; confirmed, the volume goes and the setup shows it missing."""
    area = make_area(_set_up_cloud(seed_volume=True))
    asked = Asked()
    volume = area.cloud.volume
    volume.ask = asked
    volume.start()
    volumes = area.api.api.volumes
    assert (len(asked.questions), volumes.records != {}) == (1, True)
    question = asked.questions[0].confirmations[0]
    assert "lost for good" in question.message
    asked.confirms[0]()
    states = {found.kind: found.state for found in area.cloud.rows()}
    assert (volumes.records, states["Backup volume"]) == ({}, "Missing")
    assert area.cloud.message == "The backup volume was deleted. Run Set up before the next transcription."


def test_without_a_volume_nothing_is_asked(make_area: Areas) -> None:
    """No backup volume: the page says so, and nothing is asked."""
    area = make_area(_set_up_cloud(seed_volume=False))
    asked = Asked()
    area.cloud.volume.ask = asked
    area.cloud.volume.start()
    assert (asked.questions, area.cloud.message) == ([], "There is no backup volume to delete.")


def _open_question(view: CloudSetupView) -> DestructiveConfirmation:
    view.controls.delete_button.click()
    dialog = view.delete_dialog
    assert isinstance(dialog, DestructiveConfirmation)
    return dialog


def test_the_delete_dialog_defaults_to_cancel(qtbot: QtBot, make_area: Areas) -> None:
    """The red Delete is never the default: Esc keeps the volume; a click on the red button deletes it."""
    area = make_area(_set_up_cloud(seed_volume=True))
    view = CloudSetupView(area.cloud, lambda _error: None, volume_delete=True)
    qtbot.addWidget(view)
    view.show()
    dialog = _open_question(view)
    cancel = dialog.cancel_button
    assert cancel is not None
    assert (cancel.isDefault(), dialog.action_button.isDefault(), dialog.action_button.autoDefault()) == (
        True,
        False,
        False,
    )
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    volumes = area.api.api.volumes
    assert (volumes.records != {}, view.delete_dialog) == (True, None)
    _open_question(view).action_button.click()
    assert (volumes.records, view.delete_dialog) == ({}, None)


@pytest.fixture
def read_only_window(qtbot: QtBot, runs_world: RunsWorld, tmp_path: Path) -> Iterator[MainWindow]:
    """Return the window over an installation whose stored key is read-only, started up."""
    runs_world.cloud.api.settings.scopes = READ_ONLY_SCOPES
    created = window_over(qtbot, RecordingRunner(runs_world.leg.backend), tmp_path)
    done: list[bool] = []
    created.context.hooks.run(lambda: done.append(True))
    wait_for(qtbot, lambda: bool(done) and not created.busy() and created.context.runpod_access.read_only)
    yield created
    wait_for(qtbot, lambda: not created.busy())


def test_watch_only_cloud_page(read_only_window: MainWindow) -> None:
    """Start is disabled with the reason; the machines can still be checked; the banner says what the key allows."""
    page = read_only_window.pages.page(PAGE_CLOUD)
    assert isinstance(page, CloudPage)
    start = page.run_panel.buttons.start_button
    banner = page.findChild(KeyBanner)
    assert isinstance(banner, KeyBanner)
    hint = write_permission_hint()
    assert (start.isEnabled(), start.toolTip(), page.machines.check_button.isEnabled()) == (False, hint, True)
    assert (banner.isHidden(), banner.message.text()) == (False, read_only_text())


def test_watch_only_cloud_setup(read_only_window: MainWindow) -> None:
    """Set up and the delete are disabled with one line saying why; Check still works."""
    page = read_only_window.pages.page(PAGE_SETTINGS)
    assert isinstance(page, SettingsPage)
    controls = page.cloud_setup.controls
    shown = (
        controls.setup_button.isEnabled(),
        controls.delete_button.isEnabled(),
        controls.setup_button.toolTip(),
        controls.read_only_label.isHidden(),
        controls.check_button.isEnabled(),
    )
    assert shown == (False, False, write_permission_hint(), False, True)
