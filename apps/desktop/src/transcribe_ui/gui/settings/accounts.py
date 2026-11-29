"""The accounts page: where each credential is set, storing new values, and the credential test (§3.6).

Qt-free. Values never leave the fields they are typed into except in the `store_credentials`
request: the view-model keeps what was typed as `SecretStr` until Save, its display data names
credentials and where they are set (never a value), and a refused save keeps what was typed.
Only the fields the user typed into are sent.

A typed Runpod key that turns out read-only (probed before Save stores it, or found by Test)
raises a question (`gui/settings/read_only_key.py`). After a Runpod key is stored, the shared
`RunpodAccess` probes it again, so the Cloud page and the cloud setup follow it.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import partial

from pydantic import JsonValue, SecretStr

from transcribe_ui.api.classes import ErrorResponse, Request, Response
from transcribe_ui.credentials.classes import (
    CheckCredentialsResponse,
    CredentialName,
    CredentialsStatusRequest,
    CredentialsStatusResponse,
    CredentialStatus,
    StoreCredentialsResponse,
)
from transcribe_ui.gui.executor import Executor
from transcribe_ui.gui.feedback import error_message, error_view
from transcribe_ui.gui.runpod_access import RunpodAccess
from transcribe_ui.gui.settings import account_texts, save_texts
from transcribe_ui.gui.settings.constants import CHECK_LOCATION, CREDENTIALS_LOCATION, OPTIONAL_CREDENTIAL
from transcribe_ui.gui.settings.hooks import AreaHooks
from transcribe_ui.gui.settings.problems import field_errors, validated
from transcribe_ui.gui.settings.read_only_key import ReadOnlyKeyCheck
from transcribe_ui.gui.viewmodel import ViewModel

# Values typed into credential fields, by credential name.
type Typed = Mapping[str, SecretStr]
# Called once a start-up step's request answered.
type Proceed = Callable[[], None]


@dataclass(frozen=True)
class AccountRow:
    """One credential as the accounts page shows it: never its value."""

    name: CredentialName
    label: str
    # Where it is set: the keyring, an environment variable, or nowhere.
    source: str
    placeholder: str
    # How to fix the value the last save refused; "" when none.
    error: str
    # Whether the user typed a new value (not saved yet).
    typed: bool


def _not_sent(typed: Typed, sent: Typed) -> dict[str, SecretStr]:
    """Return the typed values that differ from what was sent (typed while the store was in flight)."""
    return dict(filter(partial(_unsent, sent), typed.items()))


def _unsent(sent: Typed, typed: tuple[str, SecretStr]) -> bool:
    name, secret = typed
    return sent.get(name) != secret


def store_request(typed: Mapping[str, SecretStr]) -> Request | ErrorResponse:
    """Return the `store_credentials` request of the typed values, or the backend's `invalid_request` for it."""
    return _credentials_request("store_credentials", typed)


def check_request(typed: Mapping[str, SecretStr]) -> Request | ErrorResponse:
    """Return the `check_credentials` request that tries the typed values (else the stored ones), or its refusal."""
    return _credentials_request("check_credentials", typed)


def _credentials_request(action: str, typed: Mapping[str, SecretStr]) -> Request | ErrorResponse:
    document: dict[str, JsonValue] = {"action": action}
    for name, secret in typed.items():
        document[name] = secret.get_secret_value()
    return validated(document)


@dataclass
class AccountsState:
    """What the accounts page shows (never a value)."""

    status: CredentialsStatusResponse | None = None
    load_error: str = ""
    # How to fix each value the last save refused, by credential name.
    errors: dict[str, str] = field(default_factory=dict)
    checks: tuple[account_texts.CheckRow, ...] = ()
    message: str = ""
    saving: bool = False
    checking: bool = False
    # The credentials the user typed a new value for (names only; the values stay in the view-model).
    typed: frozenset[str] = frozenset()
    # Whether to ask if the typed read-only Runpod key was meant (`ReadOnlyKeyCheck`).
    read_only_question: bool = False
    # Whether a typed Runpod key is being probed before it is stored.
    probing_key: bool = False

    @property
    def busy(self) -> bool:
        """Return whether a save runs (its key probe included): the fields wait."""
        return self.saving or self.probing_key

    @property
    def can_save(self) -> bool:
        """Return whether Save applies: a value was typed and no save runs."""
        return bool(self.typed) and not self.busy

    def rows(self) -> tuple[AccountRow, ...]:
        """Return each credential's display data (empty until the status is loaded)."""
        if self.status is None:
            return ()
        return tuple(self._row(credential) for credential in self.status.credentials)

    def _row(self, credential: CredentialStatus) -> AccountRow:
        return AccountRow(
            name=credential.name,
            label=account_texts.credential_label(credential.name),
            source=account_texts.credential_source(credential),
            placeholder=account_texts.credential_placeholder(credential),
            error=self.errors.get(credential.name, ""),
            typed=credential.name in self.typed,
        )


class AccountsViewModel(ViewModel):
    """The credentials: their status, new values typed in, Save and Test."""

    def __init__(self, executor: Executor, hooks: AreaHooks, access: RunpodAccess | None = None) -> None:
        """Send through `executor`; show errors through `hooks`; `access`: the stored key's (shared with the Cloud page)."""
        super().__init__(executor)
        self._hooks = hooks
        self.shown = AccountsState()
        self._typed: dict[str, SecretStr] = {}
        # Bumped whenever what was typed changes: a test answering for older values is not shown.
        self._typed_version = 0
        drop_key = partial(self.type_value, OPTIONAL_CREDENTIAL, "")
        # The question whether a typed read-only Runpod key was meant (the view answers it).
        self.key_check = ReadOnlyKeyCheck(executor, self.shown, self.changed, drop_key, access)
        # What the stored key may do (probed again after a Runpod key is stored).
        self.access = self.key_check.access

    def load(self, proceed: Proceed | None = None) -> None:
        """Read where each credential is set (`credentials_status`); `proceed` is called when answered."""
        request = CredentialsStatusRequest(action="credentials_status")
        self.executor.submit(request, partial(self._loaded, proceed))

    def type_value(self, name: str, typed: str) -> None:
        """Take what the user typed into a credential's field (empty: leave the stored value)."""
        if typed:
            self._typed[name] = SecretStr(typed)
        else:
            self._typed.pop(name, None)
        self.shown.errors.pop(name, None)
        self.shown.typed = frozenset(self._typed)
        self.shown.message = ""
        # A test's results were of the values before this change.
        self.shown.checks = ()
        if name == OPTIONAL_CREDENTIAL:
            self.key_check.drop()
        self._typed_version += 1
        self.changed()

    def save(self, on_stored: Proceed | None = None, *, version: int | None = None) -> None:
        """Store the typed values (`store_credentials`, only those); a refused save keeps them.

        A typed Runpod key is probed first; a read-only one is stored only once kept
        (`key_check`), which saves again with the `version` of what was typed: changed meanwhile,
        nothing is stored (Save again stores the new values). `on_stored` is called once a
        successful store's new status is read (the wizard moves on).
        """
        if version not in {None, self._typed_version}:
            self.changed()
            return
        if not self.shown.can_save:
            return
        request = store_request(self._typed)
        if isinstance(request, ErrorResponse):
            errors = field_errors(request, CREDENTIALS_LOCATION, account_texts.credential_hint)
            self.shown.errors = errors or {}
            self.shown.message = save_texts.save_problem_message()
            self.changed()
            return
        key = self._typed.get(OPTIONAL_CREDENTIAL)
        save_again = partial(self.save, on_stored, version=self._typed_version)
        if self.key_check.before_store(key, save_again):
            return
        self.shown.saving = True
        self.shown.message = save_texts.saving_message()
        self.changed()
        sent = dict(self._typed)
        self.executor.submit(request, partial(self._stored, sent, on_stored))

    def test(self) -> None:
        """Try the credentials against R2 and Runpod (`check_credentials`; up to about half a minute).

        What is typed and not saved is tried instead of the stored values (nothing is stored);
        a value the request's validator refuses is marked as a refused save would be.
        """
        if self.shown.checking or self.shown.probing_key:
            return
        request = check_request(self._typed)
        if isinstance(request, ErrorResponse):
            errors = field_errors(request, CHECK_LOCATION, account_texts.credential_hint)
            self.shown.errors = errors or {}
            self.shown.message = save_texts.test_problem_message()
            self.changed()
            return
        self.shown.checking = True
        self.shown.checks = ()
        self.changed()
        self.executor.submit(request, partial(self._checked, self._typed_version))

    def discard_typed(self) -> None:
        """Forget what was typed and not stored (its fields are emptied: no value outlives its field)."""
        self._typed = {}
        self._typed_version += 1
        self.key_check.drop()
        self.shown.typed = frozenset()
        self.shown.errors = {}
        self.shown.message = ""
        self.shown.checks = ()
        self.changed()

    def _loaded(self, proceed: Proceed | None, response: Response) -> None:
        if isinstance(response, CredentialsStatusResponse):
            self.shown.status = response
            self.shown.load_error = ""
        elif isinstance(response, ErrorResponse):
            self.shown.load_error = error_message(response.error)
        self.changed()
        if proceed is not None:
            proceed()

    def _stored(self, sent: Typed, on_stored: Proceed | None, response: Response) -> None:
        self.shown.message = ""
        if isinstance(response, StoreCredentialsResponse):
            # Only what was sent is stored now; a value typed meanwhile stays typed.
            self._typed = _not_sent(self._typed, sent)
            self.shown.typed = frozenset(self._typed)
            self.shown.errors = {}
            self.shown.message = self.key_check.saved_message()
            if OPTIONAL_CREDENTIAL in sent:
                # The Cloud page and the cloud setup follow the new key: not known until probed.
                self.access.recheck()
            # Still saving until the new status is read: the wizard moves on only then, once.
            self.load(partial(self._reloaded, on_stored))
            self.changed()
            return
        self.shown.saving = False
        # A refused store: no warning of its key's probe may reach a later store's message.
        self.key_check.drop()
        self.changed()
        if isinstance(response, ErrorResponse):
            self._hooks.on_error(error_view(response))

    def _reloaded(self, on_stored: Proceed | None) -> None:
        self.shown.saving = False
        self.changed()
        if on_stored is not None:
            on_stored()

    def _checked(self, version: int, response: Response) -> None:
        self.shown.checking = False
        if version != self._typed_version:
            # The values changed while it ran: its results are not of what the fields hold now.
            self.changed()
            return
        if isinstance(response, CheckCredentialsResponse):
            self.shown.checks = tuple(map(account_texts.check_row, response.checks))
            self.key_check.after_test(self._typed.get(OPTIONAL_CREDENTIAL), response)
        self.changed()
        if isinstance(response, ErrorResponse):
            self._hooks.on_error(error_view(response))
