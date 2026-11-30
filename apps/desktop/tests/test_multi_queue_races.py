"""Races of a multi-queue run (plans/secure-gpus.md §5a): the user's stops, vanished queued pods, the owner's cancel.

A user's stop of one queued pod never stops the claimant; a queued pod someone else removed ends
by the settle rule (two empty reads after its settle time) while the claimant works; a queued pod
the owner cancelled reads ended, and the run's end stops what is left without an error.
"""

from datetime import timedelta

import pytest

from support.launch import send, set_up_cloud
from support.multi_queue import FINISHED, NO_TIME, MultiQueueRun
from support.runpod_api import Failure
from support.runs import RunsWorld, seed_ready
from transcribe_ui.api.classes import Response
from transcribe_ui.runpod.constants import QUEUED_POD_CANCELLED
from transcribe_ui.runs.constants import DEPLOY_SETTLE_S, ERROR_STOP_UNVERIFIED, LAUNCH_LOOKUP_GAP_S

# A wait past a queued pod's settle time after it vanished, and past the gap between two lookups.
PAST_SETTLE = timedelta(seconds=DEPLOY_SETTLE_S + 1)
PAST_GAP = timedelta(seconds=LAUNCH_LOOKUP_GAP_S + 1)
# Not found.
NOT_FOUND = 404
# Both other queued pods cancelled.
BOTH_CANCELLED = (QUEUED_POD_CANCELLED, QUEUED_POD_CANCELLED)


@pytest.fixture
def run(runs_world: RunsWorld) -> MultiQueueRun:
    """A multi-queue run on the three cheapest GPUs (the cloud set up, the seeded batch's manifest published)."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return MultiQueueRun.launched(runs_world)


@pytest.fixture
def claimed(run: MultiQueueRun) -> MultiQueueRun:
    """The run with its first queued pod deployed, claimed, at work and followed (seen)."""
    return run.with_claim()


def _error_code(response: Response) -> str | None:
    """Return the response's error code (None for an answer without an error)."""
    error = getattr(response, "error", None)
    return None if error is None else str(error.code)


def test_vanished_queued_stop_spares_the_claimant(claimed: MultiQueueRun) -> None:
    """`cancel_queued_pod` on a queued pod that reads 404 after the cancel: no pod is stopped by the run's name."""
    queued_id = claimed.queued[1]
    claimed.fail_queued_reads(1, Failure(), Failure(status=NOT_FOUND))
    response = send(claimed.world, "cancel_queued_pod", queued_pod_id=queued_id, confirm=True)
    assert (_error_code(response), claimed.pods()) == (ERROR_STOP_UNVERIFIED, [claimed.first])
    assert claimed.status() == "running"


def test_removed_queued_pods_end_by_the_settle_rule(claimed: MultiQueueRun) -> None:
    """Queued pods the owner's own cancel removed (404 to every read): ended after the settle time; the run finishes."""
    claimed.forget(1, 2)
    for extra in (NO_TIME, PAST_SETTLE, PAST_GAP):
        claimed.later(extra)
    assert all(entry.ended for entry in claimed.payload().queued_pods[1:])
    claimed.report(FINISHED)
    claimed.end()
    claimed.later()
    payload = claimed.payload()
    assert (claimed.status(), payload.end_reason, payload.stop_error) == ("finished", "worker_finished", None)


def test_owner_cancel_then_desktop_stop(claimed: MultiQueueRun) -> None:
    """The owner cancelled one queued pod; the run's end cancels the other, and nothing errs."""
    claimed.mark_queued(1, QUEUED_POD_CANCELLED)
    claimed.later()
    assert claimed.payload().queued_pods[1].ended
    claimed.report(FINISHED)
    claimed.end()
    claimed.later()
    payload = claimed.payload()
    assert (claimed.status(), payload.stop_error, claimed.others()) == ("finished", None, BOTH_CANCELLED)
