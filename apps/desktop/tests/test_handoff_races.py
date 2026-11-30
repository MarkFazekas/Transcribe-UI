"""Races and failures of a multi-queue run (plans/secure-gpus.md §5a): stops, vanished queued pods, releases, losers.

A user's stop of one queued pod never stops the claimant; a queued pod someone else removed ends
by the settle rule; a release cut short by R2 is finished at the next refresh, once; the claim
of another pod is never deleted; a pod that released the run but still lives keeps it open; a
successor that is still starting takes the run over; losers are recorded as seen.
"""

import logging
from datetime import timedelta

import pytest

from support.handoff import FINISHED, NO_TIME, NOON, READY, STARTING, HandoffRun
from support.launch import send, set_up_cloud
from support.monitor import REFRESH, refresh, write_log
from support.runpod_api import Failure
from support.runs import RunsWorld, seed_ready
from transcribe_contracts.claim_layout import released_report_key, run_claim_key
from transcribe_contracts.claims import RunClaim
from transcribe_ui.api.classes import Response
from transcribe_ui.runpod.constants import POD_TERMINATED, QUEUED_POD_CANCELLED
from transcribe_ui.runs.claims import DeadClaimant, release_dead_claimant
from transcribe_ui.runs.constants import (
    DEPLOY_SETTLE_S,
    ERROR_STOP_UNVERIFIED,
    LAUNCH_LOOKUP_GAP_S,
    LOSER_POD_PREFIX,
    PRICING_PREFIX,
)
from transcribe_ui.storage.errors import StorageError
from transcribe_ui.storage.r2 import R2ObjectStore

# A wait past a queued pod's settle time after it vanished, and past the gap between two lookups.
PAST_SETTLE = timedelta(seconds=DEPLOY_SETTLE_S + 1)
PAST_GAP = timedelta(seconds=LAUNCH_LOOKUP_GAP_S + 1)
# Not found.
NOT_FOUND = 404
# The R2 error a flaky store raises, its operation and its cause.
R2_UNREACHABLE = "r2_unreachable"
RELEASE_OPERATION = "release"
FAILURE_CAUSE = "ConnectError"
# The R2 steps of a release, in order: the report, the log, the status and log deletes, the claim delete.
RELEASE_STEPS = ("report", "log", "status", "worker_log", "claim")
# How long after its claim a claimant's deadline falls (the unit test's built status).
NAME_DEADLINE_AFTER = timedelta(hours=3)


@pytest.fixture
def run(runs_world: RunsWorld) -> HandoffRun:
    """A multi-queue run on the three cheapest GPUs (the cloud set up, the seeded batch's manifest published)."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return HandoffRun.launched(runs_world)


@pytest.fixture
def claimed(run: HandoffRun) -> HandoffRun:
    """The run with its first queued pod deployed, claimed and followed (seen)."""
    return run.with_claim()


def _error_code(response: Response) -> str | None:
    """Return the response's error code (None for an answer without an error)."""
    error = getattr(response, "error", None)
    return None if error is None else str(error.code)


def test_vanished_queued_stop_spares_the_claimant(claimed: HandoffRun) -> None:
    """`cancel_queued_pod` on a queued pod that reads 404 after the cancel: no pod is stopped by the run's name."""
    queued_id = claimed.queued[1]
    claimed.fail_queued_reads(1, Failure(), Failure(status=NOT_FOUND))
    response = send(claimed.world, "cancel_queued_pod", queued_pod_id=queued_id, confirm=True)
    assert (_error_code(response), claimed.pods()) == (ERROR_STOP_UNVERIFIED, [claimed.first])
    assert claimed.status() == "running"


def test_removed_queued_pods_end_by_the_settle_rule(claimed: HandoffRun) -> None:
    """Queued pods the owner's own cancel removed (404 to every read): ended after the settle time; the run finishes."""
    claimed.report(READY)
    claimed.forget(1, 2)
    for extra in (NO_TIME, PAST_SETTLE, PAST_GAP):
        claimed.later(extra)
    assert all(entry.ended for entry in claimed.payload().queued_pods[1:])
    claimed.report(FINISHED)
    claimed.end()
    claimed.later()
    payload = claimed.payload()
    assert (claimed.status(), payload.end_reason, payload.stop_error) == ("finished", "worker_finished", None)


def test_owner_cancel_then_desktop_stop(claimed: HandoffRun) -> None:
    """The owner cancelled a queued pod just before the desktop's stop: the desktop's cancel reads it ended."""
    claimed.report(READY)
    claimed.mark_queued(1, QUEUED_POD_CANCELLED)
    claimed.later()
    payload = claimed.payload()
    assert ([entry.ended for entry in payload.queued_pods[1:]], payload.stop_error) == ([True, True], None)


def test_deployed_during_the_stop_is_terminated(claimed: HandoffRun) -> None:
    """A queued pod that deploys as the rest is stopped: its pod is terminated; the run keeps its claimant."""
    claimed.report(READY)
    loser = claimed.deploy(1)
    claimed.later()
    assert (claimed.fake_pod(loser), claimed.payload().pod_id) == (None, claimed.first)


def test_unverified_loser_stop_keeps_the_run_open(claimed: HandoffRun) -> None:
    """A loser whose terminate does not take effect: the run stays open with `stop_unverified`, then ends once it does."""
    loser = claimed.deploy(1)
    claimed.later()
    claimed.settings().terminate_effective = False
    claimed.report(FINISHED)
    claimed.end()
    claimed.later()
    assert (claimed.status(), claimed.payload().stop_error, claimed.fake_pod(loser) is not None) == (
        "running",
        ERROR_STOP_UNVERIFIED,
        True,
    )
    claimed.settings().terminate_effective = True
    claimed.later()
    assert claimed.status() == "finished"


def test_losers_seen_ended_and_logged(claimed: HandoffRun, caplog: pytest.LogCaptureFixture) -> None:
    """A loser is recorded when listed, its end when it reads `TERMINATED` or leaves the list, each logged once."""
    caplog.set_level(logging.INFO, logger="transcribe_ui.runs.losers")
    claimed.settings().keep_terminal = True
    first, second = claimed.deploy(1), claimed.deploy(2)
    claimed.later()
    assert [loser.ended_at for loser in claimed.payload().losers] == [None, None]
    claimed.mark_pod(first, POD_TERMINATED)
    claimed.end(second)
    claimed.later()
    claimed.later()
    losers = claimed.payload().losers
    lines = [record.getMessage() for record in caplog.records if record.getMessage().startswith(LOSER_POD_PREFIX)]
    assert ({loser.pod_id for loser in losers}, all(loser.ended_at for loser in losers), len(lines)) == (
        {first, second},
        True,
        len(losers),
    )


def test_unsettled_live_claimant_is_left_alone(claimed: HandoffRun) -> None:
    """A claimant listed and starting (not ready), queued pods waiting: nothing is released or deleted."""
    claimed.report(STARTING)
    claimed.later()
    claimed.later()
    assert claimed.kept_claim_and_report() == (True, False)


def test_unseen_claimant_missing_early_is_kept(run: HandoffRun) -> None:
    """A claimant never seen that reads 404 within its deploy's settle time may be list lag: nothing is released."""
    pod_id = run.deploy(0)
    run.end(pod_id)
    run.claim(pod_id)
    run.later()
    run.later()
    assert run.kept_claim_and_report(pod_id) == (True, False)


@pytest.mark.parametrize("failing", RELEASE_STEPS)
def test_release_cut_short_is_finished_next_time(
    claimed: HandoffRun,
    monkeypatch: pytest.MonkeyPatch,
    failing: str,
) -> None:
    """R2 failing at one step of the desktop's release: the next refresh finishes it, one report, the claim deleted."""
    claimed.report(STARTING)
    write_log(claimed.world.store, claimed.run_id)
    claimed.end()
    flaky = FlakyStore(monkeypatch, RELEASE_STEPS.index(failing))
    flaky.arm()
    claimed.wait(timedelta(minutes=1))
    assert send(claimed.world, REFRESH).status == "error"
    monkeypatch.undo()
    claimed.later()
    keys = claimed.run_keys()
    reports = [key for key in keys if key.endswith(".json") and "/released-" in key]
    assert (reports, run_claim_key(claimed.run_id) in keys, claimed.status()) == (
        [released_report_key(claimed.run_id, claimed.first)],
        False,
        "queued",
    )


class FlakyStore:
    """Makes the app's R2 store fail once at the `fail_at`-th conditional put or delete (from 0)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, fail_at: int) -> None:
        """Fail at that step."""
        self.monkeypatch = monkeypatch
        self.fail_at = fail_at
        self.count = 0

    def arm(self) -> None:
        """Start failing (the monkeypatch undoes it)."""
        write_new = R2ObjectStore.write_new
        delete = R2ObjectStore.delete
        flaky = self

        def flaky_write(store: R2ObjectStore, key: str, body: bytes, content_type: str) -> bool:  # noqa: WPS430 -- wraps the saved method
            flaky.step()
            return write_new(store, key, body, content_type)

        def flaky_delete(store: R2ObjectStore, key: str) -> None:  # noqa: WPS430 -- wraps the saved method
            flaky.step()
            delete(store, key)

        self.monkeypatch.setattr(R2ObjectStore, "write_new", flaky_write)
        self.monkeypatch.setattr(R2ObjectStore, "delete", flaky_delete)

    def step(self) -> None:
        """Count one step; fail at the chosen one.

        Raises:
            StorageError: At the chosen step.
        """
        current = self.count
        self.count += 1
        if current == self.fail_at:
            raise StorageError(R2_UNREACHABLE, RELEASE_OPERATION, FAILURE_CAUSE)


def test_claim_of_another_pod_is_left_in_place(claimed: HandoffRun) -> None:
    """A release whose claim read names another pod (never the case for a gone claimant) leaves that claim alone."""
    stored = claimed.claim(claimed.first)
    other = RunClaim(run_id=claimed.run_id, pod_id="pod1", gpu="unknown", claimed_at=NOON)
    dead = DeadClaimant(other, None, NOON + NAME_DEADLINE_AFTER)
    release_dead_claimant(claimed.world.store, dead, NOON)
    body = claimed.world.store.read(run_claim_key(claimed.run_id))
    assert body == stored.model_dump_json().encode()


def test_live_released_pod_keeps_the_run_open(claimed: HandoffRun) -> None:
    """A pod that released the run but still lives keeps it open after the queues expired, until it is gone."""
    claimed.release()
    claimed.later()
    claimed.expire(1, 2)
    claimed.later()
    assert claimed.status() == "queued"
    claimed.end()
    claimed.later()
    assert (claimed.status(), claimed.payload().end_reason) == ("failed", "worker_failed")


def test_starting_successor_takes_over(claimed: HandoffRun) -> None:
    """The claimant dies unsettled while another pod of the run is still starting: the run is released to it."""
    successor = claimed.deploy(1)
    claimed.expire(2)
    claimed.later()
    claimed.report(STARTING)
    claimed.end()
    claimed.later()
    assert (claimed.status(), claimed.fake_pod(successor) is not None) == ("queued", True)
    assert run_claim_key(claimed.run_id) not in claimed.run_keys()
    claimed.claim(successor)
    claimed.later()
    assert claimed.payload().claimed_pod_id == successor


def test_summary_logged_after_a_release(claimed: HandoffRun, caplog: pytest.LogCaptureFixture) -> None:
    """A run released and then ended follows no pod, yet its pricing summary is logged with the release."""
    caplog.set_level(logging.INFO, logger="transcribe_ui.runs.pricing_summary")
    claimed.release()
    claimed.end()
    claimed.expire(1, 2)
    claimed.later()
    refresh(claimed.world)
    lines = [record.getMessage() for record in caplog.records if record.getMessage().startswith(PRICING_PREFIX)]
    assert len(lines) == 1
    assert "released=NVIDIA" in lines[0].replace('"', "")
