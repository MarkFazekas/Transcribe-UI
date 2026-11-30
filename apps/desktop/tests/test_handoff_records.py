"""What a multi-queue run records and shows (plans/secure-gpus.md §5a, §8): releases, losers, texts, the speed.

Release reports are recorded only when their key, claim and status agree, and are merged by pod id;
the losers' cost is known only when every loser was seen ending; the pricing summary names the
queued GPUs, the losers and the releases; the speed factor of a run queued on several GPUs is not
guessed from the last queued create.
"""

import json
from datetime import timedelta

import pytest

from support.handoff import NOON, SELF_TEST_ERROR, HandoffRun, Heartbeat, pod_status, release
from support.launch import A4000, A4500, A5000, ok_as, send, set_up_cloud
from support.runpod_api import FAKE_GPU_PRICE
from support.runs import JSON_TYPE, RunsWorld, seed_ready
from transcribe_contracts.claim_layout import released_report_key
from transcribe_contracts.claims import RunClaim, RunRelease
from transcribe_ui.i18n.handoff_texts import handoff_text, queued_text
from transcribe_ui.runpod.constants import HTTP_TOO_MANY_REQUESTS
from transcribe_ui.runs.claims import read_releases
from transcribe_ui.runs.constants import GPU_CANDIDATES, SECONDS_PER_HOUR, SUMMARY_COST_DECIMALS
from transcribe_ui.runs.losers import loser_cost_usd, loser_line
from transcribe_ui.runs.payloads import LaunchAttempt, LoserRecord, QueuedPodRecord
from transcribe_ui.runs.pricing import LaunchStep
from transcribe_ui.runs.released import record_releases
from transcribe_ui.runs.responses import ListRunsResponse, RunHandoff
from transcribe_ui.state.models import RunRow

# The worker's NVML name of a GPU it could not read.
UNKNOWN_NVML = "unknown"
# A self-test failure as the claimant's status reports it (without a diagnostic).
FAILED = Heartbeat("failed", error=SELF_TEST_ERROR)
# A pod id other than the releasing pod's.
OTHER_POD = "pod1"
# A loser's price (USD per hour) and how long it lived.
LOSER_PRICE = 0.36
LOSER_LIFE = timedelta(minutes=5)
# The launch step of the unit test: the RTX A4500 at the fake catalog's price, its derived speed.
STEP = LaunchAttempt(
    gpu_type_id=A4500,
    price_per_hour_usd=FAKE_GPU_PRICE,
    price_source="catalog",
    speed_factor=float(GPU_CANDIDATES[0].speed_factor),
    speed_source="derived",
)
# The payload fields the desktop added for multi-queue runs.
HANDOFF_FIELDS = frozenset(
    ("handoff", "queued_pods", "claimed_pod_id", "claimed_gpu", "claimed_at", "released", "losers", "gpu_reports"),
)
# The launch steps' fields it added (what each answer created).
CREATED_FIELDS = frozenset(("pod_id", "queued_pod_id"))


@pytest.fixture
def run(runs_world: RunsWorld) -> HandoffRun:
    """A multi-queue run on the three cheapest GPUs (the cloud set up, the seeded batch's manifest published)."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return HandoffRun.launched(runs_world)


def test_queued_on_several_ends_when_all_ended(run: HandoffRun) -> None:
    """Without a release, a run queued on three stays `queued` while one waits, then ends `queue_ended`."""
    run.expire(0, 1)
    run.later()
    assert run.status() == "queued"
    run.expire(2)
    run.later()
    assert (run.status(), run.payload().end_reason) == ("failed", "queue_ended")


def test_a_release_of_another_key_is_skipped(run: HandoffRun) -> None:
    """A report stored under another pod's key is not recorded (key, claim and status must agree)."""
    first = run.deploy(0)
    written = RunClaim(run_id=run.run_id, pod_id=first, gpu=UNKNOWN_NVML, claimed_at=run.world.now())
    failed = pod_status((run.run_id, first), run.world.now(), FAILED)
    report = RunRelease(claim=written, reason="self_test", status=failed)
    key = released_report_key(run.run_id, OTHER_POD)
    run.world.store.write(key, report.model_dump_json().encode(), JSON_TYPE)
    assert read_releases(run.world.store, run.run_id, None) == ()


def test_releases_are_merged_never_replaced(run: HandoffRun) -> None:
    """A release recorded once stays recorded when a later listing no longer shows it; an unknown GPU name is None."""
    first = run.deploy(0)
    written = RunClaim(run_id=run.run_id, pod_id=first, gpu=UNKNOWN_NVML, claimed_at=run.world.now())
    state = run.world.ports.state
    record_releases(state, run.run_id, (release(run.world, written),), run.world.now())
    assert run.payload().released[0].gpu_type_id is None  # the queued pod's read is still to come
    run.later()
    record_releases(state, run.run_id, (), run.world.now())
    assert [(entry.pod_id, entry.gpu_name, entry.gpu_type_id) for entry in run.payload().released] == [
        (first, None, A4500),
    ]


def test_a_worker_release_is_recorded(run: HandoffRun) -> None:
    """A release that happened while the app was closed is recorded from the listing once the claim is found gone."""
    claimed = run.with_claim()
    claimed.release()
    claimed.later()
    entry = claimed.payload().released[0]
    assert (entry.reason, entry.status.diagnostic is not None) == ("self_test", True)


@pytest.mark.parametrize(
    ("handoff", "text"),
    [
        (
            RunHandoff(gpu_name="RTX PRO 4500", reason="self_test", state="moved", moved_to="RTX A5000"),
            "RTX PRO 4500 failed its GPU self-test; the run moved to RTX A5000.",
        ),
        (
            RunHandoff(gpu_name="RTX PRO 4500", reason="self_test", state="waiting"),
            "RTX PRO 4500 failed its GPU self-test; waiting for another GPU.",
        ),
        (
            RunHandoff(gpu_name="RTX PRO 4500", reason="engine_start", state="ended"),
            "RTX PRO 4500 could not start the transcription engine; no other GPU took over.",
        ),
        (
            RunHandoff(gpu_name=None, reason="died", state="waiting"),
            "The machine on an unknown GPU stopped before it was ready; waiting for another GPU.",
        ),
    ],
)
def test_handoff_lines(handoff: RunHandoff, text: str) -> None:
    """One line per release by its reason and state; an unknown GPU is named so."""
    assert handoff_text(handoff) == text


def test_queued_line_names_several_gpus() -> None:
    """Several GPU types waited for are named; one keeps today's text (None here)."""
    several = queued_text(("RTX A4500", "RTX A5000"))
    assert several == "Waiting for a machine: queued on 2 GPU types (RTX A4500, RTX A5000)"
    assert queued_text(("RTX A4500",)) is None


def test_loser_cost_needs_every_loser_seen(run: HandoffRun) -> None:
    """The losers' cost is the sum of price x time seen; a queued pod's pod never seen makes it unknown."""
    payload = run.payload()
    loser = LoserRecord(
        pod_id=OTHER_POD,
        gpu_type_id=A5000,
        price_per_hour_usd=LOSER_PRICE,
        created_at=NOON,
        ended_at=NOON + LOSER_LIFE,
    )
    seen = payload.model_copy(update={"losers": (loser,)})
    expected = round(LOSER_PRICE * LOSER_LIFE.total_seconds() / SECONDS_PER_HOUR, SUMMARY_COST_DECIMALS)
    assert loser_cost_usd(seen) == expected
    entry = QueuedPodRecord(queued_pod_id=run.queued[1], gpu_type_id=A5000, pod_id="pod2")
    unseen = seen.model_copy(update={"queued_pods": (*payload.queued_pods, entry)})
    assert loser_cost_usd(unseen) is None
    assert loser_line(run.run_id, loser) == (
        f'loser pod: run_id={run.run_id} pod_id={OTHER_POD} gpu="NVIDIA RTX A5000" price={LOSER_PRICE} pod_s_max=300.0'
    )


def test_speed_queued_on_several(run: HandoffRun) -> None:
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


def test_stored_payload_without_handoff_loads(run: HandoffRun) -> None:
    """A run stored by an older version (none of the A3b fields, nor the launch steps' created ids) still loads."""
    stored_run = run.payload()
    attempts = [step.model_dump(mode="json", exclude=set(CREATED_FIELDS)) for step in stored_run.launch_attempts]
    stored = {**stored_run.model_dump(mode="json", exclude=set(HANDOFF_FIELDS)), "launch_attempts": attempts}
    with run.world.ports.state.session() as session:
        row = session.get(RunRow, run.run_id)
        assert row is not None
        row.payload = json.loads(json.dumps(stored))
    payload = run.payload()
    assert (payload.handoff, payload.queued_pods, payload.released, payload.gpu_reports) == (False, (), (), ())
    assert ok_as(send(run.world, "list_runs"), ListRunsResponse).runs[0].handoffs == ()
