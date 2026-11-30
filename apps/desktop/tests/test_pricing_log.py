"""The desktop's pricing lines (plans/secure-gpus.md part A2, architecture §3.7 "Pricing log").

Each pod request of the launch that was sent is kept in `launch_attempts`, in the same write as
its outcome, and logged as a `launch step:` line. A run that had a pod logs its `pricing
summary:` line once, at its collection, whether or not its worker wrote a log; a failure to
build it never fails the collection.
"""

import logging
from datetime import timedelta
from types import MappingProxyType

import pytest

from support.batches import FILM_SECONDS, FIRST_BATCH_ID
from support.launch import (
    PODS,
    POST,
    TERMINATE,
    CancelWhen,
    error_code,
    launch_confirmed,
    launch_run,
    launch_with,
    pods_of,
    posts,
    run_ids,
    run_row,
    send,
    set_up_cloud,
    write_foreign,
)
from support.monitor import (
    FailingDeletes,
    end_pod,
    refresh,
    write_done,
    write_log,
    write_result,
    write_status,
)
from support.pricing import STEP_LOGGER, STEP_PREFIX, SUMMARY_LOGGER, SUMMARY_PREFIX, logged_lines, pod_body
from support.runpod_api import FAKE_CUDA_VERSION, FAKE_DATA_CENTER, FAKE_GPU_ID, FAKE_GPU_PRICE, Failure
from support.runs import RunsWorld, seed_ready, set_run_status
from transcribe_ui.api.constants import ERROR_CANCELLED
from transcribe_ui.media.constants import FAKE_DEFAULT_DURATION_S
from transcribe_ui.runs import pricing_summary
from transcribe_ui.runs.collect import collect_run_objects
from transcribe_ui.runs.payloads import LaunchAttempt
from transcribe_ui.runs.pricing import log_line
from transcribe_ui.runs.worker_logs import worker_log_path
from transcribe_ui.state.models import RunRow

# Item ids of the seeded batch (the film and the podcast).
FILM_ID = "01JDZZZZZZZZZZZZZZZZZZZZ01"
PODCAST_ID = "01JDZZZZZZZZZZZZZZZZZZZZ02"
# From the pod's creation to the refresh that first reads it `RUNNING`, and on to its end.
STARTUP = timedelta(minutes=2)
WORK = timedelta(minutes=10)
# The launch step's fields with the fake's catalog price (only the status differs): the cheapest
# GPU (the RTX A4500 at $0.25/h, derived speed 0.93), the only step of a launch on it alone, queued.
STEP_FIELDS = MappingProxyType(
    {
        "step": "1",
        "gpu": FAKE_GPU_ID,
        "price": "0.25",
        "price_source": "catalog",
        "speed_factor": "0.93",
        "speed_source": "derived",
        "per_100h_usd": "0.836",
        "queue": "true",
    },
)
# A refused request.
REFUSED = 400
# The speed factor of the fake's GPU, the RTX A4500 (`docs/gpus.md`, derived).
FAKE_GPU_SPEED = 0.93
# Between the refresh that read the pod starting and the one that read it running.
GAP = timedelta(minutes=0.5)
# Values that need quoting in a line, and how they are written.
QUOTED = MappingProxyType(
    {
        "plain": ("x", "x"),
        "space": ("a b", '"a b"'),
        "quote": ('a"b', r'"a\"b"'),
        "equals": ("a=b", '"a=b"'),
        "newline": ("a\nb", r'"a\nb"'),
        "empty": ("", '""'),
    },
)


@pytest.fixture
def world(runs_world: RunsWorld, caplog: pytest.LogCaptureFixture) -> RunsWorld:
    """The cloud set up and the seeded batch uploaded, its manifest published; INFO records captured."""
    caplog.set_level(logging.INFO)
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return runs_world


def _summaries(caplog: pytest.LogCaptureFixture) -> list[dict[str, str]]:
    return logged_lines(caplog, SUMMARY_LOGGER, SUMMARY_PREFIX)


def _ended(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> list[dict[str, str]]:
    """End the run's pod, refresh (the run ends and is collected); return the summaries logged so far."""
    end_pod(world, pods_of(world)[0][0])
    refresh(world)
    return _summaries(caplog)


def _broken(*_args: object) -> None:
    raise RuntimeError


def _attempt(status: int | None, created: tuple[str | None, str | None]) -> LaunchAttempt:
    """Return the launch step on the fake's GPU at its catalog price, answered with this status (`created`: its pod and queued pod)."""
    pod_id, queued_pod_id = created
    return LaunchAttempt(
        gpu_type_id=FAKE_GPU_ID,
        price_per_hour_usd=FAKE_GPU_PRICE,
        price_source="catalog",
        speed_factor=FAKE_GPU_SPEED,
        speed_source="derived",
        http_status=status,
        queued=True,
        pod_id=pod_id,
        queued_pod_id=queued_pod_id,
    )


@pytest.mark.parametrize(
    ("capacity", "failure", "status"),
    [
        (True, None, 201),
        (False, None, 202),
        (True, Failure(status=REFUSED), REFUSED),
        (True, Failure(lost_response=True), None),
    ],
)
def test_launch_step_kept_and_logged(
    world: RunsWorld,
    caplog: pytest.LogCaptureFixture,
    *,
    capacity: bool,
    failure: Failure | None,
    status: int | None,
) -> None:
    """The sent request is kept in `launch_attempts` and logged with the plan's price, the speed and the status."""
    world.cloud.settings.capacity = capacity
    if failure is not None:
        world.cloud.api.fail(POST, PODS, failure)
    launch_confirmed(world)
    run_id = run_ids(world)[0]
    payload = run_row(world, run_id)[1]
    # Only an answer names what it created (a lost one does not, though the lookup adopted it).
    pod_id = payload.pod_id if status else None
    queued_pod_id = payload.queued_pod_id if status else None
    assert payload.launch_attempts == (_attempt(status, (pod_id, queued_pod_id)),)
    expected = {"run_id": run_id, **STEP_FIELDS, "http_status": "unknown" if status is None else str(status)}
    expected["queued_pod_id"] = queued_pod_id or "unknown"
    assert logged_lines(caplog, STEP_LOGGER, STEP_PREFIX) == [expected]


def test_nothing_sent_keeps_and_logs_no_step(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """A launch cancelled before its pod request was sent keeps no `launch_attempts` and logs no `launch step:` line."""
    code = launch_with(world, CancelWhen(lambda: bool(run_ids(world))))
    payload = run_row(world, run_ids(world)[0])[1]
    assert (code, posts(world), payload.launch_attempts) == (ERROR_CANCELLED, 0, ())
    assert not logged_lines(caplog, STEP_LOGGER, STEP_PREFIX)


def test_line_quoting() -> None:
    """A value with white space, a quote, `=` or a control character is quoted; an unknown one is `unknown`."""
    pairs = [(key, raw) for key, (raw, _written) in QUOTED.items()]
    written = " ".join(f"{key}={text}" for key, (_raw, text) in QUOTED.items())
    assert log_line("p:", [*pairs, ("none", None), ("number", 0.5)]) == f"p: {written} none=unknown number=0.5"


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
    """The run's summary: the machine, the prices, the times, the cost, the results, the pace, the kept log."""
    run_id = _finished_run(world)
    refresh(world)
    payload = run_row(world, run_id)[1]
    assert (payload.objects_collected, payload.end_reason, payload.pricing_logged) == (True, "worker_finished", True)
    audio_s = FILM_SECONDS + FAKE_DEFAULT_DURATION_S
    expected = {
        "run_id": run_id,
        "gpu": FAKE_GPU_ID,
        "dc": FAKE_DATA_CENTER,
        "cuda": FAKE_CUDA_VERSION,
        "plan_price": "0.25",
        "price_source": "catalog",
        "pod_price": "0.25",
        "startup_approx_s": "120.0",
        "refresh_gap_s": "120.0",
        "pod_s": "720.0",
        "cost_usd": "0.05",
        "jobs": "2",
        "audio_s": f"{audio_s:.1f}",
        "unknown_batches": "0",
        "wall_pace": f"{audio_s / WORK.total_seconds():.2f}",
        "speed_factor": "0.93",
        "queued_gpus": "",
        "losers": "0",
        "loser_cost_usd": "0",
        "released": "",
        "worker_log": str(worker_log_path(world.ports.state.paths.log_dir, run_id)),
    }
    assert _summaries(caplog) == [expected]


def test_refresh_gap_from_the_refresh_before(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """The start-up is as approximate as the time between the refresh before the first `RUNNING` read and it."""
    run_id = launch_run(world).run_id
    pod_id = pods_of(world)[0][0]
    pod_body(world, pod_id)["status"] = "STARTING"
    world.cloud.clock.advance(STARTUP)
    refresh(world)
    pod_body(world, pod_id)["status"] = "RUNNING"
    world.cloud.clock.advance(GAP)
    refresh(world)
    write_log(world.store, run_id)
    line = _ended(world, caplog)[0]
    assert (line["startup_approx_s"], line["refresh_gap_s"]) == ("150.0", "30.0")


def test_summary_without_a_worker_log(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """A run whose worker wrote no log (killed early) still logs its summary, with the log unknown."""
    run_id = _started_run(world)
    assert [(line["run_id"], line["worker_log"], line["jobs"]) for line in _ended(world, caplog)] == [
        (run_id, "unknown", "0"),
    ]


def test_foreign_batches_leave_the_pace_unknown(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """With covered batches of another computer the results here are only a part: the wall pace is unknown."""
    write_foreign(world.store)
    _started_run(world)
    line = _ended(world, caplog)[0]
    assert (line["unknown_batches"], line["wall_pace"]) == ("1", "unknown")


def test_no_summary_without_a_pod(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """A launch that created nothing logs no summary, even when a log is kept under its run id."""
    world.cloud.api.fail(POST, PODS, Failure(status=REFUSED))
    assert error_code(launch_confirmed(world)) == "launch_refused"
    run_id = run_ids(world)[0]
    write_log(world.store, run_id)
    assert collect_run_objects(world.ports.state, world.store, world.now()) == (run_id,)
    assert worker_log_path(world.ports.state.paths.log_dir, run_id).is_file()
    assert not _summaries(caplog)


def test_no_second_summary_for_a_stragglers_log(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """A straggler's log collected later (`worker-<run_id>-2.log`) logs no second summary."""
    run = launch_run(world)
    write_log(world.store, run.run_id)
    assert len(_ended(world, caplog)) == 1
    straggler = world.cloud.api.pods.add(run.pod_name)
    write_log(world.store, run.run_id, "straggler started\n")
    send(world, TERMINATE, pod_id=straggler["id"], confirm=True)
    refresh(world)
    assert (world.ports.state.paths.log_dir / f"worker-{run.run_id}-2.log").is_file()
    assert [line["run_id"] for line in _summaries(caplog)] == [run.run_id]


def test_no_second_summary_for_a_retried_collection(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """A collection that fails after the summary (a delete) and is retried logs no second summary."""
    run_id = launch_run(world).run_id
    write_log(world.store, run_id)
    set_run_status(world, "cancelled", run_id)
    assert not collect_run_objects(world.ports.state, FailingDeletes(), world.now())
    refresh(world)
    assert run_row(world, run_id)[1].objects_collected
    assert [line["run_id"] for line in _summaries(caplog)] == [run_id]


def test_failed_summary_does_not_fail_the_collection(
    world: RunsWorld,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A summary that cannot be built is logged as a warning; the run is collected all the same."""
    monkeypatch.setattr(pricing_summary, "followed_jobs", _broken)
    run_id = launch_run(world).run_id
    assert (_ended(world, caplog), run_row(world, run_id)[1].objects_collected) == ([], True)
    assert any("could not be built" in record.getMessage() for record in caplog.records)


def test_summary_without_launch_steps(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """A run without `launch_attempts` takes the plan's price from its estimate; its speed factor is unknown."""
    run_id = launch_run(world).run_id
    with world.ports.state.session() as session:
        row = session.get(RunRow, run_id)
        assert row is not None
        row.payload = {**row.payload, "launch_attempts": []}
    line = _ended(world, caplog)[0]
    assert (line["plan_price"], line["price_source"], line["speed_factor"]) == ("0.25", "catalog", "unknown")
