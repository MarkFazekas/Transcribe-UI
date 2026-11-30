"""Starting a run (architecture §3.7 "Launch", §3.9 "Run scope"): its row, its lease, then its pod requests.

The run row is committed first, so a lost answer never loses the run. The run's lease
(`runs/<run_id>/launch.json`: the covered batches and the pod name deadline) is written next: the
worker processes only the batches it lists, so it must exist before any pod can start. A failed
write makes the run `launch_failed` before anything is created (an ambiguous one that stored the
object is deleted with the leases of the runs that ended, `runs/lease_release.py`). The leases
are then listed again: another computer that passed its activity check at the same moment wrote
its own lease meanwhile, so a recent lease of another run makes this run `launch_failed` with
`run_active` before anything is created (both computers may back off; Start again then works for
one of them). Then the launch sequence's `POST /pods` requests are sent (`runs/creating.py`), within
a budget that starts just before the lease write.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runpod.inventory import CloudSetup
from transcribe_ui.runpod.pods import PodsApi
from transcribe_ui.runs.adopting import Launched
from transcribe_ui.runs.classes import GpuOption
from transcribe_ui.runs.creating import end_launch_failed, request_pod
from transcribe_ui.runs.errors import RunActiveError
from transcribe_ui.runs.launch_walk import Launching
from transcribe_ui.runs.leases import concurrent_leases, lease_sources, write_lease
from transcribe_ui.runs.pod_body import NewRun
from transcribe_ui.runs.records import insert_run
from transcribe_ui.storage.errors import StorageError
from transcribe_ui.storage.r2 import ObjectStore


@dataclass(frozen=True)
class Starting:
    """Where a run is started: its lease goes to R2, its pod requests to Runpod (with the cloud setup's ids)."""

    store: ObjectStore
    pods: PodsApi
    setup: CloudSetup


def start_run(context: RequestContext, starting: Starting, run: NewRun, checked: Sequence[GpuOption]) -> Launched:
    """Record the run, write its lease, then send its pod requests on the checked GPUs (in the plan's order).

    Raises:
        StorageError: The lease could not be written or the leases listed (the run is
            `launch_failed`; nothing was created).
        RunActiveError: Another computer started a run at the same moment (the run is
            `launch_failed`; nothing was created).
        LaunchRefusedError: Runpod refused the request (the run is `launch_failed`).
        LaunchTooSlowError: The budget was spent before the first request (the run is `launch_failed`).
        DomainError: The key was rejected, lacks a scope, or Runpod could not be reached before
            anything was sent (the run is `launch_failed`).
        CancelledError: Cancelled before a request was sent and before any queued pod was made (the
            run is `launch_failed`; a cancel after a `202` answers `queued`: the queued pods made wait).
    """
    ports = context.ports
    payload = run.payload
    run_id = run.run_id
    insert_run(ports.state, run_id, run.pod_name, ports.clock.now(), payload)
    covered = payload.covered_batch_ids
    started_at = ports.clock.now()  # the sequence's budget starts just before the lease write
    try:
        write_lease(starting.store, run_id, covered, payload.name_deadline)
        concurrent = concurrent_leases(starting.store, run_id, ports.clock.now())
    except StorageError:
        # An ambiguous failure may have stored the lease: the run's ending deletes it (`runs/lease_release.py`).
        end_launch_failed(ports.state, run_id, ports.clock.now())
        raise
    if concurrent:
        end_launch_failed(ports.state, run_id, ports.clock.now())
        raise RunActiveError(lease_sources(concurrent))
    launching = Launching(ports.state, starting.pods, starting.setup, ports.clock)
    return request_pod(launching, run, checked, started_at)
