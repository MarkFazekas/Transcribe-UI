"""The confirmations of the batch requests that delete local work or add jobs for existing subtitles.

`delete_batch` and `exclude_items` delete local work; `create_batch` and `edit_batch` add jobs in
languages the files already have subtitles in (`existing_languages`). Without the confirmation's
field, these requests answer `needs_confirmation` after their own checks and change nothing;
every frontend confirms the same way (plan m6 §1 "Confirmations are data, always").
"""

from typing import TYPE_CHECKING

from transcribe_ui.api.classes import Confirmation, NeedsConfirmation
from transcribe_ui.batches.classes import CreateBatchRequest, DeleteBatchRequest, EditBatchRequest, ExcludeItemsRequest
from transcribe_ui.batches.composition import Composition
from transcribe_ui.batches.constants import CONFIRM_FIELD, CONFIRMATION_DELETE_BATCH, CONFIRMATION_EXCLUDE_ITEMS

if TYPE_CHECKING:
    from pydantic import JsonValue


def delete_confirmation(request: DeleteBatchRequest, phase: str, item_count: int) -> NeedsConfirmation:
    """Return the confirmation of deleting the batch (details: the batch, its phase and item count)."""
    details: dict[str, JsonValue] = {"batch_id": request.batch_id, "phase": phase, "items": item_count}
    message = f"The batch and its {item_count} file(s) will be deleted from this computer's job list."
    confirmation = Confirmation(
        code=CONFIRMATION_DELETE_BATCH,
        field=CONFIRM_FIELD,
        set_to=True,
        message=message,
        details=details,
    )
    return NeedsConfirmation(action=request.action, confirmations=(confirmation,))


def exclude_confirmation(request: ExcludeItemsRequest, phase: str, *, uploaded_audio: bool) -> NeedsConfirmation:
    """Return the confirmation of excluding the items.

    Details: whether audio uploaded for them (recorded audio objects) is deleted from the cloud.
    """
    count = len(request.item_ids)
    details: dict[str, JsonValue] = {"batch_id": request.batch_id, "phase": phase, "items": count}
    details["deletes_uploaded_audio"] = uploaded_audio
    message = f"{count} file(s) will be removed from the batch."
    if uploaded_audio:
        message = f"{message} Their audio already uploaded to the cloud is deleted."
    confirmation = Confirmation(
        code=CONFIRMATION_EXCLUDE_ITEMS,
        field=CONFIRM_FIELD,
        set_to=True,
        message=message,
        details=details,
    )
    return NeedsConfirmation(action=request.action, confirmations=(confirmation,))


def existing_languages_needed(
    composition: Composition, request: CreateBatchRequest | EditBatchRequest
) -> NeedsConfirmation | None:
    """Return the confirmation of jobs in languages the files already have subtitles in, unless confirmed; or None."""
    confirmation = composition.confirmation()
    if confirmation is None or request.confirm_existing_languages:
        return None
    return NeedsConfirmation(action=request.action, confirmations=(confirmation,))
