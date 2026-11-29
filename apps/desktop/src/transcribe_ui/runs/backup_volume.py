"""`delete_backup_volume`: delete the Global Volume of the worker's result backups (architecture §3.7).

Under the runs lock, so no launch of this computer starts in between. In order: the key's
`volumes:write` is probed (a read-only key is refused before anything is asked), the volumes with
the app's name are listed (none: nothing to delete, nothing asked), the volume must be unused
(no run of this computer that has not ended, no live pod and no waiting queued pod of the app on
Runpod: `cloud_volume_in_use`), then, with `confirm`, each is deleted (Runpod's 409 for a volume
still mounted, stopped pods included, is `cloud_volume_in_use` too; a 404 counts as deleted).
Re-sending after a failure resumes: the volumes left are listed again.
"""

from transcribe_ui.api.classes import Confirmation, NeedsConfirmation
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runpod.access import api_failure
from transcribe_ui.runpod.classes import DeleteBackupVolumeRequest, DeleteBackupVolumeResponse
from transcribe_ui.runpod.client import RunpodClient
from transcribe_ui.runpod.constants import (
    CONFIRMATION_DELETE_BACKUP_VOLUME,
    GLOBAL_VOLUME_NAME,
    HTTP_CONFLICT,
    SCOPE_VOLUMES_WRITE,
)
from transcribe_ui.runpod.errors import RunpodApiError
from transcribe_ui.runpod.inventory import backup_volume_ids
from transcribe_ui.runpod.write_access import require_write_scope
from transcribe_ui.runs.cloud import open_runpod
from transcribe_ui.runs.constants import CONFIRM_STOP_FIELD
from transcribe_ui.runs.errors import runpod_call
from transcribe_ui.runs.volume_use import require_volume_unused, volume_in_use


def delete_backup_volume(
    request: DeleteBackupVolumeRequest,
    context: RequestContext,
) -> DeleteBackupVolumeResponse | NeedsConfirmation:
    """Delete every Global Volume with the app's name, once confirmed and unused.

    Raises:
        DomainError: `cloud_volume_in_use`, `runpod_key_missing_scope` (a read-only key's is
            refined to `runpod_key_read_only` by the route), or a failed Runpod call.
        RunsBusyError: Another request held the runs lock for the whole wait.
    """
    state = context.ports.state
    with state.locks.runs(context.cancel.is_cancelled), open_runpod(context) as client:
        require_write_scope(client, SCOPE_VOLUMES_WRITE)
        volume_ids = runpod_call(lambda: backup_volume_ids(client))
        if not volume_ids:
            return DeleteBackupVolumeResponse(name=GLOBAL_VOLUME_NAME, deleted_volume_ids=())
        require_volume_unused(context, client)
        if not request.confirm:
            return _confirmation(request, volume_ids)
        for volume_id in volume_ids:
            context.check_cancelled()
            _delete(client, volume_id)
    return DeleteBackupVolumeResponse(name=GLOBAL_VOLUME_NAME, deleted_volume_ids=volume_ids)


def _confirmation(request: DeleteBackupVolumeRequest, volume_ids: tuple[str, ...]) -> NeedsConfirmation:
    message = (
        f"Delete the backup volume {GLOBAL_VOLUME_NAME!r} on Runpod? The result backups on it are lost for good. "
        "Subtitles already in R2 or downloaded stay. The next start of transcription needs the cloud setup "
        "again, which creates a new, empty volume."
    )
    confirmation = Confirmation(
        code=CONFIRMATION_DELETE_BACKUP_VOLUME,
        field=CONFIRM_STOP_FIELD,
        set_to=True,
        message=message,
        details={"name": GLOBAL_VOLUME_NAME, "volume_ids": list(volume_ids)},
    )
    return NeedsConfirmation(action=request.action, confirmations=(confirmation,))


def _delete(client: RunpodClient, volume_id: str) -> None:
    """Delete one volume (gone already is fine); Runpod's 409 (still mounted) is `cloud_volume_in_use`."""
    try:
        client.volumes.delete(volume_id)
    except RunpodApiError as error:
        conflict = error.status == HTTP_CONFLICT
        failure = volume_in_use({"volume_ids": [volume_id]}) if conflict else api_failure(error)
    else:
        return
    raise failure
