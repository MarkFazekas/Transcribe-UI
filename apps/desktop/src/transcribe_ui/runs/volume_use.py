"""Whether the backup volume is in use, so `delete_backup_volume` must not delete it (architecture §3.7).

In use: a run of this computer that has not ended (its pod may still be created), a live pod of
the app (any status but `TERMINATED`; a stopped pod keeps its mount), or a queued pod of the app
that may still deploy (a deployed one counts through its pod).
"""

from collections.abc import Mapping

from pydantic import JsonValue
from sqlalchemy import select

from transcribe_contracts.pods import is_app_pod_name
from transcribe_ui.api.errors import DomainError
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runpod.client import RunpodClient
from transcribe_ui.runpod.constants import (
    ERROR_CLOUD_VOLUME_IN_USE,
    GLOBAL_VOLUME_NAME,
    POD_TERMINATED,
    QUEUED_POD_DEPLOYED,
)
from transcribe_ui.runpod.wire import Pod, QueuedPod
from transcribe_ui.runs.constants import FINAL_RUN_STATUSES, IGNORED_QUEUED_POD_STATUSES
from transcribe_ui.runs.errors import runpod_call
from transcribe_ui.state.models import RunRow
from transcribe_ui.state.store import LocalState


def require_volume_unused(context: RequestContext, client: RunpodClient) -> None:
    """Refuse while a run of this computer has not ended or Runpod lists a live pod or waiting queued pod of the app.

    Raises:
        DomainError: `cloud_volume_in_use` naming them, or a failed Runpod call.
    """
    run_ids: list[JsonValue] = list(_open_run_ids(context.ports.state))
    pods = runpod_call(client.pods.list_pods)
    queued = runpod_call(client.pods.list_queued_pods)
    pod_ids: list[JsonValue] = [pod.pod_id for pod in pods if _live_pod(pod)]
    waiting: list[JsonValue] = [entry.queued_pod_id for entry in queued if _waiting(entry)]
    if run_ids or pod_ids or waiting:
        raise volume_in_use({"run_ids": run_ids, "pod_ids": pod_ids, "queued_pod_ids": waiting})


def _open_run_ids(state: LocalState) -> list[str]:
    """Return the ids of this computer's runs that have not ended (a status this version does not know included)."""
    query = select(RunRow.run_id, RunRow.status).order_by(RunRow.run_id)
    with state.session() as session:
        rows = session.execute(query).all()
    return [run_id for run_id, status in rows if status not in FINAL_RUN_STATUSES]


def _live_pod(pod: Pod) -> bool:
    return is_app_pod_name(pod.name) and pod.status != POD_TERMINATED


def _waiting(entry: QueuedPod) -> bool:
    """Return whether an app's queued pod may still deploy (a deployed one counts through its pod)."""
    ended = entry.status in IGNORED_QUEUED_POD_STATUSES or entry.status == QUEUED_POD_DEPLOYED
    return is_app_pod_name(entry.name) and not ended


def volume_in_use(details: Mapping[str, JsonValue]) -> DomainError:
    """Return the refusal of a delete while the backup volume is in use (`details`: what uses it)."""
    message = (
        f"The backup volume {GLOBAL_VOLUME_NAME!r} is in use by a transcription or a cloud machine of the app, "
        "so it was not deleted. Wait until the transcription has ended (or stop it), then try again."
    )
    return DomainError(ERROR_CLOUD_VOLUME_IN_USE, message, {"name": GLOBAL_VOLUME_NAME, **details})
