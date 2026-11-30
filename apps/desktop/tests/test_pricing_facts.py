"""The machine a run's pod got (plans/secure-gpus.md part A2, architecture §3.7 "Pricing log").

The run records the GPU type, the host's CUDA version, the data center and the price Runpod
bills from the first read of its pod that carries each. A list item may lack the host's facts,
so a running run whose `RUNNING` listed pod lacks one reads it by id, at most
`POD_FACT_READS_MAX` times; a run that follows another pod starts over. The fake serves every
fact on a read by id, and in the list and a create's answer unless a test drops them.
"""

from collections.abc import Callable
from datetime import timedelta
from types import MappingProxyType

import pytest
from pydantic import JsonValue

from support.launch import PODS, POST, launch, launch_run, pods_of, run_row, send, set_up_cloud
from support.monitor import LIST_RUNS, end_pod, refresh, refreshed_run
from support.pricing import GPU_NAME, PRICE_ONLY, RECORDED, facts, pod_body, reads_by_id
from support.runpod_api import FAKE_GPU_ID, Failure
from support.runs import RunsWorld, seed_ready
from transcribe_ui.runpod.wire import Pod, PodPage
from transcribe_ui.runs.constants import POD_FACT_READS_MAX
from transcribe_ui.runs.responses import ListRunsResponse
from transcribe_ui.state.models import RunRow

# Statuses of a by-id read: no access, and not found.
FORBIDDEN = 403
NOT_FOUND = 404
# Another GPU type, data center and CUDA version (a pod that replaced the first).
OTHER_GPU = "NVIDIA GeForce RTX 4090"
OTHER_DATA_CENTER = "US-TX-3"
OTHER_CUDA = "12.8"
# A pod status before the host is known.
STARTING = "STARTING"
# Payload fields this part added (a run stored by an older version has none of them).
NEW_FIELDS = (
    "gpu_type_id",
    "cuda_version",
    "data_center_id",
    "pod_price_per_hour_usd",
    "pod_fact_reads",
    "refreshed_before_running_at",
    "pricing_logged",
    "launch_attempts",
)
# The GPU field of a pod.
GPU = "gpu"
# A pod list item as Runpod could send it, without the machine's fields.
PLAIN_POD = MappingProxyType({"id": "pod1", "name": "a", "status": "RUNNING"})


@pytest.fixture
def world(runs_world: RunsWorld) -> RunsWorld:
    """The cloud set up and the seeded batch uploaded, its manifest published."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return runs_world


@pytest.fixture
def bare_pods(world: RunsWorld) -> RunsWorld:
    """The world where neither the pod list nor a create's answer carries the machine's fields."""
    world.cloud.settings.listed_pod_facts = ()
    world.cloud.settings.created_pod_facts = ()
    return world


def _reads_and_facts(world: RunsWorld, run_id: str) -> tuple[int, tuple[object, ...]]:
    """Return how often the run's pod was read by id, and the run's recorded facts."""
    return reads_by_id(world, pods_of(world)[0][0]), facts(world, run_id)


def test_one_read_by_id_when_the_list_lacks_the_facts(bare_pods: RunsWorld) -> None:
    """A create's answer and a list item without the facts: one read by id fills them, a later refresh reads none."""
    run_id = launch_run(bare_pods).run_id
    pod_id = pods_of(bare_pods)[0][0]
    assert facts(bare_pods, run_id) == PRICE_ONLY
    shown = refreshed_run(bare_pods, run_id)
    assert (facts(bare_pods, run_id), shown.gpu_name, reads_by_id(bare_pods, pod_id)) == (RECORDED, GPU_NAME, 1)
    refresh(bare_pods)
    assert (reads_by_id(bare_pods, pod_id), run_row(bare_pods, run_id)[1].pod_fact_reads) == (1, 1)


def test_create_answer_with_only_the_gpu(world: RunsWorld) -> None:
    """A create's answer with the GPU but not the host, a list without either: a read by id gives the host."""
    world.cloud.settings.created_pod_facts = ("gpu",)
    world.cloud.settings.listed_pod_facts = ()
    run_id = launch_run(world).run_id
    assert facts(world, run_id)[:2] == (FAKE_GPU_ID, None)
    refresh(world)
    assert (facts(world, run_id), reads_by_id(world, pods_of(world)[0][0])) == (RECORDED, 1)


def test_listed_facts_need_no_read_by_id(world: RunsWorld) -> None:
    """A list item with the facts fills them without a read by id."""
    world.cloud.settings.created_pod_facts = ()
    run_id = launch_run(world).run_id
    assert facts(world, run_id) == PRICE_ONLY
    shown = refreshed_run(world, run_id)
    assert (facts(world, run_id), shown.gpu_name, reads_by_id(world, pods_of(world)[0][0])) == (RECORDED, GPU_NAME, 0)


def test_create_answer_with_the_facts_records_them(world: RunsWorld) -> None:
    """A create's answer that carries the facts records them at once."""
    assert facts(world, launch_run(world).run_id) == RECORDED


def test_no_read_by_id_before_the_pod_runs(bare_pods: RunsWorld) -> None:
    """A pod not `RUNNING` yet has no host: it is not read by id until it runs."""
    run_id = launch_run(bare_pods).run_id
    pod_id = pods_of(bare_pods)[0][0]
    pod_body(bare_pods, pod_id)["status"] = STARTING
    refresh(bare_pods)
    assert _reads_and_facts(bare_pods, run_id) == (0, PRICE_ONLY)
    pod_body(bare_pods, pod_id)["status"] = "RUNNING"
    refresh(bare_pods)
    assert _reads_and_facts(bare_pods, run_id) == (1, RECORDED)


def test_failed_read_by_id_is_tried_again(bare_pods: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """A read by id that fails is logged and does not fail the refresh; the next refresh reads again."""
    run_id = launch_run(bare_pods).run_id
    pod_id = pods_of(bare_pods)[0][0]
    bare_pods.cloud.api.fail("GET", f"{PODS}/{pod_id}", Failure(status=FORBIDDEN))
    shown = refreshed_run(bare_pods, run_id)
    assert (shown.run.status, shown.gpu_name, facts(bare_pods, run_id)) == ("running", None, PRICE_ONLY)
    assert any("by id failed" in record.getMessage() for record in caplog.records)
    refresh(bare_pods)
    assert _reads_and_facts(bare_pods, run_id) == (2, RECORDED)


def test_reads_by_id_are_capped(bare_pods: RunsWorld) -> None:
    """Failed, missing (404) and unreadable reads all count: after `POD_FACT_READS_MAX` no more are made."""
    run_id = launch_run(bare_pods).run_id
    pod_id = pods_of(bare_pods)[0][0]
    failures = (Failure(status=FORBIDDEN), Failure(status=NOT_FOUND), Failure(garbled_body=True))
    bare_pods.cloud.api.fail("GET", f"{PODS}/{pod_id}", *failures)
    for _ in range(POD_FACT_READS_MAX + 2):
        shown = refreshed_run(bare_pods, run_id)
    assert (shown.run.status, facts(bare_pods, run_id)) == ("running", PRICE_ONLY)
    assert (reads_by_id(bare_pods, pod_id), run_row(bare_pods, run_id)[1].pod_fact_reads) == (3, POD_FACT_READS_MAX)


def _created(world: RunsWorld) -> str:
    return launch_run(world).run_id


def _adopted_by_name(world: RunsWorld) -> str:
    """The create's answer is lost: the lookup by name adopts the pod."""
    world.cloud.api.fail(POST, PODS, Failure(lost_response=True))
    launched = launch(world)
    assert (launched.outcome, launched.adopted) == ("pod", True)
    return launched.run.run_id


def _deployed_from_the_queue(world: RunsWorld) -> str:
    """No capacity: the run waits in the queue, whose pod deploys later."""
    world.cloud.settings.capacity = False
    world.cloud.settings.deploy_after = timedelta(minutes=5)
    launched = launch(world)
    assert launched.outcome == "queued"
    world.cloud.clock.advance(timedelta(minutes=6))
    return launched.run.run_id


@pytest.mark.parametrize("started", [_created, _adopted_by_name, _deployed_from_the_queue])
def test_every_path_to_running_records_the_facts(bare_pods: RunsWorld, started: Callable[[RunsWorld], str]) -> None:
    """A created pod, a pod adopted by its name and a queued pod's deployed pod: the refresh records the facts."""
    run_id = started(bare_pods)
    shown = refreshed_run(bare_pods, run_id)
    assert (shown.run.status, facts(bare_pods, run_id), shown.gpu_name) == ("running", RECORDED, GPU_NAME)


def test_first_read_wins(world: RunsWorld) -> None:
    """A later read of the same pod with other facts does not overwrite the recorded ones."""
    run_id = launch_run(world).run_id
    body = pod_body(world, pods_of(world)[0][0])
    body.update(cudaVersion=OTHER_CUDA, dataCenterId=OTHER_DATA_CENTER)
    refresh(world)
    assert facts(world, run_id) == RECORDED


def test_another_pod_starts_over(world: RunsWorld) -> None:
    """A run that follows another pod under its name records that pod's facts, none of the first one's."""
    run = launch_run(world)
    end_pod(world, pods_of(world)[0][0])
    other = world.cloud.api.pods.add(run.pod_name)
    other.update({GPU: {"id": OTHER_GPU}, "cudaVersion": OTHER_CUDA, "dataCenterId": OTHER_DATA_CENTER, "cost": None})
    shown = refreshed_run(world, run.run_id)
    assert (shown.run.pod_id, shown.gpu_name) == (other["id"], OTHER_GPU)
    assert facts(world, run.run_id) == (OTHER_GPU, OTHER_CUDA, OTHER_DATA_CENTER, None)


def test_stored_payload_without_the_new_fields_loads(world: RunsWorld) -> None:
    """A run stored by an older version (none of the new fields) still loads and lists, with the defaults."""
    run_id = launch_run(world).run_id
    with world.ports.state.session() as session:
        row = session.get(RunRow, run_id)
        assert row is not None
        row.payload = {key: stored for key, stored in row.payload.items() if key not in NEW_FIELDS}
    payload = run_row(world, run_id)[1]
    assert (payload.gpu_type_id, payload.pod_fact_reads, payload.pricing_logged) == (None, 0, False)
    assert payload.launch_attempts == ()
    listed = send(world, LIST_RUNS)
    assert isinstance(listed, ListRunsResponse), listed
    assert [run.gpu_name for run in listed.runs] == [None]


@pytest.mark.parametrize(
    "odd",
    [
        {GPU: FAKE_GPU_ID},
        {GPU: [FAKE_GPU_ID]},
        {GPU: {"id": 5000}},
        {"cudaVersion": {"major": 12}},
        {"dataCenterId": True},
        {"cudaVersion": None, GPU: None},
    ],
)
def test_odd_machine_fields_read_as_missing(odd: dict[str, JsonValue]) -> None:
    """A machine field of another shape reads as missing; the pod and the list still parse."""
    listed_item = {**PLAIN_POD, **odd}
    page = PodPage.model_validate({"pods": [listed_item]})
    pod = page.pods[0]
    assert (pod.pod_id, pod.cuda_version, pod.data_center_id) == ("pod1", None, None)
    assert pod.gpu_type_id in {None, "5000"}


def test_numeric_cuda_version_reads_as_text() -> None:
    """A CUDA version sent as a number reads as its text; a GPU id is kept."""
    pod = Pod.model_validate({**PLAIN_POD, GPU: {"id": FAKE_GPU_ID, "count": 1}, "cudaVersion": 12.8})
    assert (pod.gpu_type_id, pod.cuda_version) == (FAKE_GPU_ID, "12.8")
