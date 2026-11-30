"""Credential store: keyring entries, with environment variables as the fallback (architecture §3.6).

A credential comes from the keyring when it has an entry, else from its environment variable
(`ENVIRONMENT_VARIABLES`, the names of `.env`). Values never leave this module except to the
client that needs them: errors and logs name credentials and variables, never values.

Storing a credential first deletes every entry it has, so exactly one remains: Windows'
Credential Manager backend keeps a credential under the bare service name, or under
`<name>@<service>` once another credential took the bare one, and `set_password` copies the
bare entry's old value to its compound target before overwriting it, so a key stored twice
would leave a stale copy behind (one `delete_password` removes both targets of a name). The
value in use is read first and written back if the new one cannot be written.
"""

import logging
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from typing import Protocol

from keyring.errors import NoKeyringError, PasswordDeleteError
from pydantic import ConfigDict, JsonValue, SecretStr, TypeAdapter, ValidationError

from transcribe_ui.api.errors import Details, DomainError
from transcribe_ui.credentials.classes import (
    CredentialName,
    CredentialSource,
    CredentialStatus,
    KeyringState,
    R2Credentials,
    Token,
)
from transcribe_ui.credentials.constants import (
    CREDENTIAL_ORDER,
    ENVIRONMENT_VARIABLES,
    ERROR_CREDENTIALS_INVALID,
    ERROR_CREDENTIALS_MISSING,
    ERROR_KEYRING_FAILED,
    ERROR_KEYRING_UNAVAILABLE,
    KEYRING_CLEAR_ROUNDS,
    KEYRING_FAILED,
    KEYRING_SERVICE,
    R2_CREDENTIALS,
    RUNPOD_API_KEY,
)

logger = logging.getLogger(__name__)


class SecretBackend(Protocol):
    """The part of a `keyring` backend the store uses (the method names are keyring's)."""

    def get_password(self, service: str, username: str) -> str | None:  # noqa: WPS615 -- keyring's API.
        """Return the stored value, or None."""
        ...

    def set_password(self, service: str, username: str, password: str) -> None:  # noqa: WPS615 -- keyring's API.
        """Store the value."""
        ...

    def delete_password(self, service: str, username: str) -> None:
        """Delete the stored value (`PasswordDeleteError` when there is none)."""
        ...


# Keyring entries that hold a value, by credential name.
type StoredEntries = dict[CredentialName, str]
# Returns the keyring backend (production: `keyring.get_keyring`); called once, on first use.
type KeyringFactory = Callable[[], SecretBackend]


@dataclass(frozen=True)
class Found:
    """A credential and where it came from."""

    secret: SecretStr
    source: CredentialSource


@dataclass(frozen=True)
class Lookup:
    """The credentials found for a set of names, and the keyring's state while reading them."""

    keyring: KeyringState
    found: Mapping[CredentialName, Found]

    def source(self, name: CredentialName) -> CredentialSource:
        """Return where the credential came from ("missing" when nowhere)."""
        entry = self.found.get(name)
        return "missing" if entry is None else entry.source

    def runpod_key_set(self) -> bool:
        """Return whether the Runpod API key was found (looked up with it); its validity is not checked.

        A keyring that failed while reading counts as holding it, so a Runpod step reports the
        keyring's error instead of being skipped as if this computer had no key.
        """
        return RUNPOD_API_KEY in self.found or self.keyring == KEYRING_FAILED

    def r2_set(self) -> bool:
        """Return whether every R2 credential was found (looked up with them), or the keyring failed while reading."""
        found = all(name in self.found for name in R2_CREDENTIALS)
        return found or self.keyring == KEYRING_FAILED

    def statuses(self) -> tuple[CredentialStatus, ...]:
        """Return, per credential of `CREDENTIAL_ORDER`, where it is set (never the value)."""
        return tuple(_status(name, self) for name in CREDENTIAL_ORDER)

    def text(self, name: CredentialName) -> str:
        """Return the credential in plain text ("" when missing)."""
        entry = self.found.get(name)
        return "" if entry is None else entry.secret.get_secret_value()

    def require(self, names: Iterable[CredentialName]) -> None:
        """Check that every named credential was found.

        Raises:
            DomainError: `credentials_missing`, naming the credentials and their variables.
        """
        missing = [name for name in names if name not in self.found]
        if missing:
            raise _missing_error(missing, self.keyring)

    def r2(self) -> R2Credentials:
        """Return the R2 credentials of this lookup (call `require` first).

        Raises:
            DomainError: `credentials_invalid` (names, never values).
        """
        fields = {_r2_field(name): self.text(name) for name in R2_CREDENTIALS}
        try:
            return R2Credentials.model_validate(fields)
        except ValidationError as error:
            invalid: list[CredentialName] = [name for name in R2_CREDENTIALS if _names_field(error, _r2_field(name))]
        raise _invalid_error(invalid, self)

    def runpod_api_key(self) -> SecretStr:
        """Return the Runpod API key of this lookup (call `require` first).

        Raises:
            DomainError: `credentials_invalid` (names, never values).
        """
        try:
            return _token_adapter().validate_python(self.text(RUNPOD_API_KEY))
        except ValidationError:
            invalid: list[CredentialName] = [RUNPOD_API_KEY]
        raise _invalid_error(invalid, self)


def _json_list(texts: Iterable[str]) -> list[JsonValue]:
    return [str(text) for text in texts]


def _variables(names: Iterable[CredentialName]) -> list[str]:
    return [ENVIRONMENT_VARIABLES[name] for name in names]


def _missing_error(missing: list[CredentialName], keyring: KeyringState) -> DomainError:
    variables = ", ".join(_variables(missing))
    if keyring == "available":
        advice = f"Store them with store_credentials or set the environment variables {variables}."
    else:
        advice = f"The keyring cannot be used ({keyring}); set the environment variables {variables}."
    message = f"Credentials not set: {', '.join(missing)}. {advice}"
    details: Details = {
        "missing": _json_list(missing),
        "variables": _json_list(_variables(missing)),
        "keyring": keyring,
    }
    return DomainError(ERROR_CREDENTIALS_MISSING, message, details)


def _no_keyring_error(names: Iterable[CredentialName], written: list[CredentialName]) -> DomainError:
    variables = _variables(names)
    joined = ", ".join(variables)
    message = f"This system has no keyring to store credentials in. Set the environment variables {joined} instead."
    details: Details = {"stored": _json_list(written), "variables": _json_list(variables)}
    return DomainError(ERROR_KEYRING_UNAVAILABLE, message, details)


def _keyring_failed_error(reason: str, written: list[CredentialName]) -> DomainError:
    message = f"The keyring refused to store the credentials ({reason}). Unlock it and try again, or use the environment variables."
    return DomainError(ERROR_KEYRING_FAILED, message, {"stored": _json_list(written), "reason": reason})


def _given(typed: Mapping[CredentialName, str], name: CredentialName) -> Found | None:
    typed_value = typed.get(name)
    return None if typed_value is None else Found(SecretStr(typed_value), "request")


class CredentialStore:
    """Reads and writes the app's credentials; safe to use from several threads."""

    def __init__(self, keyring: KeyringFactory, environ: Mapping[str, str]) -> None:
        """Use the keyring backend `keyring` returns (on first use) and this environment."""
        self._make_keyring = keyring
        self._environ = environ
        self._lock = threading.Lock()
        # Held for a whole store and for every keyring read, never together with `_lock`. Stores
        # never interleave, and no read sees a credential between its delete and its write.
        self._write_lock = threading.Lock()
        self._backend: SecretBackend | None = None

    def lookup(
        self,
        names: Iterable[CredentialName] = CREDENTIAL_ORDER,
        given: Mapping[CredentialName, str] | None = None,
    ) -> Lookup:
        """Return the named credentials: given in the request, else the keyring entry if set, else the environment variable.

        `given` (`check_credentials` with typed values) is used for this lookup only, never stored.
        """
        typed: Mapping[CredentialName, str] = {} if given is None else given
        wanted = tuple(names)
        not_typed = tuple(name for name in wanted if name not in typed)
        keyring, stored = self._read_keyring(not_typed)
        found: dict[CredentialName, Found] = {}
        for name in wanted:
            entry = _given(typed, name) or self._found(stored, name)
            if entry is not None:
                found[name] = entry
        return Lookup(keyring, found)

    def store(self, credentials: Mapping[CredentialName, str]) -> tuple[CredentialName, ...]:
        """Write the credentials to the keyring, in order; return the names written.

        Raises:
            DomainError: `keyring_unavailable` (no backend; the message names the environment
                variables to use instead) or `keyring_failed`; the details list what was
                written before the failure.
        """
        written: list[CredentialName] = []
        try:
            self._write(credentials, written)
        except NoKeyringError as error:
            raise _no_keyring_error(credentials, written) from error
        except Exception as error:  # Keyring backends raise their own types (D-Bus, Windows API).
            reason = type(error).__name__
            logger.warning("Storing credentials in the keyring failed (%s)", reason)
            raise _keyring_failed_error(reason, written) from error
        return tuple(written)

    def r2(self, given: Mapping[CredentialName, str] | None = None) -> R2Credentials:
        """Return the R2 credentials (those `given` instead of the stored ones).

        Raises:
            DomainError: `credentials_missing` or `credentials_invalid` (names, never values).
        """
        lookup = self.lookup(R2_CREDENTIALS, given)
        lookup.require(R2_CREDENTIALS)
        return lookup.r2()

    def runpod_api_key(self, given: Mapping[CredentialName, str] | None = None) -> SecretStr:
        """Return the Runpod API key (the one `given` instead of the stored one).

        Raises:
            DomainError: `credentials_missing` or `credentials_invalid` (names, never values).
        """
        lookup = self.lookup((RUNPOD_API_KEY,), given)
        lookup.require((RUNPOD_API_KEY,))
        return lookup.runpod_api_key()

    def _found(self, stored: StoredEntries, name: CredentialName) -> Found | None:
        """Return a credential from the keyring entry if set, else from the environment variable."""
        from_keyring = stored.get(name, "")
        from_environment = self._environ.get(ENVIRONMENT_VARIABLES[name], "").strip()
        if from_keyring:
            return Found(SecretStr(from_keyring), "keyring")
        if from_environment:
            return Found(SecretStr(from_environment), "environment")
        return None

    def _keyring(self) -> SecretBackend:
        with self._lock:
            if self._backend is None:
                self._backend = self._make_keyring()
            return self._backend

    def _write(self, credentials: Mapping[CredentialName, str], written: list[CredentialName]) -> None:
        backend = self._keyring()
        with self._write_lock:
            for name, secret in credentials.items():
                _replace(backend, name, secret)
                written.append(name)

    def _read_keyring(self, names: tuple[CredentialName, ...]) -> tuple[KeyringState, StoredEntries]:
        try:
            stored = self._read_entries(names)
        except NoKeyringError:
            return "unavailable", {}
        except Exception as error:  # noqa: BLE001 -- keyring backends raise their own types (D-Bus, Windows API); any of them means the keyring failed.
            logger.warning("Reading the keyring failed (%s); using the environment", type(error).__name__)
            return "failed", {}
        return "available", stored

    def _read_entries(self, names: tuple[CredentialName, ...]) -> StoredEntries:
        backend = self._keyring()
        entries: StoredEntries = {}
        with self._write_lock:
            for name in names:
                entry = (backend.get_password(KEYRING_SERVICE, name) or "").strip()
                if entry:
                    entries[name] = entry
        return entries


def _replace(backend: SecretBackend, name: CredentialName, secret: str) -> None:
    """Store the credential as its only keyring entry; a failed write puts the old value back (best effort).

    The value in use is read first (best effort: a backend that cannot read may still write),
    then every entry is deleted and the new value written. If a delete or the write fails and the
    old value is no longer what the keyring answers, it is written again so the credential is not
    lost (when the keyring still answers the old value, writing it again would only add a
    duplicate); if that fails too, it stays unset (logged), and the store's error says what was
    written.

    Raises:
        Exception: The backend's error of a delete or the write (keyring backends raise their
            own types).
    """
    old = _current(backend, name)
    try:
        _clear(backend, name)
        backend.set_password(KEYRING_SERVICE, name, secret)
    except Exception:
        if old and _current(backend, name) != old:
            _restore(backend, name, old)
        raise


def _current(backend: SecretBackend, name: CredentialName) -> str | None:
    try:
        return backend.get_password(KEYRING_SERVICE, name)
    except Exception as error:  # noqa: BLE001 -- best effort: without it nothing can be put back, the store goes on.
        logger.warning("Reading the previous %s from the keyring failed (%s)", name, type(error).__name__)
        return None


def _restore(backend: SecretBackend, name: CredentialName, old: str) -> None:
    try:
        backend.set_password(KEYRING_SERVICE, name, old)
    except Exception as error:  # noqa: BLE001 -- best effort: the write's own error is what the store reports.
        logger.warning("Restoring the previous %s in the keyring failed (%s)", name, type(error).__name__)


def _clear(backend: SecretBackend, name: CredentialName) -> None:
    """Delete every keyring entry of the credential, so the value stored next is its only one.

    A delete with nothing left raises `PasswordDeleteError`; Secret Service deletes one duplicate
    per call, so it is repeated, at most `KEYRING_CLEAR_ROUNDS` times.
    """
    for _ in range(KEYRING_CLEAR_ROUNDS):
        try:
            backend.delete_password(KEYRING_SERVICE, name)
        except PasswordDeleteError:
            return


def _status(name: CredentialName, lookup: Lookup) -> CredentialStatus:
    environment_variable = ENVIRONMENT_VARIABLES[name]
    source = lookup.source(name)
    if source == "request":
        # Statuses come from the store alone; a lookup with typed values is never reported.
        msg = "a credential given in a request has no status"
        raise ValueError(msg)
    return CredentialStatus(name=name, environment_variable=environment_variable, source=source)


def _r2_field(name: CredentialName) -> str:
    """Return the `R2Credentials` field of an R2 credential name."""
    return name.removeprefix("r2_")


@cache
def _token_adapter() -> TypeAdapter[SecretStr]:
    """Return the validator of a single token (the Runpod API key)."""
    return TypeAdapter(Token, config=ConfigDict(hide_input_in_errors=True))


def _names_field(error: ValidationError, field: str) -> bool:
    locations = [problem["loc"] for problem in error.errors(include_input=False)]
    return any(location[:1] == (field,) for location in locations)


def _described(name: CredentialName, source: CredentialSource) -> str:
    return f"{name} (from the {source})"


def _invalid_error(invalid: list[CredentialName], lookup: Lookup) -> DomainError:
    sources = [lookup.source(name) for name in invalid]
    described = ", ".join(map(_described, invalid, sources))
    message = f"Credentials not valid: {described}. Store them again or fix the environment variables."
    return DomainError(
        ERROR_CREDENTIALS_INVALID, message, {"invalid": _json_list(invalid), "sources": _json_list(sources)}
    )
