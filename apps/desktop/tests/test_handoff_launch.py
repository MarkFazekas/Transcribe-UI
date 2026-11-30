"""Round 2 of the launch (plans/secure-gpus.md §5a "Rounds"): a queued create per checked GPU, the first to start claims.

A `201` in round 2 ends the sequence with the queued pods made before kept; a full queue (`409`)
or a lasting `429` stops round 2 and the run is queued on what was made, or, with nothing made,
mapped as before; the budget ends round 2 the same way. Every round-2 body of a multi-queue run
carries `TRANSCRIBE_HANDOFF=true`, and the run says `handoff` before the first one is sent, also
when the pod it makes ends up alone.
"""

from dataclasses import dataclass
from datetime import timedelta

import httpx
import pytest

from support.handoff import THREE, release
from support.launch import (
    A4000,
    A4500,
    A5000,
    CancelWhen,
    launch_on,
    posted_bodies,
    posted_steps,
    posts,
    run_ids,
    run_row,
    set_up_cloud,
)
from support.launch_steps import AdvanceAt, confirmed_launch, is_pod_request, launched
from support.monitor import end_pod, refresh
from support.runpod_api import Failure
from support.runs import RunsWorld, seed_ready
from transcribe_contracts.claims import RunClaim
from transcribe_ui.api.constants import ERROR_CANCELLED
from transcribe_ui.runpod.constants import HTTP_CONFLICT, QUEUED_POD_QUEUED
from transcribe_ui.runs.constants import ERROR_LAUNCH_REFUSED, LAUNCH_SEQUENCE_BUDGET_S
from transcribe_ui.runs.responses import LaunchWorkerResponse

# The handoff flag of a multi-queue run's round-2 bodies.
HANDOFF = "TRANSCRIBE_HANDOFF"
# Round 1 of a launch on the three cheapest: each one immediately.
ROUND_ONE = ((A4500, False), (A5000, False), (A4000, False))
# Round 2 of it: each one queued.
ROUND_TWO = ((A4500, True), (A5000, True), (A4000, True))
# Both rounds of it, in order.
BOTH_ROUNDS = (*ROUND_ONE, *ROUND_TWO)
# The queued pods left waiting after a pod started on the third create of round 2.
TWO_WAITING = (QUEUED_POD_QUEUED, QUEUED_POD_QUEUED)
# A request the fake carries out unchanged.
PASS = Failure()


@pytest.fixture
def ready(runs_world: RunsWorld) -> RunsWorld:
    """The cloud set up and the seeded batch uploaded, its manifest published; no free machine."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    runs_world.cloud.settings.capacity = False
    return runs_world


@dataclass(frozen=True)
class FreeFrom:
    """A request hook: machines are free from the `at_post`-th pod request on (from 1)."""

    world: RunsWorld
    at_post: int

    def __call__(self, request: httpx.Request) -> None:
        """Free the machines at that pod request."""
        if is_pod_request(request) and posts(self.world) == self.at_post:
            self.world.cloud.settings.capacity = True


def _flags(world: RunsWorld) -> list[bool]:
    return [HANDOFF in body["env"] for body in posted_bodies(world)]


def test_pod_after_two_queued_keeps_them(ready: RunsWorld) -> None:
    """A `201` on round 2's third create after two `202`s: `pod`, the two queued pods recorded and left waiting."""
    ready.cloud.settings.on_request = FreeFrom(ready, len(ROUND_ONE) + 3)
    ran = launched(ready, THREE)
    response = ran.response
    assert isinstance(response, LaunchWorkerResponse)
    assert (response.outcome, ran.steps) == ("pod", list(BOTH_ROUNDS))
    payload = run_row(ready, run_ids(ready)[0])[1]
    recorded = [entry.gpu_type_id for entry in payload.queued_pods]
    answered = [each.gpu_type_id for each in response.run.queued_pods]
    assert (recorded, answered, payload.pod_id is not None) == ([A4500, A5000], [A4500, A5000], True)
    assert tuple(str(entry["status"]) for entry in ready.cloud.api.queued_pods.listed()) == TWO_WAITING


def test_full_queue_after_two_queued(ready: RunsWorld) -> None:
    """A `409` (the account's queue is full) after two `202`s stops round 2: the run waits on those two."""
    ran = launched(ready, THREE, *(PASS,) * (len(ROUND_ONE) + 2), Failure(status=HTTP_CONFLICT))
    response = ran.response
    assert isinstance(response, LaunchWorkerResponse)
    assert (response.outcome, ran.status, ran.steps) == ("queued", "queued", list(BOTH_ROUNDS))
    assert len(run_row(ready, run_ids(ready)[0])[1].queued_pods) == len(ROUND_TWO[:2])


def test_full_queue_on_the_first_is_refused(ready: RunsWorld) -> None:
    """A `409` on the first queued create, nothing queued: mapped as before, `launch_refused` with 409."""
    ran = launched(ready, THREE, *(PASS,) * len(ROUND_ONE), Failure(status=HTTP_CONFLICT))
    assert (ran.code, ran.details["http_status"], ran.status) == (ERROR_LAUNCH_REFUSED, HTTP_CONFLICT, "launch_failed")
    assert ran.steps == [*ROUND_ONE, ROUND_TWO[0]]


def test_budget_ends_round_two_after_one_queued(ready: RunsWorld) -> None:
    """The budget spent during round 2's first create: the run waits on that one, flagged as a multi-queue run."""
    at = len(ROUND_ONE) + 1
    ready.cloud.settings.on_request = AdvanceAt(ready, at, timedelta(seconds=LAUNCH_SEQUENCE_BUDGET_S + 1))
    ran = launched(ready, THREE)
    payload = run_row(ready, run_ids(ready)[0])[1]
    assert (ran.status, ran.steps, len(payload.queued_pods)) == ("queued", [*ROUND_ONE, ROUND_TWO[0]], 1)
    assert (payload.handoff, _flags(ready)) == (True, [False, False, False, True])


def test_ambiguous_create_adopts_every_queued(ready: RunsWorld) -> None:
    """A lost answer on round 2's second create: the lookup by name adopts both queued pods; nothing more is sent."""
    ran = launched(ready, THREE, *(PASS,) * (len(ROUND_ONE) + 1), Failure(lost_response=True))
    response = ran.response
    assert isinstance(response, LaunchWorkerResponse)
    assert (response.outcome, response.adopted, ran.steps) == ("queued", True, [*ROUND_ONE, *ROUND_TWO[:2]])
    payload = run_row(ready, run_ids(ready)[0])[1]
    listed = {str(entry["id"]) for entry in ready.cloud.api.queued_pods.listed()}
    assert {entry.queued_pod_id for entry in payload.queued_pods} == listed
    assert [entry.gpu_type_id for entry in payload.queued_pods] == [A4500, None]


def test_cancel_after_a_queued_pod_keeps_it(ready: RunsWorld) -> None:
    """A cancel before round 2's second create: the queued pod made stays recorded and the run waits on it."""
    cancel = CancelWhen(lambda: bool(ready.cloud.api.queued_pods.records))
    response = ready.leg.backend.execute_json(confirmed_launch(ready, THREE), cancel=cancel)
    error = getattr(response, "error", None)
    assert error is not None
    assert error.code == ERROR_CANCELLED
    status, payload = run_row(ready, run_ids(ready)[0])
    assert (status, len(payload.queued_pods), payload.handoff) == ("queued", 1, True)


def test_lone_flagged_pod_released_ends_failed(ready: RunsWorld) -> None:
    """A `201` on round 2's first create: flagged and alone; its worker's release ends the run with its own error."""
    ready.cloud.settings.on_request = FreeFrom(ready, len(ROUND_ONE) + 1)
    ran = launched(ready, THREE)
    run_id = run_ids(ready)[0]
    payload = run_row(ready, run_id)[1]
    assert (ran.steps, payload.handoff, _flags(ready)[-1], payload.queued_pods) == (
        [*ROUND_ONE, ROUND_TWO[0]],
        True,
        True,
        (),
    )
    pod_id = payload.pod_id
    assert pod_id is not None
    released = release(ready, RunClaim(run_id=run_id, pod_id=pod_id, gpu="NVIDIA RTX A4500", claimed_at=ready.now()))
    end_pod(ready, pod_id)
    ready.cloud.clock.advance(timedelta(minutes=1))
    refresh(ready)
    status, ended = run_row(ready, run_id)
    assert (status, ended.end_reason) == ("failed", "worker_failed")
    assert ended.final_status is not None
    assert ended.final_status.error == released.status.error


def test_round_one_pod_is_not_flagged(ready: RunsWorld) -> None:
    """A pod made in round 1 is a single pod: no handoff flag, no `handoff` on the run."""
    ready.cloud.settings.capacity = True
    response = launch_on(ready, THREE)
    assert response.status == "ok"
    assert (_flags(ready), run_row(ready, run_ids(ready)[0])[1].handoff) == ([False], False)
    assert posted_steps(ready) == list(ROUND_ONE[:1])
