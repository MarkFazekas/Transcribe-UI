"""Round 2 of the launch (plans/secure-gpus.md §5a "Rounds"): a queued create per checked GPU, the first to start claims.

A `201` in round 2 ends the sequence with the queued pods made before kept; a full queue (`409`)
or a lasting `429` stops round 2 and the run is queued on what was made, or, with nothing made,
mapped as before; the budget ends round 2 the same way. The run says `multi_queue` before the
first round-2 create is sent, also when the pod it makes ends up alone; no body carries a flag
for it (the first pod whose GPU passes its self-test claims the run).
"""

from dataclasses import dataclass
from datetime import timedelta

import httpx
import pytest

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
    send,
    set_up_cloud,
)
from support.launch_steps import (
    FORBIDDEN,
    QUEUED,
    RATE_LIMITED_CREATE,
    REFUSED,
    AdvanceAt,
    confirmed_launch,
    is_pod_request,
    launched,
)
from support.monitor import end_pod, refresh, refreshed_run
from support.multi_queue import THREE, failed_report, write_failed
from support.runpod_api import Failure
from support.runs import RunsWorld, seed_ready
from transcribe_ui.api.classes import Response
from transcribe_ui.api.constants import ERROR_CANCELLED
from transcribe_ui.runpod.constants import HTTP_CONFLICT, QUEUED_POD_CANCELLED, QUEUED_POD_QUEUED
from transcribe_ui.runs import creating as creating_module
from transcribe_ui.runs.constants import ERROR_LAUNCH_REFUSED, LAUNCH_SEQUENCE_BUDGET_S
from transcribe_ui.runs.payloads import RunPayload
from transcribe_ui.runs.responses import LaunchWorkerResponse

# The env flag an earlier design sent to a multi-queue run's pods (never sent now).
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
# The pod requests of round 1.
ROUND_ONE_POSTS = len(ROUND_ONE)
# The status (and launch outcome) of a run waiting for a machine.
QUEUED_RUN = "queued"
# Both queued pods of a launch, cancelled.
BOTH_CANCELLED = (QUEUED_POD_CANCELLED, QUEUED_POD_CANCELLED)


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


def _only_run(world: RunsWorld) -> tuple[str, RunPayload]:
    """Return the status and payload of the world's only run."""
    return run_row(world, run_ids(world)[0])


def _only_payload(world: RunsWorld) -> RunPayload:
    """Return the payload of the world's only run."""
    return _only_run(world)[1]


def _error_code(response: Response) -> str | None:
    """Return the response's error code (None for an answer without an error)."""
    error = getattr(response, "error", None)
    return None if error is None else str(error.code)


def _queued_statuses(world: RunsWorld) -> tuple[str, ...]:
    """Return the fake's status of every queued pod it keeps."""
    fake = world.cloud.api.queued_pods
    return tuple(str(record.body["status"]) for record in fake.records.values())


def test_pod_after_two_queued_keeps_them(ready: RunsWorld) -> None:
    """A `201` on round 2's third create after two `202`s: `pod`, the two queued pods recorded and left waiting."""
    ready.cloud.settings.on_request = FreeFrom(ready, ROUND_ONE_POSTS + 3)
    ran = launched(ready, THREE)
    response = ran.response
    assert isinstance(response, LaunchWorkerResponse)
    assert (response.outcome, ran.steps) == ("pod", list(BOTH_ROUNDS))
    payload = _only_payload(ready)
    recorded = [entry.gpu_type_id for entry in payload.queued_pods]
    answered = [each.gpu_type_id for each in response.run.queued_pods]
    assert (recorded, answered, payload.pod_id is not None) == ([A4500, A5000], [A4500, A5000], True)
    assert tuple(str(entry["status"]) for entry in ready.cloud.api.queued_pods.listed()) == TWO_WAITING


def test_full_queue_after_two_queued(ready: RunsWorld) -> None:
    """A `409` (the account's queue is full) after two `202`s stops round 2: the run waits on those two."""
    ran = launched(ready, THREE, *(PASS,) * (ROUND_ONE_POSTS + 2), Failure(status=HTTP_CONFLICT))
    response = ran.response
    assert isinstance(response, LaunchWorkerResponse)
    assert (response.outcome, ran.status, ran.steps) == (QUEUED_RUN, QUEUED_RUN, list(BOTH_ROUNDS))
    assert len(_only_payload(ready).queued_pods) == len(ROUND_TWO[:2])


def test_full_queue_on_the_first_is_refused(ready: RunsWorld) -> None:
    """A `409` on the first queued create, nothing queued: mapped as before, `launch_refused` with 409."""
    ran = launched(ready, THREE, *(PASS,) * ROUND_ONE_POSTS, Failure(status=HTTP_CONFLICT))
    assert (ran.code, ran.details["http_status"], ran.status) == (ERROR_LAUNCH_REFUSED, HTTP_CONFLICT, "launch_failed")
    assert ran.steps == [*ROUND_ONE, ROUND_TWO[0]]


def test_budget_ends_round_two_after_one_queued(ready: RunsWorld) -> None:
    """The budget spent during round 2's first create: the run waits on that one, flagged as a multi-queue run."""
    at = ROUND_ONE_POSTS + 1
    ready.cloud.settings.on_request = AdvanceAt(ready, at, timedelta(seconds=LAUNCH_SEQUENCE_BUDGET_S + 1))
    ran = launched(ready, THREE)
    payload = _only_payload(ready)
    assert (ran.status, ran.steps, len(payload.queued_pods)) == (QUEUED_RUN, [*ROUND_ONE, ROUND_TWO[0]], 1)
    assert (payload.multi_queue, _flags(ready)) == (True, [False, False, False, False])


def test_ambiguous_create_adopts_every_queued(ready: RunsWorld) -> None:
    """A lost answer on round 2's second create: the lookup by name adopts both queued pods; nothing more is sent."""
    ran = launched(ready, THREE, *(PASS,) * (ROUND_ONE_POSTS + 1), Failure(lost_response=True))
    response = ran.response
    assert isinstance(response, LaunchWorkerResponse)
    assert (response.outcome, response.adopted, ran.steps) == (QUEUED_RUN, True, [*ROUND_ONE, *ROUND_TWO[:2]])
    payload = _only_payload(ready)
    listed = {str(entry["id"]) for entry in ready.cloud.api.queued_pods.listed()}
    assert {entry.queued_pod_id for entry in payload.queued_pods} == listed
    assert [entry.gpu_type_id for entry in payload.queued_pods] == [A4500, None]


def test_cancel_after_a_queued_pod_keeps_it(ready: RunsWorld) -> None:
    """A cancel before round 2's second create: the answer is `queued` on the queued pod made, which stays recorded."""
    cancel = CancelWhen(lambda: bool(ready.cloud.api.queued_pods.records))
    response = ready.leg.backend.execute_json(confirmed_launch(ready, THREE), cancel=cancel)
    assert isinstance(response, LaunchWorkerResponse), response
    status, payload = _only_run(ready)
    assert (response.outcome, status, len(payload.queued_pods), payload.multi_queue) == (
        QUEUED_RUN,
        QUEUED_RUN,
        1,
        True,
    )
    assert posts(ready) == ROUND_ONE_POSTS + 1


def test_cancel_before_any_queued_pod_fails(ready: RunsWorld) -> None:
    """A cancel before round 2's first create: nothing exists, the run is `launch_failed` and the cancel is answered."""
    cancel = CancelWhen(lambda: posts(ready) >= ROUND_ONE_POSTS)
    response = ready.leg.backend.execute_json(confirmed_launch(ready, THREE), cancel=cancel)
    assert (_error_code(response), _only_run(ready)[0]) == (ERROR_CANCELLED, "launch_failed")


@pytest.mark.parametrize("refusal", [REFUSED, FORBIDDEN])
def test_refused_middle_create_goes_on(ready: RunsWorld, refusal: int) -> None:
    """A 400 or 403 on round 2's second create goes on: the first and third are queued, every create kept."""
    ran = launched(ready, THREE, *(PASS,) * (ROUND_ONE_POSTS + 1), Failure(status=refusal))
    round_two = ran.kept[ROUND_ONE_POSTS:]
    kept = [(gpu_type, status) for gpu_type, status, _queue in round_two]
    assert (ran.status, ran.steps) == (QUEUED_RUN, list(BOTH_ROUNDS))
    assert kept == [(A4500, QUEUED), (A5000, refusal), (A4000, QUEUED)]
    assert [entry.gpu_type_id for entry in _only_payload(ready).queued_pods] == [A4500, A4000]


def test_lasting_rate_limit_after_a_queued_stops(ready: RunsWorld) -> None:
    """A 429 still there after its retries on round 2's second create stops round 2: queued on the first only."""
    ran = launched(ready, THREE, *(PASS,) * (ROUND_ONE_POSTS + 1), *RATE_LIMITED_CREATE)
    assert (ran.status, ran.steps[-1], len(_only_payload(ready).queued_pods)) == (
        QUEUED_RUN,
        ROUND_TWO[1],
        1,
    )
    assert ROUND_TWO[2] not in ran.steps


def test_crash_after_a_queued_answer_is_adopted(ready: RunsWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    """The app stops between round 2's first `202` and its record: a refresh adopts the queued pod by the run's name."""
    monkeypatch.setattr(creating_module, "record_queued", _crash)
    response = launch_on(ready, THREE)
    monkeypatch.undo()
    assert response.status == "error"
    run_id = run_ids(ready)[0]
    assert run_row(ready, run_id)[0] == "launching"
    ready.cloud.clock.advance(timedelta(minutes=1))
    refresh(ready)
    status, payload = run_row(ready, run_id)
    assert (status, payload.multi_queue, len(payload.queued_pods)) == (QUEUED_RUN, True, 1)


def test_cancel_stops_a_lost_answers_queued_pod(ready: RunsWorld) -> None:
    """A queued pod made by a create whose answer was lost, not listed at the lookup: `cancel_worker` still cancels it."""
    ready.cloud.settings.list_lag = timedelta(minutes=5)
    ran = launched(ready, THREE, *(PASS,) * (ROUND_ONE_POSTS + 1), Failure(lost_response=True))
    run_id = run_ids(ready)[0]
    assert (ran.status, len(run_row(ready, run_id)[1].queued_pods)) == (QUEUED_RUN, 1)
    ready.cloud.clock.advance(timedelta(minutes=10))
    response = send(ready, "cancel_worker", run_id=run_id, confirm=True)
    assert response.status == "ok", response
    assert (_queued_statuses(ready), run_row(ready, run_id)[0]) == (BOTH_CANCELLED, "cancelled")


def test_lone_round_two_pod_fails_the_run(ready: RunsWorld) -> None:
    """A `201` on round 2's first create: a multi-queue run alone; its GPU failing ends the run `worker_failed`."""
    ready.cloud.settings.on_request = FreeFrom(ready, ROUND_ONE_POSTS + 1)
    ran = launched(ready, THREE)
    run_id = run_ids(ready)[0]
    payload = run_row(ready, run_id)[1]
    assert (ran.steps, payload.multi_queue, payload.queued_pods) == ([*ROUND_ONE, ROUND_TWO[0]], True, ())
    pod_id = payload.pod_id
    assert pod_id is not None
    write_failed(ready, failed_report(run_id, pod_id, ready.now()))
    end_pod(ready, pod_id)
    ready.cloud.clock.advance(timedelta(minutes=1))
    shown = refreshed_run(ready, run_id)
    status, ended = run_row(ready, run_id)
    assert (status, ended.end_reason) == ("failed", "worker_failed")
    assert [(each.gpu_name, each.reason) for each in shown.failed_gpus] == [("RTX A4500", "self_test")]


def test_round_one_pod_is_a_single_pod(ready: RunsWorld) -> None:
    """A pod made in round 1 is a single pod: no flag in its body, no `multi_queue` on the run."""
    ready.cloud.settings.capacity = True
    response = launch_on(ready, THREE)
    assert response.status == "ok"
    assert (_flags(ready), _only_payload(ready).multi_queue) == ([False], False)
    assert posted_steps(ready) == list(ROUND_ONE[:1])


def _crash(*_args: object) -> None:
    """Stop the app (a raise) where a queued pod's answer would be recorded."""
    msg = "the app stopped here"
    raise RuntimeError(msg)
