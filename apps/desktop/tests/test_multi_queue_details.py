"""Details of following failed pods and claimants (plans/secure-gpus.md §5a).

A single pod whose GPU failed ends its run `worker_failed` (once its failed reports can be
listed); a failed pod's GPU name is cleaned once, when recorded; a recorded report is not read
again; the claim is read even when the failed reports cannot be listed; a claimant the run
followed before its claim keeps its fields.
"""

import pytest

from support.launch import launch_run, pods_of, run_row, send, set_up_cloud
from support.monitor import REFRESH, end_pod, refresh
from support.multi_queue import TRANSCRIBING, MultiQueueRun, failed_report, write_failed
from support.runs import RunsWorld, seed_ready
from transcribe_contracts.claim_layout import failed_pods_prefix, pod_failure_key
from transcribe_ui.storage.errors import StorageError
from transcribe_ui.storage.r2 import R2ObjectStore

# A GPU name with a bidi control and a line break, as a worker could write it.
TRICKY_GPU = "RTX\u202e A4500\nx"
# The same name once cleaned.
CLEAN_GPU = "RTX  A4500 x"
# The code of an unreachable R2.
UNREACHABLE = "r2_unreachable"


def _unlisted(monkeypatch: pytest.MonkeyPatch, prefix: str) -> None:
    """Make R2's listing of this prefix fail as an unreachable R2 does (other listings work)."""
    list_objects = R2ObjectStore.list_objects

    def failing(store: R2ObjectStore, wanted: str) -> tuple[object, ...]:  # noqa: WPS430 -- wraps the saved method
        if wanted == prefix:
            raise StorageError(UNREACHABLE, "list", "ConnectError")
        return list_objects(store, wanted)

    monkeypatch.setattr(R2ObjectStore, "list_objects", failing)


@pytest.fixture
def world(runs_world: RunsWorld) -> RunsWorld:
    """The cloud set up and the seeded batch uploaded, its manifest published."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return runs_world


@pytest.fixture
def run(world: RunsWorld) -> MultiQueueRun:
    """A multi-queue run on the three cheapest GPUs."""
    return MultiQueueRun.launched(world)


def test_single_pod_gpu_failure_is_worker_failed(world: RunsWorld) -> None:
    """A single pod that wrote only its failed report and ended: the run ends `worker_failed`, the GPU shown."""
    run_id = launch_run(world).run_id
    pod_id = pods_of(world)[0][0]
    refresh(world)
    write_failed(world, failed_report(run_id, pod_id, world.now()))
    end_pod(world, pod_id)
    refresh(world)
    status, payload = run_row(world, run_id)
    assert (status, payload.end_reason, [entry.pod_id for entry in payload.failed_pods]) == (
        "failed",
        "worker_failed",
        [pod_id],
    )


def test_single_pod_end_waits_for_the_failed_listing(world: RunsWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    """A gone single pod whose failed reports cannot be listed: the run stays open, then ends at the next refresh."""
    run_id = launch_run(world).run_id
    pod_id = pods_of(world)[0][0]
    refresh(world)
    write_failed(world, failed_report(run_id, pod_id, world.now()))
    end_pod(world, pod_id)
    _unlisted(monkeypatch, failed_pods_prefix(run_id))
    response = send(world, REFRESH)
    assert (response.status, run_row(world, run_id)[0]) == ("error", "running")
    monkeypatch.undo()
    refresh(world)
    status, payload = run_row(world, run_id)
    assert (status, payload.end_reason) == ("failed", "worker_failed")


def test_failed_gpu_name_is_cleaned_once(run: MultiQueueRun) -> None:
    """The GPU name a failed pod wrote is recorded without its control and bidi characters."""
    first = run.deploy(0)
    report = failed_report(run.run_id, first, run.world.now())
    tricky = report.diagnostic.model_copy(update={"gpu_name": TRICKY_GPU})
    write_failed(run.world, report.model_copy(update={"diagnostic": tricky}))
    run.later()
    assert [entry.diagnostic.gpu_name for entry in run.payload().failed_pods] == [CLEAN_GPU]


def test_recorded_report_is_not_read_again(run: MultiQueueRun, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed report recorded once is not read at the next refresh."""
    first = run.deploy(0)
    run.fail(first)
    run.later()
    key = pod_failure_key(run.run_id, first)
    reads: list[str] = []
    read = R2ObjectStore.read

    def counted(store: R2ObjectStore, wanted: str) -> bytes | None:  # noqa: WPS430 -- wraps the saved method
        reads.append(wanted)
        return read(store, wanted)

    monkeypatch.setattr(R2ObjectStore, "read", counted)
    run.later()
    assert key not in reads


def test_claim_read_when_failures_unlisted(run: MultiQueueRun, monkeypatch: pytest.MonkeyPatch) -> None:
    """The failed reports' listing failing does not keep the claim from being read and followed."""
    first = run.deploy(0)
    run.claim(first)
    run.report(TRANSCRIBING, first)
    _unlisted(monkeypatch, failed_pods_prefix(run.run_id))
    run.later()
    assert run.payload().claimed_pod_id == first


def test_claimant_followed_before_keeps_its_fields(run: MultiQueueRun) -> None:
    """A pod followed before it claimed keeps its first `RUNNING` sighting once its claim is read."""
    first = run.deploy(0)
    run.later()
    first_running = run.payload().first_running_at
    run.claim(first)
    run.report(TRANSCRIBING, first)
    run.later()
    payload = run.payload()
    assert (payload.claimed_pod_id, payload.first_running_at) == (first, first_running)
    assert first_running is not None
