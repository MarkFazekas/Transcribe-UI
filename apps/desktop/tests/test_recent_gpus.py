"""The GPUs kept for the next start (`remember`, `get_recent_gpus`) and what the run records of its GPUs.

`launch_worker` with `remember` keeps the checked GPUs (the cheapest included) once it answers with
a run; a question or an error keeps nothing, and a failed write is only logged. `get_recent_gpus`
answers the kept ids that are still candidates, without the database. The run's payload keeps the
checked candidates; its remaining time uses the speed factor of its GPU (plans/secure-gpus.md §6).
"""

import json
import logging
from pathlib import Path
from types import MappingProxyType

import pytest

from support.fakes import seeded_ports
from support.launch import A4000, A4500, A5000, LAUNCH, RTX4090, error_of, launch_on, ok_as, run_row, send, set_up_cloud
from support.runpod_api import Failure
from support.runs import RunsWorld, seed_ready
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.routes import default_routes
from transcribe_ui.runs.constants import GPU_CANDIDATES, REFERENCE_SPEED_FACTOR
from transcribe_ui.runs.payloads import LaunchAttempt, RunPayload
from transcribe_ui.runs.responses import GetRecentGpusResponse, LaunchWorkerResponse

# The answer Runpod gives when the account has no balance (ends the launch at once).
NO_BALANCE = 402
# An id that is not a candidate.
UNKNOWN_GPU = "NVIDIA H100 80GB HBM3"
# The candidates' speed factors, by GPU type id.
SPEEDS = MappingProxyType({candidate.gpu_type_id: float(candidate.speed_factor) for candidate in GPU_CANDIDATES})


@pytest.fixture
def ready(runs_world: RunsWorld) -> RunsWorld:
    """The cloud set up and the seeded batch uploaded, its manifest published."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return runs_world


def _recent(world: RunsWorld) -> tuple[str, ...]:
    return ok_as(send(world, "get_recent_gpus"), GetRecentGpusResponse).gpu_types


def test_remember_keeps_the_checked_gpus(ready: RunsWorld) -> None:
    """A start with `remember` keeps the checked GPUs (the cheapest included); a question or an error does not."""
    assert _recent(ready) == ()
    send(ready, LAUNCH, gpu_types=[A4000], remember=True)
    assert _recent(ready) == ()
    ready.cloud.settings.capacity = False
    launched = launch_on(ready, (RTX4090, A4000), remember=True)
    assert ok_as(launched, LaunchWorkerResponse).outcome == "queued"
    assert _recent(ready) == (A4500, A4000, RTX4090)


def test_a_refused_launch_keeps_nothing(ready: RunsWorld) -> None:
    """An error answer (Runpod refused; the run is `launch_failed`) writes nothing."""
    ready.cloud.api.fail("POST", "/v2/pods", Failure(status=NO_BALANCE))
    assert error_of(launch_on(ready, (A5000,), remember=True))[0] == "launch_refused"
    assert _recent(ready) == ()


def test_a_failed_write_is_only_logged(ready: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """The file cannot be written (a folder in its place): the launch still answers with its run; the failure is logged."""
    kept_in = ready.ports.state.paths.recent_gpus_file
    kept_in.mkdir(parents=True)
    with caplog.at_level(logging.WARNING):
        launched = launch_on(ready, (), remember=True)
    assert ok_as(launched, LaunchWorkerResponse).outcome == "pod"
    assert "Cannot keep the checked GPUs" in caplog.text


def test_unknown_ids_are_dropped_without_database(tmp_path: Path) -> None:
    """Ids that are no longer candidates are left out; a broken file answers none; the database is never opened."""
    ports = seeded_ports(tmp_path / "state")
    backend = Backend(ports)
    kept_in = ports.state.paths.recent_gpus_file
    kept_in.parent.mkdir(parents=True, exist_ok=True)
    kept_in.write_text(json.dumps({"gpu_types": [A4500, UNKNOWN_GPU, A5000, A5000]}), encoding="utf-8")
    answered = backend.execute_json('{"action": "get_recent_gpus"}')
    assert ok_as(answered, GetRecentGpusResponse).gpu_types == (A4500, A5000)
    kept_in.write_text("not json", encoding="utf-8")
    assert ok_as(backend.execute_json('{"action": "get_recent_gpus"}'), GetRecentGpusResponse).gpu_types == ()
    assert not ports.state.paths.database_file.exists()
    assert default_routes()["get_recent_gpus"].needs_database is False


def test_speed_factor_of_the_run(ready: RunsWorld) -> None:
    """The pod's GPU, else the step that created the pod or queued pod, else the first checked, else 1."""
    run = ok_as(launch_on(ready, (A5000,)), LaunchWorkerResponse).run
    payload = run_row(ready, run.run_id)[1]
    gpus = GPU_CANDIDATES
    assert payload.speed_factor(gpus) == SPEEDS[A4500]
    created = LaunchAttempt.model_validate(
        {
            "gpu_type_id": A5000,
            "price_per_hour_usd": 0.27,
            "price_source": "catalog",
            "speed_factor": 1.0,
            "speed_source": "measured",
            "http_status": 202,
            "queued": True,
        },
    )
    unread = payload.model_copy(update={"gpu_type_id": None, "launch_attempts": (created,)})
    assert unread.speed_factor(gpus) == SPEEDS[A5000]
    first = unread.model_copy(update={"launch_attempts": (), "gpu_candidates": (A4000, A4500)})
    assert first.speed_factor(gpus) == SPEEDS[A4000]
    older = first.model_copy(update={"gpu_candidates": ()})
    assert older.speed_factor(gpus) == REFERENCE_SPEED_FACTOR


def test_a_stored_payload_without_the_new_fields_loads(ready: RunsWorld) -> None:
    """A run stored by an older version (no `gpu_candidates`, launch steps without `queued`) still loads."""
    run = ok_as(launch_on(ready, ()), LaunchWorkerResponse).run
    stored = run_row(ready, run.run_id)[1].model_dump(mode="json")
    del stored["gpu_candidates"]  # noqa: WPS420 -- a payload of an older version
    for step in stored["launch_attempts"]:
        del step["queued"]  # noqa: WPS420 -- a launch step of an older version
    loaded = RunPayload.model_validate(stored)
    assert (loaded.gpu_candidates, loaded.launch_attempts[0].queued) == ((), False)
