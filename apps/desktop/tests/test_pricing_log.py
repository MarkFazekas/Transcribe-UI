"""The desktop's pricing log (plans/secure-gpus.md part A2, architecture §3.7 "Pricing log").

The run records the machine its pod got (GPU type, host CUDA version, data center, the price
Runpod bills) from the first pod read that carries each fact; a list item may lack them, so a
running run reads its pod by id once. Each pod request of the launch is kept in
`launch_attempts` and logged as a `launch step:` line; the first worker log kept for a run logs
its `pricing summary:` line, once. The fake API serves the facts on a read by id always, and in
the list and the create's answer unless a test turns them off.
"""

import logging
import shlex
from collections.abc import Callable
from datetime import timedelta
from types import MappingProxyType

import pytest

from support.batches import FILM_SECONDS, FIRST_BATCH_ID
from support.launch import (
    PODS,
    POST,
    TERMINATE,
    error_code,
    launch,
    launch_confirmed,
    launch_run,
    pods_of,
    run_ids,
    run_row,
    send,
    set_up_cloud,
)
from support.monitor import (
    LIST_RUNS,
    end_pod,
    refresh,
    refreshed_run,
    write_done,
    write_log,
    write_result,
    write_status,
)
from support.runpod_api import FAKE_CUDA_VERSION, FAKE_DATA_CENTER, FAKE_GPU_ID, FAKE_GPU_PRICE, Failure
from support.runs import RunsWorld, seed_ready
from transcribe_ui.media.constants import FAKE_DEFAULT_DURATION_S
from transcribe_ui.runs.payloads import LaunchAttempt, RunPayload
from transcribe_ui.runs.responses import ListRunsResponse
from transcribe_ui.runs.worker_logs import worker_log_path
from transcribe_ui.state.models import RunRow

# Loggers of the launch steps and of the summary.
STEP_LOGGER = "transcribe_ui.runs.pricing"
SUMMARY_LOGGER = "transcribe_ui.runs.pricing_summary"
# Prefixes of the two lines.
STEP_PREFIX = "launch step: "
SUMMARY_PREFIX = "pricing summary: "
# The machine's facts as the fake serves them: GPU type, CUDA version, data center, price.
RECORDED = (FAKE_GPU_ID, FAKE_CUDA_VERSION, FAKE_DATA_CENTER, FAKE_GPU_PRICE)
# Only the price: what the answer to a create gives without the machine's fields.
PRICE_ONLY = (None, None, None, FAKE_GPU_PRICE)
# The display name of the fake's GPU.
GPU_NAME = "RTX A5000"
# Item ids of the seeded batch (the film and the podcast).
FILM_ID = "01JDZZZZZZZZZZZZZZZZZZZZ01"
PODCAST_ID = "01JDZZZZZZZZZZZZZZZZZZZZ02"
# From the pod's creation to the refresh that first reads it `RUNNING`, and on to its end.
STARTUP = timedelta(minutes=2)
WORK = timedelta(minutes=10)
# The launch step's fields with the fake's catalog price (only the status differs).
STEP_FIELDS = MappingProxyType(
    {
        "step": "1",
        "gpu": FAKE_GPU_ID,
        "price": "0.27",
        "price_source": "catalog",
        "speed_factor": "1.0",
        "speed_source": "measured",
        "per_100h_usd": "0.842",
    },
)
# Statuses Runpod answers: no access, and a refused request.
FORBIDDEN = 403
REFUSED = 400
# Payload fields this part added (a run stored by an older version has none of them).
NEW_FIELDS = (
    "gpu_type_id",
    "cuda_version",
    "data_center_id",
    "pod_price_per_hour_usd",
    "pod_read_by_id",
    "launch_attempts",
)


@pytest.fixture
def world(runs_world: RunsWorld, caplog: pytest.LogCaptureFixture) -> RunsWorld:
    """The cloud set up and the seeded batch uploaded, its manifest published; INFO records captured."""
    caplog.set_level(logging.INFO)
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return runs_world


@pytest.fixture
def bare_pods(world: RunsWorld) -> RunsWorld:
    """The world where neither the pod list nor a create's answer carries the machine's fields."""
    world.cloud.settings.pod_facts_listed = False
    world.cloud.settings.pod_facts_created = False
    return world


def _facts(world: RunsWorld, run_id: str) -> tuple[object, ...]:
    payload = run_row(world, run_id)[1]
    return (payload.gpu_type_id, payload.cuda_version, payload.data_center_id, payload.pod_price_per_hour_usd)


def _reads_by_id(world: RunsWorld, pod_id: str) -> int:
    return world.cloud.api.count("GET", f"{PODS}/{pod_id}")


def _lines(caplog: pytest.LogCaptureFixture, logger: str, prefix: str) -> list[dict[str, str]]:
    """Return the logger's lines with the prefix, each as its `key=value` pairs."""
    messages = [record.getMessage() for record in caplog.records if record.name == logger]
    return [_pairs(message.removeprefix(prefix)) for message in messages if message.startswith(prefix)]


def _pairs(text: str) -> dict[str, str]:
    """Return the `key=value` pairs of a line (quoted values unquoted)."""
    return dict(pair.split("=", 1) for pair in shlex.split(text))


def test_read_by_id_once_when_the_list_lacks_the_facts(bare_pods: RunsWorld) -> None:
    """A create's answer and a list item without the facts: one read by id fills them, a later refresh reads none."""
    run_id = launch_run(bare_pods).run_id
    pod_id = pods_of(bare_pods)[0][0]
    assert _facts(bare_pods, run_id) == PRICE_ONLY
    shown = refreshed_run(bare_pods, run_id)
    assert (_facts(bare_pods, run_id), shown.gpu_name, _reads_by_id(bare_pods, pod_id)) == (RECORDED, GPU_NAME, 1)
    refresh(bare_pods)
    assert (_reads_by_id(bare_pods, pod_id), run_row(bare_pods, run_id)[1].pod_read_by_id) == (1, True)


def test_listed_facts_need_no_read_by_id(world: RunsWorld) -> None:
    """A list item with the facts fills them without a read by id."""
    world.cloud.settings.pod_facts_created = False
    run_id = launch_run(world).run_id
    pod_id = pods_of(world)[0][0]
    assert _facts(world, run_id) == PRICE_ONLY
    shown = refreshed_run(world, run_id)
    assert (_facts(world, run_id), shown.gpu_name, _reads_by_id(world, pod_id)) == (RECORDED, GPU_NAME, 0)


def test_create_answer_with_the_facts_records_them(world: RunsWorld) -> None:
    """A create's answer that carries the facts records them at once."""
    run_id = launch_run(world).run_id
    assert _facts(world, run_id) == RECORDED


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
    assert (shown.run.status, _facts(bare_pods, run_id), shown.gpu_name) == ("running", RECORDED, GPU_NAME)


def test_failed_read_by_id_is_tried_again(bare_pods: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """A read by id that fails is logged and does not fail the refresh; the next refresh reads again."""
    run_id = launch_run(bare_pods).run_id
    pod_id = pods_of(bare_pods)[0][0]
    bare_pods.cloud.api.fail("GET", f"{PODS}/{pod_id}", Failure(status=FORBIDDEN))
    shown = refreshed_run(bare_pods, run_id)
    assert (shown.run.status, shown.gpu_name, _facts(bare_pods, run_id)) == ("running", None, PRICE_ONLY)
    assert any("by id failed" in record.getMessage() for record in caplog.records)
    refresh(bare_pods)
    assert (_facts(bare_pods, run_id), _reads_by_id(bare_pods, pod_id)) == (RECORDED, 2)


def test_stored_payload_without_the_new_fields_loads(world: RunsWorld) -> None:
    """A run stored by an older version (none of the new fields) still loads and lists, with the defaults."""
    run_id = launch_run(world).run_id
    with world.ports.state.session() as session:
        row = session.get(RunRow, run_id)
        assert row is not None
        row.payload = {key: stored for key, stored in row.payload.items() if key not in NEW_FIELDS}
    payload = run_row(world, run_id)[1]
    assert (payload.gpu_type_id, payload.pod_read_by_id, payload.launch_attempts) == (None, False, ())
    listed = send(world, LIST_RUNS)
    assert isinstance(listed, ListRunsResponse), listed
    assert [run.gpu_name for run in listed.runs] == [None]


@pytest.mark.parametrize(
    ("capacity", "refused", "status"),
    [(True, False, 201), (False, False, 202), (True, True, 400)],
)
def test_launch_step_kept_and_logged(
    world: RunsWorld,
    caplog: pytest.LogCaptureFixture,
    *,
    capacity: bool,
    refused: bool,
    status: int,
) -> None:
    """The pod request is kept in `launch_attempts` and logged with the plan's price, the speed and the status."""
    world.cloud.settings.capacity = capacity
    if refused:
        world.cloud.api.fail(POST, PODS, Failure(status=status))
    launched = launch_confirmed(world)
    assert (launched.status, refused) in {("ok", False), ("error", True)}, launched
    run_id = run_ids(world)[0]
    assert run_row(world, run_id)[1].launch_attempts == (_attempt(status),)
    expected = {"run_id": run_id, **STEP_FIELDS, "http_status": str(status)}
    assert _lines(caplog, STEP_LOGGER, STEP_PREFIX) == [expected]


def _attempt(status: int) -> LaunchAttempt:
    """Return the launch step on the fake's GPU at its catalog price, answered with this status."""
    return LaunchAttempt(
        gpu_type_id=FAKE_GPU_ID,
        price_per_hour_usd=FAKE_GPU_PRICE,
        price_source="catalog",
        speed_factor=1.0,
        speed_source="measured",
        http_status=status,
    )


def _started_run(world: RunsWorld) -> str:
    """Launch, and read the pod `RUNNING` after the start-up."""
    run_id = launch_run(world).run_id
    world.cloud.clock.advance(STARTUP)
    refresh(world)
    return run_id


def _finished_run(world: RunsWorld) -> str:
    """Run the seeded batch: the pod read `RUNNING` after the start-up, both jobs done, the pod gone after the work."""
    run_id = _started_run(world)
    write_result(world.store, FIRST_BATCH_ID, FILM_ID, run_id, world.now())
    write_result(world.store, FIRST_BATCH_ID, PODCAST_ID, run_id, world.now(), status="no_speech")
    write_done(world.store, FIRST_BATCH_ID, run_id, world.now())
    world.cloud.clock.advance(WORK)
    write_status(world.store, run_id, "finished", world.now(), done_jobs=2)
    write_log(world.store, run_id)
    end_pod(world, pods_of(world)[0][0])
    return run_id


def test_summary_of_a_finished_run(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """The run's first kept log logs its summary: the machine, the prices, the times, the cost, the results, the pace."""
    run_id = _finished_run(world)
    refresh(world)
    payload: RunPayload = run_row(world, run_id)[1]
    assert (payload.objects_collected, payload.end_reason) == (True, "worker_finished")
    audio_s = FILM_SECONDS + FAKE_DEFAULT_DURATION_S
    expected = {
        "run_id": run_id,
        "gpu": FAKE_GPU_ID,
        "dc": FAKE_DATA_CENTER,
        "cuda": FAKE_CUDA_VERSION,
        "plan_price": "0.27",
        "price_source": "catalog",
        "pod_price": "0.27",
        "startup_approx_s": "120.0",
        "pod_s": "720.0",
        "cost_usd": "0.05",
        "jobs": "2",
        "audio_s": f"{audio_s:.1f}",
        "wall_pace": f"{audio_s / WORK.total_seconds():.2f}",
        "speed_factor": "1.0",
        "worker_log": str(worker_log_path(world.ports.state.paths.log_dir, run_id)),
    }
    assert _lines(caplog, SUMMARY_LOGGER, SUMMARY_PREFIX) == [expected]


def test_no_summary_without_a_pod(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """A launch that created nothing logs no summary, even when a log is kept under its run id."""
    world.cloud.api.fail(POST, PODS, Failure(status=REFUSED))
    assert error_code(launch_confirmed(world)) == "launch_refused"
    run_id = run_ids(world)[0]
    write_log(world.store, run_id)
    refresh(world)
    assert worker_log_path(world.ports.state.paths.log_dir, run_id).is_file()
    assert not _lines(caplog, SUMMARY_LOGGER, SUMMARY_PREFIX)


def test_no_second_summary_for_a_stragglers_log(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """A straggler's log collected later (`worker-<run_id>-2.log`) logs no second summary."""
    run = launch_run(world)
    write_log(world.store, run.run_id)
    end_pod(world, pods_of(world)[0][0])
    refresh(world)
    straggler = world.cloud.api.pods.add(run.pod_name)
    write_log(world.store, run.run_id, "straggler started\n")
    send(world, TERMINATE, pod_id=straggler["id"], confirm=True)
    refresh(world)
    assert (world.ports.state.paths.log_dir / f"worker-{run.run_id}-2.log").is_file()
    assert [line["run_id"] for line in _lines(caplog, SUMMARY_LOGGER, SUMMARY_PREFIX)] == [run.run_id]


def test_summary_without_launch_steps(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """A run without `launch_attempts` takes the plan's price from its estimate; its speed factor is unknown."""
    run_id = launch_run(world).run_id
    with world.ports.state.session() as session:
        row = session.get(RunRow, run_id)
        assert row is not None
        row.payload = {**row.payload, "launch_attempts": []}
    write_log(world.store, run_id)
    end_pod(world, pods_of(world)[0][0])
    refresh(world)
    line = _lines(caplog, SUMMARY_LOGGER, SUMMARY_PREFIX)[0]
    assert (line["plan_price"], line["price_source"], line["speed_factor"]) == ("0.27", "catalog", "unknown")
