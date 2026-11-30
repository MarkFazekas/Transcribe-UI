"""The launch sequence cancelled or interrupted between its steps (plans/secure-gpus.md §5).

A cancel is checked before every attempt, so it never lands between a create and its record: a
run cancelled between steps (or in a 429 wait) is `launch_failed` with only refusals kept, and
nothing exists. A crash leaves the run `launching`; it is resolved by its name later, adopting a
pod a step made, else settled from its last `sending_at`.
"""

from datetime import timedelta

import pytest

from support.launch import A4500, A5000, ORDERED, error_code, launch_on, posts, run_ids, run_row, send, set_up_cloud
from support.launch_steps import (
    LAUNCH_FAILED,
    RATE_LIMITED,
    REFUSAL,
    REFUSED,
    CancelWhen,
    CrashAt,
    confirmed_launch,
    crash,
    outcome,
)
from support.runs import RunsWorld, seed_ready
from transcribe_ui.api.constants import ERROR_CANCELLED, ERROR_INTERNAL
from transcribe_ui.runpod.constants import HTTP_TOO_MANY_REQUESTS
from transcribe_ui.runs import creating
from transcribe_ui.runs.constants import LAUNCH_LOOKUP_GAP_S, LAUNCH_SETTLE_S

# Pod requests sent by the time the first attempt of step 2 was answered.
TWO_POSTS = 2
# The request reconciling the runs.
RECONCILE = "reconcile_cloud"


@pytest.fixture
def ready(runs_world: RunsWorld) -> RunsWorld:
    """The cloud set up and the seeded batch uploaded, its manifest published."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return runs_world


def test_cancel_between_steps(ready: RunsWorld) -> None:
    """Cancelled after step 1 was refused: step 2 is never sent, the run is `launch_failed` with step 1 kept."""
    ready.cloud.api.fail("POST", "/v2/pods", REFUSAL)
    document = confirmed_launch(ready, ORDERED)
    response = ready.leg.backend.execute_json(document, cancel=CancelWhen(lambda: posts(ready) >= 1))
    ran = outcome(ready, response)
    assert (ran.code, len(ran.steps), ran.status, ran.end_reason) == (ERROR_CANCELLED, 1, LAUNCH_FAILED, LAUNCH_FAILED)
    assert ran.kept == [(A4500, REFUSED, False)]


def test_cancel_during_a_rate_limit_wait(ready: RunsWorld) -> None:
    """Cancelled while step 2 waits out a 429: nothing more is sent, nothing exists, the run is `launch_failed`."""
    ready.cloud.api.fail("POST", "/v2/pods", REFUSAL, RATE_LIMITED)
    document = confirmed_launch(ready, (A5000,))
    response = ready.leg.backend.execute_json(document, cancel=CancelWhen(lambda: posts(ready) >= TWO_POSTS))
    ran = outcome(ready, response)
    assert (ran.code, len(ran.steps), ran.status) == (ERROR_CANCELLED, TWO_POSTS, LAUNCH_FAILED)
    # The cancelled step keeps the 429 it was waiting out.
    assert ran.kept == [(A4500, REFUSED, False), (A5000, HTTP_TOO_MANY_REQUESTS, False)]
    assert ready.cloud.api.pods.live() == []


def test_crash_between_steps_settles(ready: RunsWorld) -> None:
    """A crash as step 2 is sent leaves a `launching` run; it settles from its last `sending_at`."""
    ready.cloud.api.fail("POST", "/v2/pods", REFUSAL)
    ready.cloud.settings.on_request = CrashAt(ready, TWO_POSTS)
    assert error_code(launch_on(ready, ORDERED)) == ERROR_INTERNAL
    ready.cloud.settings.on_request = None
    run_id = run_ids(ready)[0]
    status, payload = run_row(ready, run_id)
    assert (status, payload.sending_at is not None) == ("launching", True)
    for step in (timedelta(seconds=LAUNCH_SETTLE_S), timedelta(seconds=LAUNCH_LOOKUP_GAP_S)):
        ready.cloud.clock.advance(step)
        assert send(ready, RECONCILE).status == "ok"
    assert run_row(ready, run_id)[0] == LAUNCH_FAILED


def test_crash_right_after_a_pod_adopts_it(ready: RunsWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    """A crash right after step 2's 201 (before it is recorded): the run is resolved by its name and adopts the pod."""
    ready.cloud.api.fail("POST", "/v2/pods", REFUSAL)
    monkeypatch.setattr(creating, "_created", crash)
    assert error_code(launch_on(ready, ORDERED)) == ERROR_INTERNAL
    monkeypatch.undo()
    run_id = run_ids(ready)[0]
    assert run_row(ready, run_id)[0] == "launching"
    assert send(ready, RECONCILE).status == "ok"
    status, payload = run_row(ready, run_id)
    assert (status, payload.pod_id) == ("running", ready.cloud.api.pods.live()[0]["id"])
