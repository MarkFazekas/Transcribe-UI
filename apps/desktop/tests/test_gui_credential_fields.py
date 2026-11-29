"""The credential fields (plan m8 M8.7, the architect's Windows trial): examples, plain or hidden, permissions.

The endpoint, the bucket and the access key ID are shown as typed (the CLI echoes the same,
`SHOWN_CREDENTIALS`); the secret and the Runpod key are hidden behind an eye that shows them.
"""

from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit
from pytestqt.qtbot import QtBot

from support.fakes import seeded_ports
from support.gui_settings import Recorded
from transcribe_ui.api.backend import Backend
from transcribe_ui.credentials.constants import CREDENTIAL_ORDER, SHOWN_CREDENTIALS
from transcribe_ui.gui.settings.accounts import AccountsViewModel
from transcribe_ui.gui.settings.accounts_view import AccountsView
from transcribe_ui.gui.settings.credential_widgets import RevealAction
from transcribe_ui.gui.settings.hooks import AreaHooks
from transcribe_ui.i18n.credential_texts import credential_examples, scope_explanations, scope_resource
from transcribe_ui.runpod.constants import REQUIRED_SCOPES

PASSWORD = QLineEdit.EchoMode.Password
NORMAL = QLineEdit.EchoMode.Normal
# A value typed into a secret's field.
TYPED = "typed-secret-value"
# The generic hint the examples replaced.
GENERIC_HINT = "Enter the value"


@pytest.fixture
def model(tmp_path: Path) -> Iterator[AccountsViewModel]:
    """Return the accounts view-model over a seeded backend whose credentials are all missing."""
    with closing(Backend(seeded_ports(tmp_path))) as backend:
        yield AccountsViewModel(Recorded(backend), AreaHooks())


@pytest.fixture
def view(qtbot: QtBot, model: AccountsViewModel) -> AccountsView:
    """Return the accounts view over `model`, loaded."""
    shown = AccountsView(model)
    qtbot.addWidget(shown)
    model.load()
    return shown


def _reveal(edit: QLineEdit) -> RevealAction:
    actions = [action for action in edit.actions() if isinstance(action, RevealAction)]
    assert len(actions) == 1
    return actions[0]


def test_only_the_secrets_are_hidden(view: AccountsView) -> None:
    """Endpoint, bucket and access key ID in plain text; the secret and the Runpod key hidden, with the eye."""
    modes = {name: field.edit.echoMode() for name, field in view.fields.items()}
    expected = dict.fromkeys(CREDENTIAL_ORDER, PASSWORD) | dict.fromkeys(SHOWN_CREDENTIALS, NORMAL)
    assert modes == expected
    for name, field in view.fields.items():
        has_eye = any(isinstance(action, RevealAction) for action in field.edit.actions())
        assert has_eye == (name not in SHOWN_CREDENTIALS)


def test_the_eye_shows_and_hides_a_secret(view: AccountsView) -> None:
    """The eye switches the field between hidden and shown, and says what it will do."""
    hidden = [field.edit for name, field in view.fields.items() if name not in SHOWN_CREDENTIALS]
    for edit in hidden:
        eye = _reveal(edit)
        assert (edit.echoMode(), eye.text()) == (PASSWORD, "Show")
        eye.trigger()
        assert (edit.echoMode(), eye.text(), eye.button.accessibleName()) == (NORMAL, "Hide", "Hide")
        eye.trigger()
        assert edit.echoMode() == PASSWORD


def test_the_eye_is_a_reachable_button(view: AccountsView) -> None:
    """Each eye is a button reachable with Tab, named for screen readers by what it does."""
    for name, field in view.fields.items():
        if name in SHOWN_CREDENTIALS:
            continue
        button = _reveal(field.edit).button
        assert (button.focusPolicy(), button.accessibleName()) == (Qt.FocusPolicy.StrongFocus, "Show")


def test_a_cleared_secret_is_hidden_again(view: AccountsView, model: AccountsViewModel) -> None:
    """A shown secret is hidden again once its field is emptied (here: the typed value discarded)."""
    edit = view.fields["r2_secret_access_key"].edit
    eye = _reveal(edit)
    edit.setText(TYPED)
    model.type_value("r2_secret_access_key", TYPED)
    eye.trigger()
    assert edit.echoMode() == NORMAL
    model.discard_typed()
    assert (edit.text(), edit.echoMode(), eye.isChecked()) == ("", PASSWORD, False)


def test_a_secret_deleted_by_hand_is_hidden_again(view: AccountsView) -> None:
    """Deleting the text of a shown secret by hand hides the field again."""
    edit = view.fields["runpod_api_key"].edit
    eye = _reveal(edit)
    edit.setText(TYPED)
    eye.trigger()
    edit.setText("")
    assert (edit.echoMode(), eye.isChecked()) == (PASSWORD, False)


def test_empty_fields_show_examples(view: AccountsView) -> None:
    """A credential that is not set shows its own example, never the generic hint."""
    examples = credential_examples()
    placeholders = {name: field.edit.placeholderText() for name, field in view.fields.items()}
    assert placeholders == {name: examples[name] for name in CREDENTIAL_ORDER}
    assert GENERIC_HINT not in placeholders.values()


def test_the_permissions_list_every_required_scope(view: AccountsView) -> None:
    """The collapsed section lists every scope of `REQUIRED_SCOPES` with its explanation, and expands."""
    section = view.permissions
    text = section.body.text()
    assert all(scope in text for scope in REQUIRED_SCOPES)
    assert section.body.isHidden()
    section.header.click()
    assert not section.body.isHidden()


def test_every_required_scope_is_explained() -> None:
    """Each resource of `REQUIRED_SCOPES` has an explanation, and none is left over."""
    assert {scope_resource(scope) for scope in REQUIRED_SCOPES} == set(scope_explanations())
