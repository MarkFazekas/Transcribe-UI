"""`plan_launch` (plan m5 §1 "Launch scope fingerprint", plans/secure-gpus.md §7).

The plan is the launch scope (every pending manifest in R2 plus the held ones), the runtime
limit, the GPU options (every candidate, cheapest per 100 h of audio first, with the checked ones
marked) and the cost estimate across the checked GPUs. `launch_worker` computes it again and
launches only on the one the user confirmed (`runs/confirming.py`).
"""

from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runs.classes import LaunchPlan, PlanLaunchRequest
from transcribe_ui.runs.cloud import open_cloud_client
from transcribe_ui.runs.estimate import GpuChoice, launch_plan, require_known
from transcribe_ui.runs.guards import require_no_pending_cleanup
from transcribe_ui.runs.responses import PlanLaunchResponse
from transcribe_ui.runs.scope import read_launch_scope
from transcribe_ui.state.store import LocalState
from transcribe_ui.storage.r2 import ObjectStore


def plan_launch(request: PlanLaunchRequest, context: RequestContext) -> PlanLaunchResponse:
    """Return what a worker started now would process, its runtime limit, its GPUs and its cost estimate.

    Reads only (no lock): `launch_worker` computes the plan again under the runs lock.

    Raises:
        GpuTypeUnknownError: `gpu_types` names a GPU type that is not a candidate.
        CleanupPendingError: A cloud cleanup was interrupted; it must be repeated first.
    """
    gpus = context.ports.runpod.gpus
    require_known(gpus, request.gpu_types)
    require_no_pending_cleanup(context.ports.state)
    with open_cloud_client(context) as (cloud, client):
        state = context.ports.state
        choice = GpuChoice.read(gpus, client.catalog, request.gpu_types)
        plan = current_plan(state, cloud.store, choice, test_mode=request.test_mode)
    return PlanLaunchResponse(plan=plan)


def current_plan(state: LocalState, store: ObjectStore, choice: GpuChoice, *, test_mode: bool) -> LaunchPlan:
    """Return the plan of a launch now.

    Raises:
        StorageError: R2 could not be read.
    """
    scope = read_launch_scope(state, store)
    return launch_plan(scope, choice, test_mode=test_mode)
