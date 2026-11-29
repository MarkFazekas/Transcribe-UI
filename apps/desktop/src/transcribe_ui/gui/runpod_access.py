"""What the stored Runpod key may do, shared by the Cloud page and Settings (architecture §3.6 "Read-only key").

Qt-free. `check_runpod_key` probes the stored key at start-up and after a Runpod key is stored.
A "Read Only" key puts the GUI in watch-only mode: the cloud's state stays visible, while
start, stop and the cloud setup's writes are disabled with one explanation. Until an answer
came (or after a failed probe) the access is not known and nothing is disabled: the backend
refuses a write itself (`runpod_key_read_only`). A newly stored key is not known until its probe
answers (`recheck`), so a failed probe never keeps an earlier key's lock-out; the Cloud page
probes again when it is shown while the access is not known.
"""

from transcribe_ui.api.classes import ErrorResponse, Response
from transcribe_ui.credentials.constants import ERROR_CREDENTIALS_INVALID, ERROR_CREDENTIALS_MISSING
from transcribe_ui.gui.constants import RUNPOD_ACCESS_KEY
from transcribe_ui.gui.executor import Executor, LatestChannel
from transcribe_ui.gui.viewmodel import ViewModel
from transcribe_ui.runpod.classes import CheckRunpodKeyRequest, CheckRunpodKeyResponse, KeyAccess

# Errors after which no key is known (any other failure keeps the last answer).
NO_KEY_ERRORS = frozenset((ERROR_CREDENTIALS_MISSING, ERROR_CREDENTIALS_INVALID))


class RunpodAccess(ViewModel):
    """The stored key's access as `check_runpod_key` answered last (None: not known)."""

    def __init__(self, executor: Executor) -> None:
        """Ask through `executor`."""
        super().__init__(executor)
        self._channel = LatestChannel(executor)
        self.access: KeyAccess | None = None

    @property
    def read_only(self) -> bool:
        """Return whether the stored key is known to be read-only (watch-only mode)."""
        return self.access == "read_only"

    def recheck(self) -> None:
        """Forget the access (a new key was stored: not known, so nothing is disabled), then probe it."""
        self.access = None
        self.changed()
        self.check()

    def check(self) -> None:
        """Probe the stored key (a probe in flight is replaced: the key may have changed)."""
        request = CheckRunpodKeyRequest(action="check_runpod_key")
        self._channel.send(RUNPOD_ACCESS_KEY, request, self._answered)

    def _answered(self, response: Response) -> None:
        if isinstance(response, CheckRunpodKeyResponse):
            self.access = response.access
        elif isinstance(response, ErrorResponse) and response.error.code in NO_KEY_ERRORS:
            self.access = None
        self.changed()
