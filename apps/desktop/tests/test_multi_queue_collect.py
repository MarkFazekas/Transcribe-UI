"""Collecting a multi-queue run (plans/secure-gpus.md §5a): its failed GPUs' reports and logs, its GPU report files.

The failed reports (`failed-<pod_id>.json`) are recorded (merged by pod id) before anything is
deleted; the run's `worker.log` is kept first, then each failed pod's log (without a `worker.log`
the last failed pod's log takes the plain name); each diagnostic becomes a GPU report file, once
per pod; every object of the run is deleted, `claim.json` and the failed ones included. A retried
collection keeps nothing twice.
"""

import logging
from datetime import timedelta
from pathlib import Path

import pytest

from support.launch import launch_run, ok_as, pods_of, run_row, send, set_up_cloud
from support.monitor import LIST_RUNS, end_pod, refresh, write_log
from support.multi_queue import (
    FAILED_LOG,
    FINISHED,
    NOON,
    TRANSCRIBING,
    Heartbeat,
    MultiQueueRun,
    diagnostic,
    failed_report,
    pod_status,
    write_failed,
)
from support.runpod_api import Failure
from support.runs import JSON_TYPE, RunsWorld, seed_ready
from transcribe_contracts.claim_layout import failed_pods_prefix, pod_failure_log_key
from transcribe_contracts.layout import run_status_key
from transcribe_ui.runpod.wire import QueuedPod
from transcribe_ui.runs import gpu_reports as reports_module
from transcribe_ui.runs.constants import DEPLOY_SETTLE_S, GPU_REPORT_POINTER, PRICING_PREFIX
from transcribe_ui.runs.gpu_reports import GpuReport, render
from transcribe_ui.runs.lingering import straggler_listed
from transcribe_ui.runs.responses import ListRunsResponse
from transcribe_ui.runs.settling import Listed
from transcribe_ui.runs.worker_logs import worker_log_path

# The claimant's own log.
CLAIMANT_LOG = "claimant started\nclaimant finished\n"
# A single pod's engine failure written into its status, with its GPU diagnostic.
BOOM = Heartbeat("failed", error="RuntimeError: boom", diagnosed=True)
# A pod id that cannot go into a file name.
DASHED_POD = "pod-worker"
# Another pod id than the one a report's key names.
OTHER_POD = "pod1"
# The run id a report is rendered for.
RENDERED_RUN = "01M8EE0VG08BW9FC8PBW4Q3DY4"
# A worker-supplied error with a bidi override, a line break, a terminal escape and a line separator.
TRICKY_ERROR = "evil\u202etxt.exe\nnext line\x1b[31m\u2028end"

# A pod name no listed pod carries.
ANY_NAME = "transcribe-elsewhere"
# A refusal of a stop that is no rule the client retries (it stays not done).
STOP_REFUSED = 409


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


def _failed(run: MultiQueueRun) -> str:
    """Let the first queued pod deploy, fail its GPU self-test and end; return its pod."""
    first = run.deploy(0)
    run.later()
    run.fail(first)
    run.end(first)
    run.later()
    return first


def _failed_then_finished(run: MultiQueueRun, *, claimant_log: bool) -> str:
    """Let the first queued pod's GPU fail, then the next claim the run and finish it; return the failed pod."""
    first = _failed(run)
    second = run.deploy(1)
    run.claim(second)
    run.report(TRANSCRIBING, second)
    run.later()
    run.report(FINISHED, second)
    if claimant_log:
        write_log(run.world.store, run.run_id, CLAIMANT_LOG)
    run.end(second)
    run.later()
    return first


def _log_names(log_dir: Path, run_id: str) -> list[str]:
    return sorted(path.name for path in log_dir.glob(f"worker-{run_id}*.log"))


def _failing_publish(*_args: object) -> None:
    """Fail as a full disk would."""
    raise OSError


def _single_pod_failed(world: RunsWorld, failed_pod: str | None = None) -> str:
    """Launch a single pod that fails with a GPU diagnostic in its status (of `failed_pod`, its own by default)."""
    run_id = launch_run(world).run_id
    pod_id = pods_of(world)[0][0]
    refresh(world)
    failed = pod_status((run_id, failed_pod or pod_id), world.now(), BOOM)
    world.store.write(run_status_key(run_id), failed.model_dump_json().encode(), JSON_TYPE)
    end_pod(world, pod_id)
    refresh(world)
    refresh(world)
    return run_id


def test_collection_keeps_both_logs(run: MultiQueueRun) -> None:
    """The run's own log under the plain name, the failed pod's log next; nothing is left in R2 (the claim neither)."""
    _failed_then_finished(run, claimant_log=True)
    log_dir = run.log_dir()
    assert (run.status(), run.payload().objects_collected, run.run_keys()) == ("finished", True, [])
    assert worker_log_path(log_dir, run.run_id).read_text() == CLAIMANT_LOG
    assert (log_dir / f"worker-{run.run_id}-2.log").read_bytes() == FAILED_LOG


def test_collection_keeps_the_gpu_report(run: MultiQueueRun, caplog: pytest.LogCaptureFixture) -> None:
    """The failed pod's GPU report is kept once, its path recorded and shown; the app log only points to it."""
    caplog.set_level(logging.INFO, logger="transcribe_ui.runs.gpu_reports")
    first = _failed_then_finished(run, claimant_log=True)
    log_dir = run.log_dir()
    report = log_dir / f"gpu-report-{run.run_id}-{first}.txt"
    assert (run.payload().gpu_reports, "Stage: self_test_torch" in report.read_text()) == ((str(report),), True)
    messages = [record.getMessage() for record in caplog.records]
    assert [text for text in messages if text.startswith(GPU_REPORT_POINTER)] == [
        f"{GPU_REPORT_POINTER} RTX A4500 self_test: {report}",
    ]
    listed = ok_as(send(run.world, LIST_RUNS), ListRunsResponse)
    shown = next(each for each in listed.runs if each.run.run_id == run.run_id)
    assert (shown.gpu_reports, shown.worker_log) == ((str(report),), str(worker_log_path(log_dir, run.run_id)))


def test_last_failed_log_takes_the_plain_name(run: MultiQueueRun) -> None:
    """A run no pod claimed keeps the last failed pod's log under the plain name; a retried collection nothing twice."""
    first = _failed(run)
    run.expire(1, 2)
    run.later()
    log_dir = run.log_dir()
    assert (worker_log_path(log_dir, run.run_id).read_bytes(), run.payload().end_reason) == (
        FAILED_LOG,
        "worker_failed",
    )
    run.world.store.write(pod_failure_log_key(run.run_id, first), FAILED_LOG, "text/plain")
    run.later()
    assert _log_names(log_dir, run.run_id) == [f"worker-{run.run_id}.log"]


def test_summary_names_the_failed_gpus(run: MultiQueueRun, caplog: pytest.LogCaptureFixture) -> None:
    """A run whose only pod's GPU failed logs its pricing summary, naming the failed GPU and its reason."""
    caplog.set_level(logging.INFO, logger="transcribe_ui.runs.pricing_summary")
    _failed(run)
    run.expire(1, 2)
    run.later()
    lines = [record.getMessage() for record in caplog.records if record.getMessage().startswith(PRICING_PREFIX)]
    assert len(lines) == 1
    assert 'failed_gpus="NVIDIA RTX A4500:self_test"' in lines[0]


def test_unmatched_failed_reports_are_skipped(run: MultiQueueRun) -> None:
    """A failed report under another pod's key, and a key whose pod id is malformed, are not recorded."""
    prefix = failed_pods_prefix(run.run_id)
    stranger = failed_report(run.run_id, OTHER_POD, run.world.now())
    run.world.store.write(f"{prefix}pod2.json", stranger.model_dump_json().encode(), JSON_TYPE)
    run.world.store.write(f"{prefix}bad_id.json", b"{}", JSON_TYPE)
    run.expire(0, 1, 2)
    run.later()
    run.later()
    payload = run.payload()
    assert (run.status(), payload.end_reason, payload.failed_pods, payload.objects_collected) == (
        "failed",
        "queue_ended",
        (),
        True,
    )


def test_a_failed_report_write_is_retried(run: MultiQueueRun, monkeypatch: pytest.MonkeyPatch) -> None:
    """A GPU report that cannot be written keeps the run uncollected; the next refresh writes it."""
    monkeypatch.setattr(reports_module, "publish_once", _failing_publish)
    first = _failed_then_finished(run, claimant_log=False)
    assert not run.payload().objects_collected
    monkeypatch.undo()
    run.later()
    payload = run.payload()
    report = run.log_dir() / f"gpu-report-{run.run_id}-{first}.txt"
    assert (payload.objects_collected, payload.gpu_reports) == (True, (str(report),))


def test_single_pod_failed_report_is_kept(world: RunsWorld) -> None:
    """A single pod whose GPU failed writes only its failed report: recorded at collection, its GPU report kept."""
    run_id = launch_run(world).run_id
    pod_id = pods_of(world)[0][0]
    refresh(world)
    write_failed(world, failed_report(run_id, pod_id, world.now()))
    end_pod(world, pod_id)
    refresh(world)
    refresh(world)
    payload = run_row(world, run_id)[1]
    report = world.ports.state.paths.log_dir / f"gpu-report-{run_id}-{pod_id}.txt"
    assert ([entry.pod_id for entry in payload.failed_pods], payload.gpu_reports) == ([pod_id], (str(report),))


def test_single_pod_failure_keeps_its_report(world: RunsWorld) -> None:
    """A single pod's final `failed` status with a diagnostic: the GPU report is kept as for a failed report."""
    run_id = _single_pod_failed(world)
    payload = run_row(world, run_id)[1]
    final = payload.final_status
    assert final is not None
    assert final.diagnostic is not None
    report = world.ports.state.paths.log_dir / f"gpu-report-{run_id}-{final.pod_id}.txt"
    assert payload.gpu_reports == (str(report),)


def test_a_report_pod_id_must_be_a_file_name(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """A diagnostic whose pod id is not letters and digits only gets no file; the skip is logged."""
    run_id = _single_pod_failed(world, DASHED_POD)
    assert not run_row(world, run_id)[1].gpu_reports
    assert any("no GPU report" in record.getMessage() for record in caplog.records)


def test_render_strips_control_and_bidi_characters() -> None:
    """Every text the worker supplied is stripped of control, bidi and line separator characters; same input, same text."""
    tricky = diagnostic("pod1", NOON).model_copy(update={"error": TRICKY_ERROR})
    report = GpuReport("pod1", "RTX A4500", "self_test", tricky)
    text = render(RENDERED_RUN, report)
    assert "\u202e" not in text
    assert "\x1b" not in text
    assert "Error: evil txt.exe next line [31m end" in text
    assert render(RENDERED_RUN, report) == text


def test_only_ended_queued_pods_are_no_stragglers(run: MultiQueueRun) -> None:
    """`straggler_listed` leaves out the recorded queued pods read ended; one still waiting is a straggler."""
    fake = run.world.cloud.api
    entries = [QueuedPod.model_validate(entry) for entry in fake.queued_pods.listed()]
    pod_name = entries[0].name
    listed = Listed((), tuple(entries))
    pods_api = None
    assert straggler_listed(pod_name, run.payload(), listed, pods_api, run.world.now())  # type: ignore[arg-type]  # no lookup: no entry deployed a pod
    records = tuple(entry.model_copy(update={"ended": True}) for entry in run.payload().queued_pods)
    ended = run.payload().model_copy(update={"queued_pods": records})
    assert not straggler_listed(pod_name, ended, listed, pods_api, run.world.now())  # type: ignore[arg-type]  # no lookup: no entry deployed a pod


def test_a_deployed_pod_not_listed_yet_is_a_straggler(run: MultiQueueRun) -> None:
    """`straggler_listed` counts a deployed pod not listed yet until its deploy settled; not the run's own."""
    now = run.world.now()
    payload = run.payload()
    deployed = payload.queued_pods[0].model_copy(update={"pod_id": OTHER_POD, "deployed_at": now})
    lagging = payload.model_copy(update={"queued_pods": (deployed,)})
    pods_api = None
    # Empty lists: nothing carries the name, so only the recorded queued pod can count.
    nothing = Listed((), ())
    assert straggler_listed(ANY_NAME, lagging, nothing, pods_api, now)  # type: ignore[arg-type]  # no lookup: no entry deployed a pod
    settled = now + timedelta(seconds=DEPLOY_SETTLE_S)
    assert not straggler_listed(ANY_NAME, lagging, nothing, pods_api, settled)  # type: ignore[arg-type]  # no lookup: no entry deployed a pod
    own = lagging.model_copy(update={"pod_id": OTHER_POD})
    assert not straggler_listed(ANY_NAME, own, nothing, pods_api, now)  # type: ignore[arg-type]  # no lookup: no entry deployed a pod


def test_collection_waits_for_a_queued_pod_left(run: MultiQueueRun) -> None:
    """The end's stop of a queued pod that does not show: the run ends, its objects wait while that pod waits."""
    claimed = run.with_claim()
    left = claimed.queued[2]
    claimed.world.cloud.api.fail("DELETE", f"/v2/queued-pods/{left}", Failure(status=STOP_REFUSED))
    claimed.report(FINISHED)
    claimed.end()
    claimed.later()
    assert (claimed.status(), claimed.payload().objects_collected) == ("finished", False)
    claimed.expire(2)
    claimed.later()
    assert claimed.payload().objects_collected
