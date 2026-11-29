"""One keyring entry per credential, also on Windows' Credential Manager (architecture §3.6).

keyring's Windows backend keeps a credential under the bare service name, or under
`<name>@<service>` once another credential took the bare target, and copies the bare entry's
old value to that compound target before overwriting it. On the architect's Windows machine
this left two Runpod keys of the app: the current one under `transcribe-ui` and a stale one
under `runpod_api_key@transcribe-ui`. Storing a credential now deletes all of its entries first.
"""

from collections.abc import Mapping
from types import MappingProxyType

from support.credentials import WinVaultKeyring
from transcribe_ui.credentials.classes import CredentialName
from transcribe_ui.credentials.constants import CREDENTIAL_ORDER, KEYRING_SERVICE, RUNPOD_API_KEY
from transcribe_ui.credentials.store import CredentialStore

OLD_KEY = "rpa_OLDKEY0123456789"
CURRENT_KEY = "rpa_CURRENTKEY0123456789"
NEW_KEY = "rpa_NEWKEY0123456789"
BUCKET: CredentialName = "r2_bucket"
# Every credential, typed as a credential name.
NAMES: tuple[CredentialName, ...] = (
    "r2_endpoint_url",
    "r2_bucket",
    "r2_access_key_id",
    "r2_secret_access_key",
    "runpod_api_key",
)
FIRST_BUCKET = "first-bucket"
SECOND_BUCKET = "second-bucket"
# The value of each credential in a full store, and in a second one.
FIRST_VALUES: Mapping[CredentialName, str] = MappingProxyType({name: f"first-{name}" for name in NAMES})
SECOND_VALUES: Mapping[CredentialName, str] = MappingProxyType({name: f"second-{name}" for name in NAMES})


def _found_on_windows() -> WinVaultKeyring:
    """Return the vault as keyring alone left it: a key, the bucket, then a new key stored."""
    vault = WinVaultKeyring()
    vault.set_password(KEYRING_SERVICE, RUNPOD_API_KEY, OLD_KEY)
    vault.set_password(KEYRING_SERVICE, BUCKET, FIRST_BUCKET)
    vault.set_password(KEYRING_SERVICE, RUNPOD_API_KEY, CURRENT_KEY)
    # The stale copy the architect found next to the current key.
    assert vault.targets == {
        KEYRING_SERVICE: (RUNPOD_API_KEY, CURRENT_KEY),
        f"{RUNPOD_API_KEY}@{KEYRING_SERVICE}": (RUNPOD_API_KEY, OLD_KEY),
        f"{BUCKET}@{KEYRING_SERVICE}": (BUCKET, FIRST_BUCKET),
    }
    return vault


def _store(vault: WinVaultKeyring) -> CredentialStore:
    return CredentialStore(lambda: vault, {})


def test_storing_the_key_removes_its_stale_copy() -> None:
    """A new Runpod key replaces both the current entry and the stale compound one."""
    vault = _found_on_windows()
    store = _store(vault)
    store.store({RUNPOD_API_KEY: NEW_KEY})
    assert vault.entries_of(RUNPOD_API_KEY) == [NEW_KEY]
    assert vault.entries_of(BUCKET) == [FIRST_BUCKET]
    assert store.runpod_api_key().get_secret_value() == NEW_KEY


def test_storing_another_credential_keeps_one_key() -> None:
    """Storing the bucket moves the current key to its compound target, over the stale copy."""
    vault = _found_on_windows()
    store = _store(vault)
    store.store({BUCKET: SECOND_BUCKET})
    assert vault.entries_of(RUNPOD_API_KEY) == [CURRENT_KEY]
    assert vault.entries_of(BUCKET) == [SECOND_BUCKET]
    assert store.lookup().text(BUCKET) == SECOND_BUCKET


def test_two_full_stores_leave_one_entry_each() -> None:
    """Two full stores in a row: each credential has exactly one entry, with the latest value."""
    assert NAMES == CREDENTIAL_ORDER
    vault = WinVaultKeyring()
    store = _store(vault)
    store.store(FIRST_VALUES)
    store.store(SECOND_VALUES)
    assert {name: vault.entries_of(name) for name in NAMES} == {
        name: [found] for name, found in SECOND_VALUES.items()
    }
    lookup = store.lookup()
    assert {name: lookup.text(name) for name in NAMES} == dict(SECOND_VALUES)
