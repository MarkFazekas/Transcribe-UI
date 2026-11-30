"""Following a multi-queue run (plans/secure-gpus.md §5a "The desktop"): its queued pods, its failed GPUs, its claimant.

Before a claim the run waits (`queued`), or follows a pod of it that is starting; a pod whose GPU
fails writes only its own report, which the run records and shows, and the other queued pods keep
waiting. A claim naming a pod of the run makes the run follow that pod as a single pod is
followed; once it is gone the run ends as today and what is left of it is stopped. Without a claim
the run ends only once no pod of it may still live or deploy.
"""

from datetime import timedelta

import pytest

from support.launch import set_up_cloud
from support.multi_queue import FAILED, FINISHED, SELF_TEST, TRANSCRIBING, MultiQueueRun
from support.runs import JSON_TYPE, RunsWorld, seed_ready
from transcribe_contracts.claim_layout import run_claim_key
from transcribe_contracts.layout import run_lease_key
from transcribe_ui.runpod.constants import QUEUED_POD_CANCELLED, QUEUED_POD_QUEUED

# The other queued pods still waiting.
BOTH_WAITING = (QUEUED_POD_QUEUED, QUEUED_POD_QUEUED)
# The other queued pods cancelled.
BOTH_CANCELLED = (QUEUED_POD_CANCELLED, QUEUED_POD_CANCELLED)
# How long a run waits before its second pod deploys (sleep and wake).
ASLEEP = timedelta(hours=1)
# The Secure price of the RTX A5000 in the fake catalog (USD per hour).
A5000_PRICE = 0.27
# The GPU type the first queued pod's create asked for.
A4500 = "NVIDIA RTX A4500"


@pytest.fixture
def run(runs_world: RunsWorld) -> MultiQueueRun:
    """A multi-queue run on the three cheapest GPUs (the cloud set up, the seeded batch's manifest published)."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return MultiQueueRun.launched(runs_world)


@pytest.fixture
def claimed(run: MultiQueueRun) -> MultiQueueRun:
    """The run with its first queued pod deployed, claimed, at work and followed (seen)."""
    with_claim = run.with_claim()
    assert with_claim.payload().pod_seen
    return with_claim


@pytest.fixture
def first(run: MultiQueueRun) -> str:
    """The run's first queued pod deployed now: its pod."""
    return run.deploy(0)


def test_starting_pod_is_followed_without_a_claim(run: MultiQueueRun, first: str) -> None:
    """A deployed pod still in its self-test (no claim): the run follows it, `starting`; the others keep waiting."""
    shown = run.shown()
    assert (run.status(), run.payload().pod_id, shown.stage, run.others()) == (
        "running",
        first,
        "starting",
        BOTH_WAITING,
    )


def test_gone_pod_waits_for_other_queued(run: MultiQueueRun, first: str) -> None:
    """A deployed pod that ends before any claim does not end the run while another queued pod waits."""
    run.later()
    run.end(first)
    run.later()
    payload = run.payload()
    assert (run.status(), payload.pod_id, payload.ended_at, run.others()) == ("queued", None, None, BOTH_WAITING)


def test_failed_gpu_is_recorded_and_shown(run: MultiQueueRun, first: str) -> None:
    """A pod whose GPU failed: recorded with its GPU type and shown; the other queued pods keep waiting."""
    run.later()
    run.fail(first)
    run.end(first)
    shown = run.shown()
    entries = [(entry.pod_id, entry.gpu_type_id, entry.reason) for entry in run.payload().failed_pods]
    assert (entries, run.status(), run.others()) == ([(first, A4500, SELF_TEST)], "queued", BOTH_WAITING)
    assert [(each.gpu_name, each.reason) for each in shown.failed_gpus] == [("RTX A4500", SELF_TEST)]


def test_failed_pod_still_live_keeps_the_run_open(run: MultiQueueRun, first: str) -> None:
    """A pod whose GPU failed but still lives keeps the run open after the queues expired, until it is gone."""
    run.later()
    run.fail(first)
    run.expire(1, 2)
    run.later()
    assert (run.status(), run.payload().ended_at) == ("queued", None)
    run.end(first)
    run.later()
    assert (run.status(), run.payload().end_reason) == ("failed", "worker_failed")


def test_queues_ended_without_a_pod(run: MultiQueueRun) -> None:
    """Every queued pod ended without a pod and without a claim: the run fails `queue_ended`."""
    run.expire(0, 1)
    run.later()
    assert run.status() == "queued"
    run.expire(2)
    run.later()
    assert (run.status(), run.payload().end_reason) == ("failed", "queue_ended")


def test_sleep_and_wake_follows_the_claimant(run: MultiQueueRun, first: str) -> None:
    """A and B deployed, A gone, the claim names B: the run follows B with B's own per-pod fields; it stays open."""
    run.later()
    first_running = run.payload().first_running_at
    assert first_running is not None
    run.wait(ASLEEP)
    second = run.deploy(1)
    run.end(first)
    run.claim(second)
    run.report(TRANSCRIBING, second)
    run.later()
    payload = run.payload()
    assert (run.status(), payload.pod_id, payload.claimed_pod_id, payload.ended_at) == ("running", second, second, None)
    assert payload.first_running_at is not None
    assert payload.first_running_at > first_running
    assert (payload.gpu_type_id, payload.pod_price_per_hour_usd, run_lease_key(run.run_id) in run.run_keys()) == (
        "NVIDIA RTX A5000",
        A5000_PRICE,
        True,
    )


def test_claimant_status_is_the_runs(claimed: MultiQueueRun) -> None:
    """The claimant's `status.json` is the run's report: it shows transcribing."""
    shown = claimed.shown()
    assert (shown.stage, shown.worker is not None and shown.worker.state) == ("transcribing", "transcribing")


def test_claim_of_another_name_is_ignored(run: MultiQueueRun) -> None:
    """A claim naming a pod that is not one of the run's is treated as unreadable: never followed."""
    run.claim(run.stranger())
    run.later()
    payload = run.payload()
    assert (run.status(), payload.claimed_pod_id, payload.pod_id) == ("queued", None, None)


def test_unreadable_claim_decides_nothing(run: MultiQueueRun, first: str) -> None:
    """With an unreadable claim no end decision is made, even when the followed pod is gone."""
    run.later()
    run.expire(1, 2)
    run.world.store.write(run_claim_key(run.run_id), b"{not json", JSON_TYPE)
    run.end(first)
    run.later()
    assert (run.status(), run.payload().ended_at) == ("running", None)


def test_finished_claimant_ends_and_stops_the_rest(claimed: MultiQueueRun) -> None:
    """The claimant finished and is gone: the run finishes, and its queued pods left are cancelled."""
    claimed.report(FINISHED)
    claimed.end()
    claimed.later()
    assert (claimed.status(), claimed.payload().end_reason, claimed.others()) == (
        "finished",
        "worker_finished",
        BOTH_CANCELLED,
    )


def test_finished_claimant_stops_a_loser(claimed: MultiQueueRun) -> None:
    """A loser pod of the run still listed when the claimant ends is terminated with the rest."""
    loser = claimed.deploy(1)
    claimed.later()
    claimed.report(FINISHED)
    claimed.end()
    claimed.later()
    assert (claimed.status(), claimed.fake_pod(loser)) == ("finished", None)


def test_unstopped_loser_stays_a_straggler(claimed: MultiQueueRun) -> None:
    """A loser whose terminate does not show: the run still ends; its objects wait for collection until it is gone."""
    loser = claimed.deploy(1)
    claimed.later()
    claimed.settings().terminate_effective = False
    claimed.report(FINISHED)
    claimed.end()
    claimed.later()
    claimed.later()
    assert (claimed.status(), claimed.payload().objects_collected, claimed.fake_pod(loser) is not None) == (
        "finished",
        False,
        True,
    )
    claimed.end(loser)
    claimed.later()
    assert claimed.payload().objects_collected


def test_claimant_failed_run_fails(claimed: MultiQueueRun) -> None:
    """A claimant that wrote a final `failed` (a run-wide failure) and ended: the run fails, the rest is cancelled."""
    claimed.report(FAILED)
    claimed.end()
    claimed.later()
    payload = claimed.payload()
    assert (claimed.status(), payload.end_reason, payload.failed_pods, claimed.others()) == (
        "failed",
        "worker_failed",
        (),
        BOTH_CANCELLED,
    )


def test_nothing_stopped_while_the_claimant_works(claimed: MultiQueueRun) -> None:
    """While the claimant works the desktop stops nothing of the run (the claimant's own cancel does)."""
    claimed.later()
    claimed.later()
    assert (claimed.others(), claimed.status()) == (BOTH_WAITING, "running")


def test_name_deadline_until_a_claim(run: MultiQueueRun, first: str) -> None:
    """Until a claimant is recorded the deadline is the name deadline, though a pod of the run was seen running."""
    shown = run.shown()
    payload = run.payload()
    assert (payload.pod_id, payload.first_running_at is not None, shown.deadline) == (
        first,
        True,
        payload.name_deadline,
    )
    run.claim(first)
    run.report(TRANSCRIBING, first)
    assert run.shown().deadline < run.payload().name_deadline


def test_waiting_gpus_are_named(run: MultiQueueRun) -> None:
    """The run panel's queued GPUs: the display names of the queued pods still waiting, in the plan's order."""
    assert run.shown().queued_gpu_names == ("RTX A4500", "RTX A5000", "RTX A4000")
    run.deploy(0)
    assert run.shown().queued_gpu_names == ("RTX A5000", "RTX A4000")
