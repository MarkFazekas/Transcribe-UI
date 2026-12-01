"""What a multi-queue run records and shows (plans/secure-gpus.md §5a, §8): failed GPUs, texts, the speed.

A failed report is recorded only when its key, its run and its diagnostic name the same pod, and
reports are merged by pod id (a GPU type learnt later fills an earlier entry); the texts name each
failed GPU and the GPUs waited for; the speed factor of a run queued on several GPUs is not
guessed from the last queued create.
"""

import json

import pytest

from support.launch import A4000, A4500, ok_as, send, set_up_cloud
from support.multi_queue import MultiQueueRun, failed_report
from support.runpod_api import FAKE_GPU_PRICE
from support.runs import JSON_TYPE, RunsWorld, seed_ready
from transcribe_contracts.claim_layout import failed_pods_prefix
from transcribe_ui.i18n.queued_texts import failed_gpu_text, queued_text
from transcribe_ui.runpod.constants import HTTP_TOO_MANY_REQUESTS
from transcribe_ui.runs.constants import GPU_CANDIDATES
from transcribe_ui.runs.failed_reports import read_failed_reports, record_failed
from transcribe_ui.runs.payloads import LaunchAttempt
from transcribe_ui.runs.pricing import LaunchStep
from transcribe_ui.runs.responses import FailedGpu, ListRunsResponse
from transcribe_ui.state.models import RunRow

# A pod id other than the failed pod's.
OTHER_POD = "pod1"
# The launch step of the unit test: the RTX A4500 at the fake catalog's price, its derived speed.
STEP = LaunchAttempt(
    gpu_type_id=A4500,
    price_per_hour_usd=FAKE_GPU_PRICE,
    price_source="catalog",
    speed_factor=float(GPU_CANDIDATES[0].speed_factor),
    speed_source="derived",
)
# The payload fields the desktop added for multi-queue runs.
MULTI_QUEUE_FIELDS = frozenset(
    ("multi_queue", "queued_pods", "claimed_pod_id", "failed_pods", "gpu_reports"),
)
# The launch steps' fields it added (what each answer created).
CREATED_FIELDS = frozenset(("pod_id", "queued_pod_id"))


@pytest.fixture
def run(runs_world: RunsWorld) -> MultiQueueRun:
    """A multi-queue run on the three cheapest GPUs (the cloud set up, the seeded batch's manifest published)."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return MultiQueueRun.launched(runs_world)


def test_a_report_of_another_key_is_skipped(run: MultiQueueRun) -> None:
    """A failed report stored under another pod's key, or of another run, is not read."""
    first = run.deploy(0)
    report = failed_report(run.run_id, first, run.world.now())
    prefix = failed_pods_prefix(run.run_id)
    run.world.store.write(f"{prefix}{OTHER_POD}.json", report.model_dump_json().encode(), JSON_TYPE)
    assert read_failed_reports(run.world.store, run.run_id, None, ()) == ()


def test_failed_pods_merged_never_replaced(run: MultiQueueRun) -> None:
    """A failed pod recorded once stays recorded when a later listing no longer shows it; its GPU type is filled in."""
    first = run.deploy(0)
    state = run.world.ports.state
    record_failed(state, run.run_id, (run.fail(first),), run.world.now())
    assert run.payload().failed_pods[0].gpu_type_id is None  # the queued pod's read is still to come
    run.end(first)
    run.later()
    record_failed(state, run.run_id, (), run.world.now())
    assert [(entry.pod_id, entry.gpu_type_id) for entry in run.payload().failed_pods] == [(first, A4500)]


@pytest.mark.parametrize(
    ("failed", "text"),
    [
        (FailedGpu(gpu_name="RTX PRO 4500", reason="self_test"), "RTX PRO 4500 failed its GPU self-test."),
        (
            FailedGpu(gpu_name="RTX PRO 4500", reason="engine_start"),
            "RTX PRO 4500 could not start the transcription engine.",
        ),
        (FailedGpu(gpu_name="RTX A5000", reason="later"), "RTX A5000 could not work on the run."),
        (FailedGpu(gpu_name=None, reason="self_test"), "An unknown GPU failed its GPU self-test."),
    ],
)
def test_failed_gpu_lines(failed: FailedGpu, text: str) -> None:
    """One line per failed GPU by its reason (a later reason generically); an unknown GPU is named so."""
    assert failed_gpu_text(failed) == text


def test_queued_line_names_several_gpus() -> None:
    """Several GPU types waited for are named; one keeps today's text (None here)."""
    several = queued_text(("RTX A4500", "RTX A5000"))
    assert several == "Waiting for a machine: queued on 2 GPU types (RTX A4500, RTX A5000)"
    assert queued_text(("RTX A4500",)) is None


def test_speed_queued_on_several(run: MultiQueueRun) -> None:
    """Queued on three, no pod read yet: the speed is the cheapest's (not the last queued create's); its pod's once known."""
    payload = run.payload()
    factors = {candidate.gpu_type_id: float(candidate.speed_factor) for candidate in GPU_CANDIDATES}
    assert payload.speed_factor(GPU_CANDIDATES) == factors[A4500]
    entry = payload.queued_pods[2].model_copy(update={"pod_id": "pod9"})
    deployed = payload.model_copy(update={"pod_id": "pod9", "queued_pods": (*payload.queued_pods[:2], entry)})
    assert (entry.gpu_type_id, deployed.speed_factor(GPU_CANDIDATES)) == (A4000, factors[A4000])


def test_a_cancel_keeps_the_last_refusal() -> None:
    """A 429 retried, then a failed connection retried: a cancel then keeps the 429 (the last refusal)."""
    step = LaunchStep("run", (), STEP)
    step.retrying(HTTP_TOO_MANY_REQUESTS)
    step.retrying(None)
    assert step.retried_status == HTTP_TOO_MANY_REQUESTS


def test_stored_payload_without_new_fields_loads(run: MultiQueueRun) -> None:
    """A run stored by an older version (none of the multi-queue fields, nor the steps' created ids) still loads."""
    stored_run = run.payload()
    attempts = [step.model_dump(mode="json", exclude=set(CREATED_FIELDS)) for step in stored_run.launch_attempts]
    stored = {**stored_run.model_dump(mode="json", exclude=set(MULTI_QUEUE_FIELDS)), "launch_attempts": attempts}
    with run.world.ports.state.session() as session:
        row = session.get(RunRow, run.run_id)
        assert row is not None
        row.payload = json.loads(json.dumps(stored))
    payload = run.payload()
    assert (payload.multi_queue, payload.queued_pods, payload.failed_pods, payload.gpu_reports) == (False, (), (), ())
    assert ok_as(send(run.world, "list_runs"), ListRunsResponse).runs[0].failed_gpus == ()


def test_a_deploy_without_resolved_at_is_timed(run: MultiQueueRun) -> None:
    """A queued pod read with a pod but no `resolvedAt` gets the refresh's time as its deploy time."""
    run.deploy(0)
    queued_pods = run.world.cloud.api.queued_pods
    fake = queued_pods.find(run.queued[0])
    assert fake is not None
    fake.pop("resolvedAt", None)
    run.later()
    entry = run.payload().queued_pods[0]
    assert (entry.pod_id is not None, entry.deployed_at) == (True, run.world.now())
    run.later()
    assert run.payload().queued_pods[0].deployed_at == entry.deployed_at
