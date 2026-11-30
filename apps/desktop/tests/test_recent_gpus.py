"""The GPUs kept for the next start (`remember`, `get_recent_gpus`) and what the run records of its GPUs.

`launch_worker` with `remember` keeps the checked GPUs (the cheapest included) once it answers with
a run; a question or an error keeps nothing, and a failed write is only logged. `get_recent_gpus`
answers the kept ids that are still candidates, without the database. The run's payload keeps the
checked candidates; its remaining time uses the speed factor of its GPU (plans/secure-gpus.md §6).
"""

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

import httpx
import pytest

from support.fakes import seeded_ports
from support.launch import A4000, A4500, A5000, LAUNCH, RTX4090, error_of, launch_on, ok_as, run_row, send, set_up_cloud
from support.runpod_api import Failure
from support.runs import OUTAGE, RunsWorld, seed_ready
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.routes import default_routes
from transcribe_ui.runpod.constants import QUEUED_POD_CANCELLED
from transcribe_ui.runs.constants import GPU_CANDIDATES, REFERENCE_SPEED_FACTOR
from transcribe_ui.runs.payloads import LaunchAttempt, RunPayload
from transcribe_ui.runs.responses import GetRecentGpusResponse, LaunchWorkerResponse

# The answer Runpod gives when the account has no balance (ends the launch at once).
NO_BALANCE = 402
# The answers Runpod gives for no access to a GPU's pool, and for a server error after a create took effect.
FORBIDDEN = 403
BAD_GATEWAY = 502
# Open brackets enough to exhaust the JSON reader's recursion.
NESTING = 100_000
# The path of the pod list and the pod create.
PODS_PATH = "/v2/pods"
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
    assert not _recent(ready)
    send(ready, LAUNCH, gpu_types=[A4000], remember=True)
    assert not _recent(ready)
    ready.cloud.settings.capacity = False
    launched = launch_on(ready, (RTX4090, A4000), remember=True)
    assert ok_as(launched, LaunchWorkerResponse).outcome == "queued"
    assert _recent(ready) == (A4500, A4000, RTX4090)


def test_a_refused_launch_keeps_nothing(ready: RunsWorld) -> None:
    """An error answer (Runpod refused; the run is `launch_failed`) writes nothing."""
    ready.cloud.api.fail("POST", "/v2/pods", Failure(status=NO_BALANCE))
    assert error_of(launch_on(ready, (A5000,), remember=True))[0] == "launch_refused"
    assert not _recent(ready)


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
    assert not ok_as(backend.execute_json('{"action": "get_recent_gpus"}'), GetRecentGpusResponse).gpu_types
    assert not ports.state.paths.database_file.exists()
    assert default_routes()["get_recent_gpus"].needs_database is False


def test_speed_factor_of_the_run(ready: RunsWorld) -> None:
    """The pod's GPU, else the step that created (or may have created) the pod or queued pod, else the first checked, else 1."""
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
    # The cheapest refused access, the answer of the queued A5000 lost: the lookup adopted its pod.
    forbidden = created.model_copy(update={"gpu_type_id": A4500, "http_status": 403, "queued": False})
    lost = created.model_copy(update={"http_status": None})
    adopted = unread.model_copy(update={"launch_attempts": (forbidden, lost), "gpu_candidates": (A4500, A5000)})
    assert adopted.speed_factor(gpus) == SPEEDS[A5000]
    first = unread.model_copy(update={"launch_attempts": (), "gpu_candidates": (A4000, A4500)})
    assert first.speed_factor(gpus) == SPEEDS[A4000]
    older = first.model_copy(update={"gpu_candidates": ()})
    assert older.speed_factor(gpus) == REFERENCE_SPEED_FACTOR


def test_speed_factor_after_a_server_error_adoption(ready: RunsWorld) -> None:
    """A 502 after the A5000's create took effect (the cheapest refused access): the pod is adopted, that step counts.

    A refused last step does not: the factor is then the first checked candidate's.
    """
    ready.cloud.api.fail("POST", PODS_PATH, Failure(status=FORBIDDEN), Failure(status_after=BAD_GATEWAY))
    launched = ok_as(launch_on(ready, (A5000,)), LaunchWorkerResponse)
    payload = run_row(ready, launched.run.run_id)[1]
    kept = [(step.gpu_type_id, step.http_status) for step in payload.launch_attempts]
    assert (launched.outcome, launched.adopted, kept) == ("pod", True, [(A4500, FORBIDDEN), (A5000, BAD_GATEWAY)])
    unread = payload.model_copy(update={"gpu_type_id": None})
    assert unread.speed_factor(GPU_CANDIDATES) == SPEEDS[A5000]
    refused = unread.model_copy(update={"launch_attempts": payload.launch_attempts[:1]})
    assert refused.speed_factor(GPU_CANDIDATES) == SPEEDS[A4500]


def test_a_stored_payload_without_the_new_fields_loads(ready: RunsWorld) -> None:
    """A run stored by an older version (no `gpu_candidates`, launch steps without `queued`) still loads."""
    run = ok_as(launch_on(ready, ()), LaunchWorkerResponse).run
    stored = run_row(ready, run.run_id)[1].model_dump(mode="json")
    del stored["gpu_candidates"]  # noqa: WPS420 -- a payload of an older version
    for step in stored["launch_attempts"]:
        del step["queued"]  # noqa: WPS420 -- a launch step of an older version
    loaded = RunPayload.model_validate(stored)
    assert (loaded.gpu_candidates, loaded.launch_attempts[0].queued) == ((), False)


def test_a_deeply_nested_file_answers_none(tmp_path: Path) -> None:
    """A corrupt file nested too deep for the JSON reader (`RecursionError`) answers none, not an error."""
    ports = seeded_ports(tmp_path / "state")
    kept_in = ports.state.paths.recent_gpus_file
    kept_in.parent.mkdir(parents=True, exist_ok=True)
    kept_in.write_text("[" * NESTING, encoding="utf-8")
    answered = Backend(ports).execute_json('{"action": "get_recent_gpus"}')
    assert not ok_as(answered, GetRecentGpusResponse).gpu_types


@dataclass(frozen=True)
class LostLookup:
    """After the pod request (whose answer is lost), the name lookup's pod list fails for every attempt."""

    world: RunsWorld

    def __call__(self, request: httpx.Request) -> None:
        """Make the pod list fail once the pod request has been sent."""
        if (request.method, request.url.path) == ("POST", PODS_PATH):
            self.world.cloud.api.fail("GET", PODS_PATH, *OUTAGE)


@dataclass(frozen=True)
class EndedAtLookup:
    """At the name lookup after a lost answer, the queued pod has been cancelled already."""

    world: RunsWorld

    def __call__(self, request: httpx.Request) -> None:
        """Mark every queued pod cancelled when the pod list is read."""
        if (request.method, request.url.path) == ("GET", PODS_PATH):
            queued = self.world.cloud.api.queued_pods
            for record in queued.records.values():
                record.body["status"] = QUEUED_POD_CANCELLED


def test_remember_after_an_unconfirmed_launch(ready: RunsWorld) -> None:
    """A lost answer whose lookup fails answers `unconfirmed`, a run: the checked GPUs are kept."""
    ready.cloud.api.fail("POST", PODS_PATH, Failure(lost_response=True))
    ready.cloud.settings.on_request = LostLookup(ready)
    launched = launch_on(ready, (A5000,), remember=True)
    ready.cloud.settings.on_request = None
    assert ok_as(launched, LaunchWorkerResponse).outcome == "unconfirmed"
    assert _recent(ready) == (A4500, A5000)


def test_remember_after_an_ended_launch(ready: RunsWorld) -> None:
    """A lost answer whose queued pod was found cancelled answers `ended`, a run: the checked GPUs are kept."""
    ready.cloud.settings.capacity = False
    ready.cloud.api.fail("POST", PODS_PATH, Failure(lost_response=True))
    ready.cloud.settings.on_request = EndedAtLookup(ready)
    launched = launch_on(ready, (), remember=True)
    ready.cloud.settings.on_request = None
    assert ok_as(launched, LaunchWorkerResponse).outcome == "ended"
    assert _recent(ready) == (A4500,)
