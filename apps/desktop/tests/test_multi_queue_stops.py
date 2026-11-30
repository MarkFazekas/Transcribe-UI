"""Stopping a multi-queue run and its entries (plans/secure-gpus.md §5a "Stopping the rest", "The end").

Stopping the run stops all of it: the claimant, every queued pod and every other pod under its
name, verified. Stopping one entry keeps the run open while another queued pod waits or a pod of
it may live; stopping the claimant ends the run at the next refresh, with what is left stopped.
The run's leases keep protecting its batches while it waits after a failed GPU.
"""

import pytest

from support.batches import FIRST_BATCH_ID
from support.launch import reconcile, send, set_up_cloud
from support.multi_queue import GAP, MultiQueueRun, queued_status
from support.runpod_api import Failure
from support.runs import RunsWorld, seed_ready
from transcribe_ui.runpod.constants import QUEUED_POD_CANCELLED, QUEUED_POD_QUEUED
from transcribe_ui.runs.errors import RunActiveError
from transcribe_ui.runs.heartbeats import heartbeat_sources
from transcribe_ui.runs.leases import refuse_if_leased

# The other queued pods cancelled.
BOTH_CANCELLED = (QUEUED_POD_CANCELLED, QUEUED_POD_CANCELLED)
# A refusal no rule retries: the read it answers fails at once.
REFUSED = 400
# The first queued pod cancelled, the others still waiting.
FIRST_CANCELLED = (QUEUED_POD_CANCELLED, QUEUED_POD_QUEUED, QUEUED_POD_QUEUED)


@pytest.fixture
def run(runs_world: RunsWorld) -> MultiQueueRun:
    """A multi-queue run on the three cheapest GPUs (the cloud set up, the seeded batch's manifest published)."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return MultiQueueRun.launched(runs_world)


@pytest.fixture
def claimed(run: MultiQueueRun) -> MultiQueueRun:
    """The run with its first queued pod deployed, claimed and followed."""
    return run.with_claim()


def test_cancel_worker_stops_all_of_the_run(claimed: MultiQueueRun) -> None:
    """`cancel_worker` terminates the claimant and a loser and cancels every waiting queued pod; then the run is final."""
    run = claimed
    run.deploy(1)
    response = send(run.world, "cancel_worker", run_id=run.run_id, confirm=True)
    assert response.status == "ok", response
    assert (run.pods(), run.fake_pod(run.first)) == ([], None)
    assert queued_status(run.world, run.queued[2]) == QUEUED_POD_CANCELLED
    assert run.status() == "cancelled"


def test_deadline_stops_all_of_the_run(run: MultiQueueRun) -> None:
    """Past the name deadline (no claimant recorded), every queued pod and pod of the run is stopped; it fails."""
    run.deploy(0)
    run.later()
    run.later(run.payload().name_deadline - run.world.now())
    assert (run.status(), run.payload().end_reason, run.pods()) == ("failed", "deadline", [])
    assert QUEUED_POD_QUEUED not in run.others()


def test_failed_queued_read_meets_the_deadline(run: MultiQueueRun) -> None:
    """A queued pod the list does not show and whose read by id fails: the deadline stops the run all the same."""
    fake = run.world.cloud.api
    deadline = run.payload().name_deadline
    fake.queued_pods.records[run.queued[0]].listed_from = deadline + GAP
    run.fail_queued_reads(0, Failure(status=REFUSED))
    run.wait(deadline - run.world.now())
    response = send(run.world, "refresh_status")
    assert response.status == "error", response
    assert (run.status(), run.payload().end_reason) == ("failed", "deadline")
    assert QUEUED_POD_QUEUED not in (queued_status(run.world, each) for each in run.queued)


def test_cancelling_one_queued_pod_keeps_the_run(run: MultiQueueRun) -> None:
    """`cancel_queued_pod` on one of the run's queued pods: the run stays open while the others wait."""
    response = send(run.world, "cancel_queued_pod", queued_pod_id=run.queued[0], confirm=True)
    assert response.status == "ok", response
    assert run.status() == "queued"
    assert tuple(queued_status(run.world, each) for each in run.queued) == FIRST_CANCELLED
    run.later()
    assert run.status() == "queued"


def test_terminating_the_claimant_ends_the_run(claimed: MultiQueueRun) -> None:
    """`terminate_pod` on the claimant: the run stays open while queued pods wait; the next refresh ends it and stops them."""
    run = claimed
    response = send(run.world, "terminate_pod", pod_id=run.first, confirm=True)
    assert (response.status, run.status()) == ("ok", "running")
    run.later()
    assert (run.status(), run.payload().end_reason, run.others()) == ("failed", "pod_gone", BOTH_CANCELLED)


def test_losers_are_entries_of_the_open_run(claimed: MultiQueueRun) -> None:
    """`reconcile_cloud` lists a loser pod and the waiting queued pods as `current` entries of the open run."""
    run = claimed
    run.deploy(1)
    entries = reconcile(run.world)["entries"]
    assert {entry["role"] for entry in entries} == {"current"}
    assert {entry["run_id"] for entry in entries} == {run.run_id}
    # Two pods (the claimant and a loser) and the queued pod still waiting; a deployed one shows as its pod.
    assert sorted(entry["kind"] for entry in entries) == ["pod", "pod", "queued_pod"]


def test_waiting_run_keeps_its_batches_protected(run: MultiQueueRun) -> None:
    """After a failed GPU (no `status.json`) the waiting run's lease still refuses the batches; no heartbeat counts."""
    first = run.deploy(0)
    run.later()
    run.fail(first)
    run.end(first)
    run.later()
    store = run.world.store
    with pytest.raises(RunActiveError):
        refuse_if_leased(store, FIRST_BATCH_ID, run.world.now())
    assert heartbeat_sources(store, run.world.now()) == []
