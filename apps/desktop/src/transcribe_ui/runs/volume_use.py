"""Whether the backup volume is in use, so `delete_backup_volume` must not delete it (architecture §3.7).

In use: a run of this computer that has not ended (its pod may still be created), a live pod of
the app (any status but `TERMINATED`; a stopped pod keeps its mount), or a queued pod of the app
that may still lead to a live pod (the run activity's rule, `runs/pods.py`).
"""

from collections.abc import Mapping
from datetime import datetime
from functools import partial

from pydantic import JsonValue

from transcribe_contracts.pods import is_app_pod_name
from transcribe_ui.api.errors import DomainError
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runpod.client import RunpodClient
from transcribe_ui.runpod.constants import (
    ERROR_CLOUD_VOLUME_IN_USE,
    GLOBAL_VOLUME_NAME,
    POD_TERMINATED,
)
from transcribe_ui.runpod.wire import Pod
from transcribe_ui.runs.errors import runpod_call
from transcribe_ui.runs.pods import queued_pod_active
from transcribe_ui.runs.records import open_run_ids


def require_volume_unused(context: RequestContext, client: RunpodClient) -> None:
    """Refuse while a run of this computer has not ended or Runpod lists a live pod or active queued pod of the app.

    A queued pod counts as `runs/pods.py` `queued_pod_active` says (the run activity's rule): a
    deployed one whose pod the pod list, read just before, does not show yet is looked up by id.

    Raises:
        DomainError: `cloud_volume_in_use` naming them, or a failed Runpod call.
    """
    run_ids: list[JsonValue] = list(open_run_ids(context.ports.state))
    users = partial(_cloud_users, client, context.ports.clock.now())
    pod_ids, queued_ids = runpod_call(users)
    if run_ids or pod_ids or queued_ids:
        raise volume_in_use({"run_ids": run_ids, "pod_ids": pod_ids, "queued_pod_ids": queued_ids})


def _cloud_users(client: RunpodClient, now: datetime) -> tuple[list[JsonValue], list[JsonValue]]:
    """Return the live app pods and the active app queued pods, by id (pods listed first)."""
    pods = client.pods.list_pods()
    listed = {pod.pod_id: pod for pod in pods}
    pod_ids: list[JsonValue] = [pod.pod_id for pod in pods if _live_pod(pod)]
    still_active = partial(queued_pod_active, listed=listed, pods=client.pods, now=now)
    queued = [entry for entry in client.pods.list_queued_pods() if is_app_pod_name(entry.name)]
    queued_ids: list[JsonValue] = [entry.queued_pod_id for entry in queued if still_active(entry)]
    return pod_ids, queued_ids


def _live_pod(pod: Pod) -> bool:
    return is_app_pod_name(pod.name) and pod.status != POD_TERMINATED


def volume_in_use(details: Mapping[str, JsonValue]) -> DomainError:
    """Return the refusal of a delete while the backup volume is in use (`details`: what uses it)."""
    message = (
        f"The backup volume {GLOBAL_VOLUME_NAME!r} is in use by a transcription or a cloud machine of the app, "
        "so it was not deleted. Wait until the transcription has ended (or stop it), then try again."
    )
    return DomainError(ERROR_CLOUD_VOLUME_IN_USE, message, {"name": GLOBAL_VOLUME_NAME, **details})
