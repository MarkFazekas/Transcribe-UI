"""Was a typed read-only Runpod key meant? Asked once per key (architecture §3.6 "Read-only key").

Qt-free. Save probes a typed Runpod key first (`check_runpod_key`); Test finds it through its
Runpod check. A read-only key raises the question (`AccountsState.read_only_question`, a dialog
of the view): Keep read-only key keeps it (and Save goes on to store it), Enter another key drops
it from the field, so nothing is stored and the stored key stays. A key kept, or one the probe
found writing (or could not probe: Save never needed the service), is not probed or asked again;
those keys are remembered only as salted hashes (a random salt per window), never as text.

A probe whose key is no longer the typed one is cancelled and its answer dropped (`drop`: the key
changed, or what was typed was discarded), and a cancelled probe (the window closing) stores
nothing. A key Runpod rejects is stored as typed, as Save always did, but the message of a store
that wrote that key says so (every rejected key is remembered as a salted hash too, so the warning
follows the key stored, whatever happened to other stores or questions meanwhile). A Test that
Runpod answers for the typed key (writing or read-only) forgets that it was rejected; a key
rejected once and accepted later without such a Test (it is not probed again) still warns when
stored again, until the window closes.
"""

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from pydantic import SecretStr

from transcribe_ui.api.classes import ErrorResponse, Response
from transcribe_ui.api.constants import ERROR_CANCELLED
from transcribe_ui.credentials.classes import CheckCredentialsResponse
from transcribe_ui.gui.executor import Executor, LatestChannel
from transcribe_ui.gui.runpod_access import RunpodAccess
from transcribe_ui.gui.settings import save_texts
from transcribe_ui.gui.settings.constants import KEY_PROBE_KEY
from transcribe_ui.gui.settings.key_hashes import KeyHashes
from transcribe_ui.runpod.classes import CheckRunpodKeyRequest, CheckRunpodKeyResponse
from transcribe_ui.runpod.constants import ERROR_RUNPOD_KEY_REJECTED

if TYPE_CHECKING:
    from transcribe_ui.gui.settings.accounts import AccountsState

# Called once a step is done (the save again, the change notice, dropping the typed key).
type Proceed = Callable[[], None]


def _runpod_outcomes(response: CheckCredentialsResponse) -> list[str]:
    return [check.outcome for check in response.checks if check.service == "runpod"]


def _found_read_only(response: CheckCredentialsResponse) -> bool:
    return "read_only" in _runpod_outcomes(response)


def _accepted(response: CheckCredentialsResponse) -> bool:
    """Return whether Runpod answered the tested key (writing or read-only): it was not rejected."""
    return any(outcome in {"ok", "read_only"} for outcome in _runpod_outcomes(response))


def _code(response: Response) -> str | None:
    return response.error.code if isinstance(response, ErrorResponse) else None


class ReadOnlyKeyCheck:
    """The probe of a typed Runpod key before it is stored, and the question about a read-only one."""

    def __init__(
        self,
        executor: Executor,
        shown: "AccountsState",
        changed: Proceed,
        drop_key: Proceed,
        access: RunpodAccess | None = None,
    ) -> None:
        """Probe through `executor`, show the state in `shown`, tell `changed`; `drop_key` empties the key's field.

        `access`: what the stored key may do (shared with the Cloud page; None: its own).
        """
        self._channel = LatestChannel(executor)
        self._shown = shown
        self._changed = changed
        self._drop_key = drop_key
        self.access = RunpodAccess(executor) if access is None else access
        # The keys not to probe or ask about again (kept although read-only, or probed), as hashes.
        self._cleared = KeyHashes()
        # Hash of the key asked about.
        self._asked: str | None = None
        self._on_keep: Proceed | None = None
        # The keys Runpod rejected at their probe, as hashes (with a salt of their own). Kept while
        # the window lives (a probed key is cleared and never probed again, so every store of it
        # warns), unless a Test that Runpod answers for the key forgets it.
        self._rejected = KeyHashes()

    def before_store(self, key: SecretStr | None, save: Proceed) -> bool:
        """Probe a typed key not cleared yet and return True: `save` runs again once it is (or asks first).

        False: nothing to probe, store now.
        """
        if key is None:
            return False
        digest = self._cleared.digest(key)
        if self._cleared.holds(digest):
            return False
        self._shown.probing_key = True
        self._shown.message = save_texts.probing_key_message()
        self._changed()
        probe = CheckRunpodKeyRequest(action="check_runpod_key", runpod_api_key=key)
        self._channel.send(KEY_PROBE_KEY, probe, partial(self._probed, key, save))
        return True

    def after_test(self, key: SecretStr | None, response: CheckCredentialsResponse) -> None:
        """Ask about the typed key when the test found it read-only (and it was not kept already).

        A key Runpod answered is no longer named as rejected when it is stored.
        """
        if key is None:
            return
        if _accepted(response):
            self._rejected.discard(self._rejected.digest(key))
        digest = self._cleared.digest(key)
        if not self._cleared.holds(digest) and _found_read_only(response):
            self._ask(digest, None)

    def keep(self) -> None:
        """Answer: keep the read-only key (not asked again); a Save goes on to store it."""
        asked = self._asked
        on_keep = self._on_keep
        if not self._shown.read_only_question or asked is None:
            return
        self._cleared.add(asked)
        self.drop()
        self._changed()
        if on_keep is not None:
            on_keep()

    def enter_another(self) -> None:
        """Answer: drop the typed key (its field is emptied); nothing is stored, the stored key stays."""
        if not self._shown.read_only_question:
            return
        self.drop()
        self._drop_key()

    def drop(self) -> None:
        """Forget the open question and cancel a probe in flight (the key changed, or what was typed was discarded)."""
        self._channel.cancel(KEY_PROBE_KEY)
        self._asked = None
        self._on_keep = None
        self._shown.read_only_question = False
        self._shown.probing_key = False

    def saved_message(self, stored_key: SecretStr | None) -> str:
        """Return the message of a store that succeeded; `stored_key` (None: no key stored) is named if Runpod rejected it."""
        rejected = self._rejected
        named = stored_key is not None and rejected.holds(rejected.digest(stored_key))
        return save_texts.saved_message(key_rejected=named)

    def _probed(self, key: SecretStr, save: Proceed, response: Response) -> None:
        digest = self._cleared.digest(key)
        self._shown.probing_key = False
        self._shown.message = ""
        code = _code(response)
        if code == ERROR_CANCELLED:
            # Cancelled (the window closes): nothing is stored.
            self._changed()
            return
        if isinstance(response, CheckRunpodKeyResponse) and response.access == "read_only":
            self._ask(digest, save)
            return
        # A writing key, or a probe that failed: stored as typed (Save never needed the service).
        if code == ERROR_RUNPOD_KEY_REJECTED:
            self._rejected.add(self._rejected.digest(key))
        self._cleared.add(digest)
        save()

    def _ask(self, digest: str, on_keep: Proceed | None) -> None:
        self._asked = digest
        self._on_keep = on_keep
        self._shown.read_only_question = True
        self._changed()
