"""Delete backup volume of the cloud setup page: the backend's question, then the confirmed delete (§3.7).

Qt-free. `delete_backup_volume` without `confirm` answers the question (or that there is no
volume, or why not: in use, a read-only key); `ask` shows it with a red Delete button (the page
sets it) and only a confirmed answer sends the delete. Afterwards the cloud setup is checked
again, so the volume shows missing and Set up creates a new, empty one.
"""

from collections.abc import Callable

from transcribe_ui.api.classes import ErrorResponse, NeedsConfirmation, Response
from transcribe_ui.api.constants import ERROR_CANCELLED
from transcribe_ui.gui.executor import Executor
from transcribe_ui.gui.feedback import ConfirmationView, ErrorView, confirmation_view, error_view
from transcribe_ui.gui.settings import account_texts
from transcribe_ui.gui.viewmodel import ViewModel
from transcribe_ui.i18n.catalog import tr
from transcribe_ui.runpod.classes import DeleteBackupVolumeRequest, DeleteBackupVolumeResponse

# Shows the question of a delete; calls its second argument once the user confirmed.
type AskDelete = Callable[[ConfirmationView, Callable[[], None]], object]
# Told what a delete did (one line), so the cloud setup is checked again.
type OnDeleted = Callable[[str], None]


def _decline(_question: ConfirmationView, _on_confirm: Callable[[], None]) -> None:
    """Default of `ask`: nobody is asked, so nothing is deleted (view-model tests set their own)."""


class BackupVolumeDelete(ViewModel):
    """The delete of the backup volume: in flight or not, its message and its error."""

    def __init__(self, executor: Executor, on_deleted: OnDeleted) -> None:
        """Send through `executor`; tell `on_deleted` once a delete answered."""
        super().__init__(executor)
        self._on_deleted = on_deleted
        self.deleting = False
        # What is under way ("" when nothing is).
        self.message = ""
        # The error of the last attempt; None after a success.
        self.error: ErrorView | None = None
        # Asks to confirm the delete (the page sets the dialog with the red Delete button).
        self.ask: AskDelete = _decline

    def start(self) -> None:
        """Ask the backend first (`delete_backup_volume` without `confirm`)."""
        if self.deleting:
            return
        self.error = None
        self._send(confirm=False, message=tr("Checking the backup volume..."))

    def _send(self, *, confirm: bool, message: str) -> None:
        self.deleting = True
        self.message = message
        self.changed()
        request = DeleteBackupVolumeRequest(action="delete_backup_volume", confirm=confirm)
        self.executor.submit(request, self._answered)

    def _confirmed(self) -> None:
        self._send(confirm=True, message=tr("Deleting the backup volume..."))

    def _answered(self, response: Response) -> None:
        self.deleting = False
        self.message = ""
        if isinstance(response, NeedsConfirmation):
            self.changed()
            self.ask(confirmation_view(response, with_details=False), self._confirmed)
            return
        if isinstance(response, DeleteBackupVolumeResponse):
            self.changed()
            self._on_deleted(account_texts.volume_summary(response))
            return
        if isinstance(response, ErrorResponse) and response.error.code != ERROR_CANCELLED:
            self.error = error_view(response)
        self.changed()
