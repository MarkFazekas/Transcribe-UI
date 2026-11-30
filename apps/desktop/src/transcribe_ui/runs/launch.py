"""`launch_worker`: start one worker for every pending manifest (architecture §3.7).

Everything runs under the runs lock, so no cleanup, withdrawal or other launch of this computer
can change the run activity or the scope in between: an interrupted cloud cleanup refuses
(`cleanup_pending`), as does a key the scope probes show read-only (`runpod_key_read_only`,
before anything is asked; probes that fail let it go on), the activity check (a live run, a straggler, another computer's
live lease), then the cloud setup check, the plan and its fingerprint (a plan other than the
confirmed one asks for confirmation again, and so does the cost question of a checked GPU above the
cost ratio), the run row (committed before the pod requests), the
run's lease (`runs/<run_id>/launch.json`: the covered batches, which
the worker alone processes; a failed write makes the run `launch_failed` before anything is
created) and the launch sequence's `POST /pods` requests (`runs/creating.py`). No database
transaction is open across a Runpod or R2 call. A launch that answers with a run keeps the
checked GPUs for the next start when asked to (`remember`, `runs/recent_gpus.py`).
"""

from transcribe_ui.api.classes import NeedsConfirmation
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runpod.inventory import require_cloud_setup
from transcribe_ui.runs.classes import LaunchWorkerRequest
from transcribe_ui.runs.cloud import open_cloud_client
from transcribe_ui.runs.confirming import launch_confirmations
from transcribe_ui.runs.errors import NothingToLaunchError
from transcribe_ui.runs.estimate import GpuChoice, require_known
from transcribe_ui.runs.guards import require_can_start, require_no_pending_cleanup, require_no_run
from transcribe_ui.runs.lease_release import releasing_leases
from transcribe_ui.runs.planning import current_plan
from transcribe_ui.runs.pod_body import Decided, NewRun, name_run
from transcribe_ui.runs.recent_gpus import remember_gpus
from transcribe_ui.runs.responses import LaunchWorkerResponse
from transcribe_ui.runs.starting import Starting, start_run


def launch_worker(request: LaunchWorkerRequest, context: RequestContext) -> LaunchWorkerResponse | NeedsConfirmation:
    """Start the worker on the confirmed scope, or ask for confirmation of the current one.

    Raises:
        GpuTypeUnknownError: `gpu_types` names a GPU type that is not a candidate (nothing changed).
        CleanupPendingError: A cloud cleanup was interrupted; it must be repeated first.
        RunActiveError: A run is active or a straggler pod exists (`run_active`; nothing changed).
        ActivityUnknownError: The run activity cannot be checked (`cloud_unreachable`).
        DomainError: The cloud setup is missing or outdated, nothing is pending, R2 failed, or
            Runpod refused the pod (the run is then `launch_failed`).
        RunsBusyError: Another request held the runs lock for the whole wait.
    """
    gpus = context.ports.runpod.gpus
    require_known(gpus, request.gpu_types)
    state = context.ports.state
    runs_lock = state.locks.runs(context.cancel.is_cancelled)
    with runs_lock, open_cloud_client(context) as (cloud, client), releasing_leases(context):
        require_no_pending_cleanup(state)
        require_can_start(context)
        require_no_run(context, cloud)
        setup = require_cloud_setup(client)
        choice = GpuChoice.read(gpus, client.catalog, request.gpu_types)
        plan = current_plan(state, cloud.store, choice, test_mode=request.test_mode)
        if not plan.scope.pending_jobs:
            raise NothingToLaunchError
        asked = launch_confirmations(plan, request.confirm_fingerprint, request.confirm_gpu_cost)
        if asked is not None:
            return asked
        starting = Starting(cloud.store, client.pods, setup)
        return _launch(request, context, starting, Decided(plan, setup))


def _launch(
    request: LaunchWorkerRequest,
    context: RequestContext,
    starting: Starting,
    decided: Decided,
) -> LaunchWorkerResponse:
    ports = context.ports
    now = ports.clock.now()
    run_id = ports.ids.new_id()
    named = name_run(run_id, now, request.wait_s, decided.plan.max_runtime_s)
    payload = decided.run_payload(named, wait_s=request.wait_s, test_mode=request.test_mode)
    run = NewRun(run_id, named.pod_name, payload)
    checked = decided.checked()
    launched = start_run(context, starting, run, checked)
    if request.remember:
        checked_ids = tuple(option.gpu_type_id for option in checked)
        remember_gpus(ports.state.paths.recent_gpus_file, checked_ids)
    return LaunchWorkerResponse(
        outcome=launched.outcome,
        adopted=launched.adopted,
        run=launched.run,
    )
