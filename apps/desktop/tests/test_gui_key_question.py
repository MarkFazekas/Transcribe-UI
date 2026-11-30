"""The probe of a typed Runpod key, its question, and the shared key access (plan m8 M8.10; architecture §3.6).

The view-models send through a `Deferred` executor, so a test acts while a probe is in flight: a
probe whose key changed, or whose typed values were discarded ("Set up later"), is dropped and
stores nothing; a newer probe of the stored key replaces an older one, and a key stored after a
read-only one is not known until its own probe answers (a failed probe enables everything again,
the backend refusing a write itself). The question dialog: Enter another key is the default (Esc
too) and empties and focuses the field; Keep read-only key then Save stores the key; a question
that arrives while the section is hidden is asked when it is shown, and one no longer asked closes
without an answer. A key Runpod rejects is stored as typed, and the message of a store that wrote
that key says so (also when its field changed meanwhile, and for every key rejected, until a Test
accepts the key), never that of another store (after a refused or a skipped one). The destructive
button is red only where its face is painted.
"""

from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

from support.gui_settings import Deferred, Heard, Recorded
from support.runpod import READ_ONLY_SCOPES, Cloud, key_cloud
from support.runpod_api import FAKE_API_KEY, Failure, FakeSettings
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.classes import ErrorBody, ErrorResponse
from transcribe_ui.credentials.classes import CheckCredentialsResponse, ServiceCheck, StoreCredentialsRequest
from transcribe_ui.gui.accent import DestructiveButton, destructive_palette
from transcribe_ui.gui.constants import DESTRUCTIVE_FACE, DESTRUCTIVE_TEXT
from transcribe_ui.gui.runpod_access import RunpodAccess
from transcribe_ui.gui.settings.accounts import AccountsViewModel
from transcribe_ui.gui.settings.accounts_view import AccountsView
from transcribe_ui.gui.settings.key_question import ReadOnlyQuestion

pytestmark = pytest.mark.usefixtures("no_credential_logs")

RUNPOD_KEY = "runpod_api_key"
BUCKET = "r2_bucket"
OTHER_BUCKET = "another-bucket"
PROBE = "check_runpod_key"
STORE = "store_credentials"
STATUS = "credentials_status"
CHECK = "check_credentials"
# A key the fake API does not accept (401).
WRONG_KEY = "rpa_WRONGKEY0123456789"
# Another key the fake API does not accept.
OTHER_WRONG_KEY = "rpa_OTHERWRONGKEY0123456789"
SERVICE_UNAVAILABLE = 503
# How the message of a store starts when Runpod rejected the key stored.
REJECTED_MESSAGE = "Saved. Runpod rejected the Runpod API key"


def _backend(cloud: Cloud, root: Path) -> Iterator[Backend]:
    with closing(Backend(cloud.ports(root))) as created:
        yield created


@pytest.fixture
def read_only_backend(tmp_path: Path) -> Iterator[Backend]:
    """Return a backend whose fake account has a read-only key and nothing stored on this computer."""
    yield from _backend(key_cloud(read_only=True), tmp_path)


def _deferred_accounts(backend: Backend) -> tuple[AccountsViewModel, Deferred]:
    deferred = Deferred(backend)
    return AccountsViewModel(deferred, Heard().hooks()), deferred


def _stores(executor: Recorded) -> list[StoreCredentialsRequest]:
    return [request for request in executor.sent if isinstance(request, StoreCredentialsRequest)]


def test_a_probe_of_a_changed_key_is_dropped(read_only_backend: Backend) -> None:
    """The key is retyped while its probe runs: the answer is dropped, nothing is asked or stored."""
    accounts, deferred = _deferred_accounts(read_only_backend)
    accounts.type_value(RUNPOD_KEY, FAKE_API_KEY)
    accounts.save()
    assert (deferred.actions(), accounts.shown.probing_key) == ([PROBE], True)
    accounts.type_value(RUNPOD_KEY, WRONG_KEY)
    deferred.answer(PROBE)
    shown = accounts.shown
    assert (shown.read_only_question, shown.probing_key, deferred.actions()) == (False, False, [])


def test_a_probe_after_discarding_stores_nothing(read_only_backend: Backend) -> None:
    """What was typed is discarded ("Set up later") while the probe runs: its answer is dropped."""
    accounts, deferred = _deferred_accounts(read_only_backend)
    accounts.type_value(BUCKET, OTHER_BUCKET)
    accounts.type_value(RUNPOD_KEY, FAKE_API_KEY)
    accounts.save()
    accounts.discard_typed()
    deferred.answer(PROBE)
    assert (accounts.shown.read_only_question, deferred.actions(), accounts.shown.typed) == (False, [], frozenset())


def test_test_waits_for_the_probe(read_only_backend: Backend) -> None:
    """Test is not sent while a typed key is probed before its store."""
    accounts, deferred = _deferred_accounts(read_only_backend)
    accounts.type_value(RUNPOD_KEY, FAKE_API_KEY)
    accounts.save()
    accounts.test()
    assert deferred.actions() == [PROBE]


def test_a_newer_probe_replaces_the_older(tmp_path: Path) -> None:
    """The start-up probe answers after a store's probe was sent: its answer is dropped, the newer one counts."""
    for backend in _backend(Cloud(settings=FakeSettings(scopes=READ_ONLY_SCOPES)), tmp_path):
        deferred = Deferred(backend)
        access = RunpodAccess(deferred)
        access.check()
        access.recheck()
        deferred.answer(PROBE)
        # Answered, the older probe would have said read-only.
        assert access.access is None
        deferred.answer(PROBE)
        assert access.access == "read_only"


def test_a_failed_probe_after_a_store_enables_all(tmp_path: Path) -> None:
    """A read-only key was known; a new key is stored and its probe fails: unknown, so nothing stays disabled."""
    cloud = Cloud(settings=FakeSettings(scopes=READ_ONLY_SCOPES))
    for backend in _backend(cloud, tmp_path):
        access = RunpodAccess(Recorded(backend))
        access.check()
        assert access.read_only
        unavailable = Failure(status=SERVICE_UNAVAILABLE)
        cloud.api.fail("GET", "/v2/pods", unavailable, unavailable)
        access.recheck()
        assert (access.access, access.read_only) == (None, False)


def test_a_rejected_key_is_stored_with_a_warning(tmp_path: Path) -> None:
    """Runpod rejects the typed key: it is stored as typed, and the message says Runpod rejected it."""
    for backend in _backend(key_cloud(read_only=False), tmp_path):
        executor = Recorded(backend)
        accounts = AccountsViewModel(executor, Heard().hooks())
        accounts.type_value(RUNPOD_KEY, WRONG_KEY)
        accounts.save()
        assert [request.given() for request in _stores(executor)] == [{RUNPOD_KEY: WRONG_KEY}]
        assert accounts.shown.message.startswith(REJECTED_MESSAGE)


def _typed_view(qtbot: QtBot, accounts: AccountsViewModel) -> AccountsView:
    accounts.load()
    view = AccountsView(accounts)
    qtbot.addWidget(view)
    view.show()
    qtbot.waitExposed(view)
    QTest.keyClicks(view.fields[RUNPOD_KEY].edit, FAKE_API_KEY)
    return view


def test_the_question_defaults_to_another_key(qtbot: QtBot, read_only_backend: Backend) -> None:
    """Enter another key is the default with the focus; Esc answers it: the field is emptied and focused."""
    executor = Recorded(read_only_backend)
    accounts = AccountsViewModel(executor, Heard().hooks())
    view = _typed_view(qtbot, accounts)
    view.controls.save_button.click()
    question = view.question
    assert isinstance(question, ReadOnlyQuestion)
    assert (question.other_button.isDefault(), question.keep_button.isDefault()) == (True, False)
    assert question.focusWidget() is question.other_button
    QTest.keyClick(question, Qt.Key.Key_Escape)
    field = view.fields[RUNPOD_KEY].edit
    assert view.focusWidget() is field
    assert (field.text(), accounts.shown.typed, _stores(executor), view.question) == ("", frozenset(), [], None)


def test_keep_then_save_stores_the_key(qtbot: QtBot, read_only_backend: Backend) -> None:
    """Keep read-only key goes on with the Save: the key is stored and the field emptied."""
    executor = Recorded(read_only_backend)
    accounts = AccountsViewModel(executor, Heard().hooks())
    view = _typed_view(qtbot, accounts)
    view.controls.save_button.click()
    question = view.question
    assert isinstance(question, ReadOnlyQuestion)
    question.keep_button.click()
    assert [request.given() for request in _stores(executor)] == [{RUNPOD_KEY: FAKE_API_KEY}]
    assert (view.fields[RUNPOD_KEY].edit.text(), accounts.shown.message) == ("", "Saved.")


def test_a_question_waits_for_the_hidden_section(qtbot: QtBot, read_only_backend: Backend) -> None:
    """The probe answers while the section is hidden: the question is asked once it is shown."""
    accounts, deferred = _deferred_accounts(read_only_backend)
    view = AccountsView(accounts)
    qtbot.addWidget(view)
    accounts.type_value(RUNPOD_KEY, FAKE_API_KEY)
    accounts.save()
    deferred.answer(PROBE)
    assert (accounts.shown.read_only_question, view.question) == (True, None)
    view.show()
    assert isinstance(view.question, ReadOnlyQuestion)


def _high_contrast() -> bool:
    return True


def _normal_contrast() -> bool:
    return False


def test_the_destructive_face(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Red with white text when enabled; native when disabled, in high contrast, or where the style ignores the face."""
    button = DestructiveButton("Delete")
    qtbot.addWidget(button)
    palette = destructive_palette(button)
    assert palette is not None
    face = palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.Button)
    text = palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.ButtonText)
    assert (face, text) == (QColor(DESTRUCTIVE_FACE), QColor(DESTRUCTIVE_TEXT))
    button.setEnabled(False)
    assert destructive_palette(button) is None
    button.setEnabled(True)
    monkeypatch.setattr("transcribe_ui.gui.accent.high_contrast", _high_contrast)
    assert destructive_palette(button) is None
    monkeypatch.setattr("transcribe_ui.gui.accent.high_contrast", _normal_contrast)
    monkeypatch.setattr("transcribe_ui.gui.constants.NATIVE_FACE_STYLES", frozenset((button.style().name(),)))
    assert destructive_palette(button) is None


def _rejected_key_saving(accounts: AccountsViewModel, deferred: Deferred) -> None:
    """Type a bucket and a key Runpod rejects, Save, and let the probe answer: the store is on its way."""
    accounts.type_value(BUCKET, OTHER_BUCKET)
    accounts.type_value(RUNPOD_KEY, WRONG_KEY)
    accounts.save()
    deferred.answer(PROBE)
    assert deferred.actions() == [STORE]


def test_the_warning_follows_the_stored_key(tmp_path: Path) -> None:
    """The rejected key's store answers after its field changed (not reachable in the GUI, which waits): it still warns."""
    for backend in _backend(key_cloud(read_only=False), tmp_path):
        accounts, deferred = _deferred_accounts(backend)
        _rejected_key_saving(accounts, deferred)
        accounts.type_value(RUNPOD_KEY, "")
        deferred.answer(STORE)
        assert accounts.shown.message.startswith(REJECTED_MESSAGE)


def _stored_in_turn(accounts: AccountsViewModel, deferred: Deferred, keys: tuple[str, ...]) -> list[tuple[str, bool]]:
    """Type each key, Save and answer everything sent; return each store's first action answered and whether it warns."""
    stores = []
    for key in keys:
        accounts.type_value(RUNPOD_KEY, key)
        accounts.save()
        first = deferred.answer()
        while deferred.actions():
            deferred.answer()
        stores.append((first, accounts.shown.message.startswith(REJECTED_MESSAGE)))
    return stores


def test_every_rejected_key_is_named_when_stored(tmp_path: Path) -> None:
    """Two keys Runpod rejects, stored in turn; the first stored again (cleared: not probed again) still warns."""
    keys = (WRONG_KEY, OTHER_WRONG_KEY, WRONG_KEY)
    for backend in _backend(key_cloud(read_only=False), tmp_path):
        stores = _stored_in_turn(*_deferred_accounts(backend), keys)
        assert stores == [(PROBE, True), (PROBE, True), (STORE, True)]


def _answer_test_accepted(deferred: Deferred) -> None:
    """Answer the held Test with Runpod accepting the typed key (the account let the key in meanwhile)."""
    request, on_done = deferred.held.pop(deferred.actions().index(CHECK))
    accepted = ServiceCheck(service="runpod", outcome="ok", code="runpod_ok", message="Accepted.")
    on_done(CheckCredentialsResponse(action=request.action, checks=(accepted,)))


def test_a_key_accepted_by_a_test_is_no_longer_named(tmp_path: Path) -> None:
    """A rejected key stored, then typed again and accepted by Test: its next store does not warn."""
    for backend in _backend(key_cloud(read_only=False), tmp_path):
        deferred = Deferred(backend)
        accounts = AccountsViewModel(deferred, Heard().hooks())
        assert _stored_in_turn(accounts, deferred, (WRONG_KEY,)) == [(PROBE, True)]
        accounts.type_value(RUNPOD_KEY, WRONG_KEY)
        accounts.test()
        _answer_test_accepted(deferred)
        assert _stored_in_turn(accounts, deferred, (WRONG_KEY,)) == [(STORE, False)]


def _refuse(deferred: Deferred, action: str) -> None:
    """Answer the held request of `action` with a refusal (the keyring refused the store)."""
    request, on_done = deferred.held.pop(deferred.actions().index(action))
    on_done(ErrorResponse(action=request.action, error=ErrorBody(code="keyring_failed", message="Refused.")))


def test_a_refused_store_leaves_no_warning(tmp_path: Path) -> None:
    """The rejected key's store is refused; the key is cleared and Save stores the bucket: no warning."""
    for backend in _backend(key_cloud(read_only=False), tmp_path):
        accounts, deferred = _deferred_accounts(backend)
        _rejected_key_saving(accounts, deferred)
        _refuse(deferred, STORE)
        accounts.type_value(RUNPOD_KEY, "")
        accounts.save()
        deferred.answer(STORE)
        assert accounts.shown.message == "Saved."


def test_a_skipped_store_leaves_no_warning(tmp_path: Path) -> None:
    """A bucket typed while the rejected key's probe runs skips that store; the key cleared, Save warns of nothing."""
    for backend in _backend(key_cloud(read_only=False), tmp_path):
        accounts, deferred = _deferred_accounts(backend)
        accounts.type_value(RUNPOD_KEY, WRONG_KEY)
        accounts.save()
        accounts.type_value(BUCKET, OTHER_BUCKET)
        deferred.answer(PROBE)
        assert deferred.actions() == []
        accounts.type_value(RUNPOD_KEY, "")
        accounts.save()
        deferred.answer(STORE)
        assert accounts.shown.message == "Saved."


def _open_question(view: AccountsView) -> ReadOnlyQuestion | None:
    """Return the view's open question (read again, past any narrowing)."""
    return view.question


def test_a_question_no_longer_asked_is_closed(qtbot: QtBot, read_only_backend: Backend) -> None:
    """The view-model drops the question: its dialog closes without answering (the typed key stays)."""
    executor = Recorded(read_only_backend)
    accounts = AccountsViewModel(executor, Heard().hooks())
    view = _typed_view(qtbot, accounts)
    view.controls.save_button.click()
    question = view.question
    assert isinstance(question, ReadOnlyQuestion)
    accounts.key_check.drop()
    accounts.changed()
    # Closed, deleted only later (`deleteLater`).
    assert (question.isVisible(), _open_question(view), accounts.shown.read_only_question) == (False, None, False)
    # Neither answer ran: the typed key stays (no Enter another key), and Save asks again (no Keep).
    assert (RUNPOD_KEY in accounts.shown.typed, _stores(executor)) == (True, [])
    view.controls.save_button.click()
    assert (isinstance(view.question, ReadOnlyQuestion), _stores(executor)) == (True, [])
