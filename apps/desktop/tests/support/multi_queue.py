"""Helpers of the multi-queue run tests (plans/secure-gpus.md §5a): queued pods that deploy, claims, failed GPUs.

The worker's side is simulated in moto as the worker writes it: a pod whose GPU self-test passed
claims the run and writes its `status.json`; a pod whose GPU failed writes only its own
`failed-<pod_id>.json` and `.log`. Nothing talks to a real worker or Runpod. `MultiQueueRun`
bundles one launched multi-queue run with the steps the tests take on it.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

from support.launch import ORDERED, launch_on, ok_as, pods_of, run_row
from support.monitor import end_pod, refresh, refreshed_run, run_objects
from support.runpod_api import Failure, FakeSettings, Json
from support.runs import JSON_TYPE, RunsWorld
from transcribe_contracts.claim_layout import run_claim_key
from transcribe_contracts.claims import RunClaim
from transcribe_contracts.classes import RunState, RunStatus
from transcribe_contracts.constants import SCHEMA_VERSION
from transcribe_contracts.diagnostic import DiagnosticFrame, GpuDiagnostic
from transcribe_contracts.layout import run_status_key
from transcribe_ui.runpod.constants import QUEUED_POD_EXPIRED
from transcribe_ui.runs.failed_reports import FailedReport, failed_prefix
from transcribe_ui.runs.payloads import RunPayload
from transcribe_ui.runs.responses import LaunchWorkerResponse, RunProgress
from transcribe_ui.runs.worker_logs import failed_log_key

# The GPU the claimant's worker reads (NVML).
CLAIM_GPU = "NVIDIA RTX A5000"
# The error of a failed GPU self-test.
SELF_TEST_ERROR = "RuntimeError: the GPU self-test failed"
# A failed pod's log text.
FAILED_LOG = b"self-test failed\n"
# The three cheapest candidates: a multi-queue run waits on these.
THREE = ORDERED[:3]
# Time between two refreshes of the multi-queue tests.
GAP = timedelta(minutes=1)
# No time.
NO_TIME = timedelta(0)
# The line of the innermost frame of a simulated self-test failure.
FRAME_LINE = 42
# A moment of the unit tests.
NOON = datetime.fromisoformat("2026-11-30T12:00:00+00:00")
# Jobs a simulated claimant reports.
TOTAL_JOBS = 2
# How long before its heartbeat a simulated claimant started, and its deadline after that start.
STARTED_BEFORE = timedelta(minutes=1)
STATUS_SPAN = timedelta(hours=2)
# The reason of a failed GPU self-test.
SELF_TEST = "self_test"


@dataclass(frozen=True)
class Heartbeat:
    """What a simulated claimant's `status.json` reports (failed when it has an `error`)."""

    state: RunState = "transcribing"
    engine_ready: bool = True
    error: str | None = None
    diagnosed: bool = False


# A claimant at work.
TRANSCRIBING = Heartbeat()
# A claimant that finished the run.
FINISHED = Heartbeat("finished")
# A claimant that failed the run (a run-wide failure).
FAILED = Heartbeat("failed", error="RuntimeError: R2 failed")


def multi_queue_run(world: RunsWorld, gpu_types: tuple[str, ...] = THREE) -> tuple[str, tuple[str, ...]]:
    """Launch on these GPUs with no free machine (every one queued); return the run id and its queued pod ids."""
    world.cloud.settings.capacity = False
    response = ok_as(launch_on(world, gpu_types), LaunchWorkerResponse)
    assert response.outcome == "queued", response
    run_id = response.run.run_id
    payload = run_row(world, run_id)[1]
    assert payload.multi_queue, payload
    return run_id, tuple(entry.queued_pod_id for entry in payload.queued_pods)


def deploy(world: RunsWorld, queued_pod_id: str) -> str:
    """Deploy the queued pod now; return its pod's id."""
    queued = world.cloud.api.queued_pods
    queued.schedule_deploy(queued_pod_id, world.now())
    queued.advance()
    found = queued.find(queued_pod_id)
    assert found is not None
    return str(found["podId"])


def expire(world: RunsWorld, queued_pod_id: str) -> None:
    """Let the queued pod expire without a pod."""
    found = world.cloud.api.queued_pods.find(queued_pod_id)
    assert found is not None
    found.update({"status": QUEUED_POD_EXPIRED, "resolvedAt": world.now().isoformat()})


def queued_status(world: RunsWorld, queued_pod_id: str) -> str:
    """Return the queued pod's status in the fake."""
    found = world.cloud.api.queued_pods.find(queued_pod_id)
    assert found is not None
    return str(found["status"])


def claim(world: RunsWorld, run_id: str, pod_id: str, claimed_at: datetime | None = None) -> RunClaim:
    """Write the run's claim as the pod's worker does; return it."""
    written = RunClaim(run_id=run_id, pod_id=pod_id, gpu=CLAIM_GPU, claimed_at=claimed_at or world.now())
    world.store.write(run_claim_key(run_id), written.model_dump_json().encode(), JSON_TYPE)
    return written


def diagnostic(pod_id: str, now: datetime, error: str = SELF_TEST_ERROR) -> GpuDiagnostic:
    """Return the diagnostic of a GPU self-test failure on the pod."""
    return GpuDiagnostic(
        pod_id=pod_id,
        at=now,
        stage="self_test_torch",
        gpu_name=CLAIM_GPU,
        compute_capability="8.6",
        driver="570.1",
        cuda_driver="12.8",
        runtime={"torch": "2.8.0", "ctranslate2": "4.9.1"},
        contracts_version="1.3",
        image_cuda="12.8.1",
        error=error,
        exceptions=("RuntimeError",),
        frames=(DiagnosticFrame(filename="engine/startup.py", line=FRAME_LINE, function="self_test_torch"),),
    )


def failed_report(run_id: str, pod_id: str, now: datetime, reason: str = SELF_TEST) -> FailedReport:
    """Return the report a pod whose GPU failed writes (its reason and diagnostic)."""
    return FailedReport(
        schema_version=SCHEMA_VERSION,
        run_id=run_id,
        pod_id=pod_id,
        reason=reason,
        diagnostic=diagnostic(pod_id, now),
    )


def write_failed(world: RunsWorld, report: FailedReport, *, log: bytes | None = FAILED_LOG) -> None:
    """Write a failed pod's report (and log) as its worker does: nothing of the run's shared objects."""
    prefix = failed_prefix(report.run_id)
    world.store.write(f"{prefix}{report.pod_id}.json", report.model_dump_json().encode(), JSON_TYPE)
    if log is not None:
        world.store.write(failed_log_key(report.run_id, report.pod_id), log, "text/plain")


def pod_status(run: tuple[str, str], now: datetime, heartbeat: Heartbeat) -> RunStatus:
    """Return the `status.json` of the pod (`run`: the run id and the pod id) reporting `heartbeat`."""
    run_id, pod_id = run
    started = now - STARTED_BEFORE
    error = heartbeat.error
    found = None
    if heartbeat.diagnosed:
        found = diagnostic(pod_id, now, error or SELF_TEST_ERROR)
    return RunStatus(
        run_id=run_id,
        pod_id=pod_id,
        state=heartbeat.state,
        started_at=started,
        updated_at=now,
        deadline_at=started + STATUS_SPAN,
        done_jobs=0,
        total_jobs=TOTAL_JOBS,
        engine_ready=heartbeat.engine_ready,
        error=error,
        diagnostic=found,
    )


def write_pod_status(world: RunsWorld, status: RunStatus) -> None:
    """Write the claimant's heartbeat."""
    world.store.write(run_status_key(status.run_id), status.model_dump_json().encode(), JSON_TYPE)


@dataclass(frozen=True)
class MultiQueueRun:  # noqa: WPS214 -- one method per step the tests take on a run
    """A launched multi-queue run and the steps the tests take on it (the fake's clock moves by `GAP` per refresh).

    `claimant`: the pod that claimed the run (`with_claim`); the steps on a pod default to it.
    """

    world: RunsWorld
    run_id: str
    queued: tuple[str, ...]
    claimant: str | None = None

    @classmethod
    def launched(cls, world: RunsWorld) -> "MultiQueueRun":
        """Launch a run queued on the three cheapest GPUs."""
        run_id, queued = multi_queue_run(world)
        return cls(world, run_id, queued)

    @property
    def first(self) -> str:
        """Return the claimant's pod (the run must have one)."""
        assert self.claimant is not None
        return self.claimant

    def with_claim(self) -> "MultiQueueRun":
        """Deploy the first queued pod, let it claim the run, report it at work and refresh; return the run with that claimant."""
        pod_id = self.deploy(0)
        self.claim(pod_id)
        claimed = replace(self, claimant=pod_id)
        claimed.report(TRANSCRIBING)
        claimed.later()
        return claimed

    def later(self, extra: timedelta = NO_TIME) -> None:
        """Refresh after `GAP` (and `extra`)."""
        self.world.cloud.clock.advance(GAP + extra)
        refresh(self.world)

    def shown(self) -> RunProgress:
        """Refresh after `GAP`; return the run as the refresh shows it."""
        self.world.cloud.clock.advance(GAP)
        return refreshed_run(self.world, self.run_id)

    def status(self) -> str:
        """Return the run's status."""
        return run_row(self.world, self.run_id)[0]

    def payload(self) -> RunPayload:
        """Return the run's payload."""
        return run_row(self.world, self.run_id)[1]

    def deploy(self, index: int) -> str:
        """Deploy the run's queued pod of this index now; return its pod."""
        return deploy(self.world, self.queued[index])

    def expire(self, *indexes: int) -> None:
        """Let the run's queued pods of these indexes expire without a pod."""
        for index in indexes:
            expire(self.world, self.queued[index])

    def end(self, pod_id: str | None = None) -> None:
        """Let the pod (the claimant by default) end itself: it leaves the lists and reads 404."""
        end_pod(self.world, pod_id or self.first)

    def claim(self, pod_id: str, claimed_at: datetime | None = None) -> RunClaim:
        """Write the run's claim by the pod (now, unless `claimed_at`)."""
        return claim(self.world, self.run_id, pod_id, claimed_at)

    def report(self, heartbeat: Heartbeat, pod_id: str | None = None) -> None:
        """Write the `status.json` of the pod (the claimant by default) reporting `heartbeat` now."""
        status = pod_status((self.run_id, pod_id or self.first), self.world.now(), heartbeat)
        write_pod_status(self.world, status)

    def fail(self, pod_id: str, reason: str = SELF_TEST, *, log: bytes | None = FAILED_LOG) -> FailedReport:
        """Let the pod's GPU fail: it writes its own failed report (and log) as its worker does; return the report."""
        report = failed_report(self.run_id, pod_id, self.world.now(), reason)
        write_failed(self.world, report, log=log)
        return report

    def others(self) -> tuple[str, ...]:
        """Return the fake's statuses of the run's queued pods but the first."""
        return tuple(queued_status(self.world, each) for each in self.queued[1:])

    def run_keys(self) -> list[str]:
        """Return the keys under `runs/<run_id>/`."""
        return run_objects(self.world, self.run_id)

    def pods(self) -> list[str]:
        """Return the ids of the pods the fake lists, newest first."""
        return [pod_id for pod_id, _status in pods_of(self.world)]

    def fake_pod(self, pod_id: str) -> Json | None:
        """Return the fake's pod of this id (None once it is gone)."""
        fake = self.world.cloud.api
        return fake.pods.find(pod_id)

    def stranger(self) -> str:
        """Add a pod under another name to the fake; return its id."""
        fake = self.world.cloud.api
        return str(fake.pods.add("someone-else")["id"])

    def log_dir(self) -> Path:
        """Return the app's log dir (where worker logs and GPU reports are kept)."""
        paths = self.world.ports.state.paths
        return paths.log_dir

    def wait(self, delta: timedelta) -> None:
        """Move the fake's clock on without a refresh."""
        self.world.cloud.clock.advance(delta)

    def forget(self, *indexes: int) -> None:
        """Let Runpod forget the run's queued pods of these indexes (another actor removed them): they read 404."""
        fake = self.world.cloud.api
        records = fake.queued_pods.records
        for index in indexes:
            records.pop(self.queued[index])

    def mark_queued(self, index: int, status: str) -> None:
        """Set the fake's status of the run's queued pod of this index (as another actor's call left it)."""
        api = self.world.cloud.api
        fake = api.queued_pods.find(self.queued[index])
        assert fake is not None
        fake["status"] = status

    def mark_pod(self, pod_id: str, status: str) -> None:
        """Set the fake's status of the pod (it stays listed)."""
        fake = self.fake_pod(pod_id)
        assert fake is not None
        fake["status"] = status

    def fail_queued_reads(self, index: int, *failures: Failure) -> None:
        """Apply these failures, one each, to the next reads by id of the run's queued pod of this index."""
        path = f"/v2/queued-pods/{self.queued[index]}"
        self.world.cloud.api.fail("GET", path, *failures)

    def settings(self) -> FakeSettings:
        """Return the fake Runpod API's behaviour (tests change it between requests)."""
        return self.world.cloud.settings
