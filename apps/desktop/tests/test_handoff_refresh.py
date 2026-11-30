"""Following a multi-queue run (plans/secure-gpus.md §5a "The desktop"): its queued pods, its claim, its claimant.

The run follows only the pod its claim names, switching every per-pod field to it; it never ends
while a recorded queued pod may still deploy; once the claimant is settled the rest is stopped;
a claimant that died before it was ready is released by the desktop, in order, so a waiting
queued pod can take the run over.
"""

from datetime import timedelta

import pytest

from support.handoff import (
    FINISHED,
    READY,
    RELEASED_LOG,
    SELF_TEST_ERROR,
    STARTING,
    HandoffRun,
    Heartbeat,
    StoreSteps,
)
from support.launch import set_up_cloud
from support.monitor import write_log
from support.runs import JSON_TYPE, RunsWorld, seed_ready
from transcribe_contracts.claim_layout import released_log_key, released_report_key, run_claim_key
from transcribe_contracts.layout import run_lease_key, run_log_key, run_status_key
from transcribe_ui.runpod.constants import POD_TERMINATED, QUEUED_POD_CANCELLED, QUEUED_POD_QUEUED
from transcribe_ui.runs.constants import DEPLOY_SETTLE_S, RELEASE_DIED_ERROR

# The other queued pods still waiting.
BOTH_WAITING = (QUEUED_POD_QUEUED, QUEUED_POD_QUEUED)
# The other queued pods cancelled.
BOTH_CANCELLED = (QUEUED_POD_CANCELLED, QUEUED_POD_CANCELLED)
# How long a run waits before its second pod deploys (sleep and wake).
ASLEEP = timedelta(hours=1)
# The second claim's distance from the first.
LATER_CLAIM = timedelta(minutes=10)
# What the first claimant's worker log said before it died.
DIED_LOG = "worker started\n"
# The Secure price of the RTX A5000 in the fake catalog (USD per hour).
A5000_PRICE = 0.27
# A pod id that is not the claimant's.
OTHER_POD = "pod9999"


@pytest.fixture
def run(runs_world: RunsWorld) -> HandoffRun:
    """A multi-queue run on the three cheapest GPUs (the cloud set up, the seeded batch's manifest published)."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return HandoffRun.launched(runs_world)


@pytest.fixture
def claimed(run: HandoffRun) -> HandoffRun:
    """The run with its first queued pod deployed, claimed and followed (seen)."""
    with_claim = run.with_claim()
    assert with_claim.payload().pod_seen
    return with_claim


def test_gone_pod_waits_for_other_queued(run: HandoffRun) -> None:
    """A deployed pod that ends before any claim does not end the run while another queued pod waits."""
    first = run.deploy(0)
    run.later()
    assert run.payload().pod_id == first
    run.end(first)
    run.later()
    payload = run.payload()
    assert (run.status(), payload.pod_id, payload.ended_at) == ("queued", None, None)
    assert tuple(run.others()) == BOTH_WAITING


def test_sleep_and_wake_follows_the_claimant(run: HandoffRun) -> None:
    """A and B deployed, A gone, the claim names B: the run follows B with B's own per-pod fields; it stays open."""
    first = run.deploy(0)
    run.later()
    first_running = run.payload().first_running_at
    assert first_running is not None
    run.wait(ASLEEP)
    second = run.deploy(1)
    run.end(first)
    run.claim(second)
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


def test_switch_decides_nothing_more(run: HandoffRun) -> None:
    """The refresh that switches to a claimant that is gone already decides nothing; the next one releases."""
    first = run.deploy(0)
    run.later()
    run.claim(first)
    gone = run.fake_pod(first)
    assert gone is not None
    gone["status"] = POD_TERMINATED
    run.later()
    claim_key = run_claim_key(run.run_id)
    assert (run.payload().claimed_pod_id, claim_key in run.run_keys()) == (first, True)
    run.later()
    assert (claim_key in run.run_keys(), run.status()) == (False, "queued")


def test_claim_of_another_name_is_ignored(run: HandoffRun) -> None:
    """A claim naming a pod that is not one of the run's is treated as unreadable: never followed."""
    run.claim(run.stranger())
    run.later()
    payload = run.payload()
    assert (run.status(), payload.claimed_pod_id, payload.pod_id) == ("queued", None, None)


def test_unreadable_claim_decides_nothing(run: HandoffRun) -> None:
    """With an unreadable claim no end decision is made, even when the followed pod is gone."""
    first = run.deploy(0)
    run.later()
    run.expire(1, 2)
    run.world.store.write(run_claim_key(run.run_id), b"{not json", JSON_TYPE)
    run.end(first)
    run.later()
    assert (run.status(), run.payload().ended_at) == ("running", None)


def test_nothing_stopped_before_settled(claimed: HandoffRun) -> None:
    """The claimant starting (no `engine_ready`): every other queued pod keeps waiting; once ready, all are cancelled."""
    run = claimed
    first = run.first
    run.report(STARTING)
    run.later()
    assert tuple(run.others()) == BOTH_WAITING
    run.report(READY)
    run.later()
    assert tuple(run.others()) == BOTH_CANCELLED
    assert (run.pods(), run.status()) == ([first], "running")


def test_settled_claimant_stops_a_loser(run: HandoffRun) -> None:
    """Once the claimant is settled, another pod of the run (a loser) is terminated; the claimant is not."""
    first = run.deploy(0)
    loser = run.deploy(1)
    run.claim(first)
    run.later()
    run.report(READY, first)
    run.later()
    assert run.pods() == [first]
    assert run.fake_pod(loser) is None


def test_other_pods_status_does_not_settle(claimed: HandoffRun) -> None:
    """A `status.json` of another pod showing `engine_ready` does not settle the claimant: nothing is stopped."""
    run = claimed
    run.report(READY, OTHER_POD)
    run.later()
    assert tuple(run.others()) == BOTH_WAITING


def test_dead_claimant_released_in_order(claimed: HandoffRun, monkeypatch: pytest.MonkeyPatch) -> None:
    """A claimant gone before it was ready, a queued pod waiting: the report and log, the status and log deleted, the claim last."""
    run = claimed
    first = run.first
    run.report(STARTING)
    write_log(run.world.store, run.run_id, DIED_LOG)
    run.end()
    recorded = StoreSteps(monkeypatch)
    recorded.record()
    run.later()
    monkeypatch.undo()
    run_id = run.run_id
    assert recorded.steps == [
        ("put", released_report_key(run_id, first)),
        ("put", released_log_key(run_id, first)),
        ("delete", run_status_key(run_id)),
        ("delete", run_log_key(run_id)),
        ("delete", run_claim_key(run_id)),
    ]
    report = run.released_report()
    assert (report.reason, report.status.error, report.status.state) == ("died", RELEASE_DIED_ERROR, "failed")
    assert run.released_log() == DIED_LOG.encode()


def test_dead_claimant_leaves_the_run_queued(claimed: HandoffRun) -> None:
    """After the desktop's release the run follows nothing, records the release and leaves the queued pods waiting."""
    run = claimed
    first = run.first
    run.report(STARTING)
    run.end()
    run.later()
    payload = run.payload()
    assert (run.status(), payload.pod_id, payload.claimed_pod_id, payload.first_running_at) == (
        "queued",
        None,
        None,
        None,
    )
    assert [entry.pod_id for entry in payload.released] == [first]
    assert tuple(run.others()) == BOTH_WAITING


def test_dead_claimant_gets_a_built_report(claimed: HandoffRun) -> None:
    """A claimant that died before its first `status.json`: the report's status is built from the claim."""
    run = claimed
    first = run.first
    claimed_at = run.payload().claimed_at
    run.end()
    run.later()
    status = run.released_report().status
    assert (status.pod_id, status.started_at, status.done_jobs, status.error) == (
        first,
        claimed_at,
        0,
        RELEASE_DIED_ERROR,
    )
    assert status.updated_at >= status.started_at


def test_worker_release_goes_back_to_queued(claimed: HandoffRun) -> None:
    """The claimant released the run itself: it is recorded, the run waits again, nothing is cancelled."""
    run = claimed
    first = run.first
    run.release()
    run.later()
    payload = run.payload()
    assert (run.status(), payload.claimed_pod_id, payload.pod_status, payload.worker) == ("queued", None, None, None)
    assert [(entry.pod_id, entry.reason, entry.status.error) for entry in payload.released] == [
        (first, "self_test", SELF_TEST_ERROR),
    ]
    assert tuple(run.others()) == BOTH_WAITING
    assert [(each.gpu_name, each.state) for each in run.shown().handoffs] == [("RTX A4500", "waiting")]


def test_hand_off_shows_both_gpus(claimed: HandoffRun) -> None:
    """After a self-test failure on the A4500 the A5000 claims: the line says the run moved to the A5000."""
    run = claimed
    run.release()
    run.end()
    run.later()
    run.claim(run.deploy(1))
    assert [(each.gpu_name, each.reason, each.state, each.moved_to) for each in run.shown().handoffs] == [
        ("RTX A4500", "self_test", "moved", "RTX A5000"),
    ]


def test_release_then_expiry_is_worker_failed(claimed: HandoffRun) -> None:
    """After a release, the queued pods expiring end the run `failed` with the released report, not `queue_ended`."""
    run = claimed
    first = run.first
    run.release()
    run.end()
    run.later()
    run.expire(1, 2)
    shown = run.shown()
    payload = run.payload()
    assert (run.status(), payload.end_reason) == ("failed", "worker_failed")
    assert payload.final_status is not None
    assert (payload.final_status.pod_id, payload.final_status.error) == (first, SELF_TEST_ERROR)
    assert [(each.state, each.moved_to) for each in shown.handoffs] == [("ended", None)]


def test_last_release_by_claim_time(claimed: HandoffRun) -> None:
    """Two releases: the run's report is the one whose claim came last, whatever the pod ids or the order listed."""
    run = claimed
    first = run.first
    earlier = run.payload().claimed_at
    assert earlier is not None
    run.release(claimed_at=earlier)
    run.end()
    run.later()
    second = run.deploy(1)
    run.release(second, earlier + LATER_CLAIM)
    run.end(second)
    run.expire(2)
    run.later()
    # Its pod was never seen: it may be list lag until its deploy settled.
    run.later(timedelta(seconds=DEPLOY_SETTLE_S))
    payload = run.payload()
    assert [entry.pod_id for entry in payload.released] == [first, second]
    assert payload.final_status is not None
    assert payload.final_status.pod_id == second


def test_claimant_failed_run_stops_the_rest(claimed: HandoffRun) -> None:
    """A claimant that wrote a final `failed` (a run-wide failure) and ended: the rest is cancelled, the run fails."""
    run = claimed
    run.report(Heartbeat("failed", error="R2 failed"))
    run.end()
    run.later()
    payload = run.payload()
    assert (run.status(), payload.end_reason, payload.released) == ("failed", "worker_failed", ())
    assert tuple(run.others()) == BOTH_CANCELLED


def test_finished_claimant_gone_ends_the_run(claimed: HandoffRun) -> None:
    """A claimant that finished and left the pod list (404 after it was seen) is gone: the run finishes."""
    run = claimed
    run.report(READY)
    run.later()
    run.report(FINISHED)
    run.end()
    run.later()
    assert run.payload().end_reason == "worker_finished"


def test_name_deadline_until_a_claim(run: HandoffRun) -> None:
    """Until a claimant is recorded the deadline is the name deadline, though a pod of the run was seen running."""
    first = run.deploy(0)
    shown = run.shown()
    payload = run.payload()
    assert (payload.pod_id, payload.first_running_at is not None, shown.deadline) == (
        first,
        True,
        payload.name_deadline,
    )
    run.claim(first)
    assert run.shown().deadline < run.payload().name_deadline


def test_waiting_gpus_are_named(run: HandoffRun) -> None:
    """The run panel's queued GPUs: the display names of the queued pods still waiting, in the plan's order."""
    assert run.shown().queued_gpu_names == ("RTX A4500", "RTX A5000", "RTX A4000")
    run.deploy(0)
    assert run.shown().queued_gpu_names == ("RTX A5000", "RTX A4000")


def test_released_log_stays_as_written(claimed: HandoffRun) -> None:
    """The worker's own released log stays as it wrote it (the desktop never overwrites a release)."""
    run = claimed
    run.release()
    run.later()
    assert run.released_log() == RELEASED_LOG
