"""The launch sequence's budget and the lease window (plans/secure-gpus.md §5), on the test's clock.

The budget starts just before the lease write: no immediate step starts after
`IMMEDIATE_STEPS_BUDGET_S`, no step after `LAUNCH_SEQUENCE_BUDGET_S`. A step the budget no longer
allows is not sent; the last answer is then mapped as the last step's, or `launch_too_slow` when
nothing was sent. The lease window covers the latest create's send, its list lag and the clock
difference, so another computer never drops the lease of a run whose pod may still come.
"""

from datetime import datetime, timedelta

import pytest

from support.launch import A4500, A5000, ORDERED, launch_on, posts, run_ids, run_row, set_up_cloud
from support.launch_steps import (
    ATTEMPT,
    FORBIDDEN,
    LAUNCH_FAILED,
    RATE_LIMITED_CREATE,
    REFUSAL,
    AdvanceAt,
    FullWaits,
    Ran,
    TimedAttempts,
    launched,
    outcome,
    slow_lease_listing,
)
from support.runpod_api import Failure
from support.runs import RunsWorld, seed_ready
from transcribe_ui.i18n.texts import code_text
from transcribe_ui.runpod.constants import (
    CONNECT_TIMEOUT_S,
    ERROR_RUNPOD_KEY_SCOPE,
    HTTP_CREATED,
    HTTP_TOO_MANY_REQUESTS,
    MAX_ATTEMPTS,
    READ_TIMEOUT_S,
    RETRY_AFTER_MAX_S,
)
from transcribe_ui.runs.classes import CostEstimate, GpuOption
from transcribe_ui.runs.constants import (
    CREATE_BOUND_S,
    ERROR_LAUNCH_REFUSED,
    ERROR_LAUNCH_TOO_SLOW,
    HEARTBEAT_MARGIN_S,
    IMMEDIATE_STEPS_BUDGET_S,
    LAUNCH_SEQUENCE_BUDGET_S,
    LAUNCH_SETTLE_S,
    LEASE_LAUNCH_WINDOW_S,
    QUEUE_MIN_LEFT_S,
    WAIT_MIN_S,
)
from transcribe_ui.runs.launch_walk import LaunchWalk, Step, immediate_steps
from transcribe_ui.runs.responses import LaunchWorkerResponse

# The lease window the plan derives: 600 + 240 + 440 + 300 s.
PLAN_WINDOW_S = 1580
# A moment of the unit tests.
NOON = datetime.fromisoformat("2026-11-30T12:00:00+00:00")
# A second.
SECOND = timedelta(seconds=1)
# The attempts of a queued step with the shortest wait whose last one went without `queue`: sent
# at 0, 100, 200 and 300 s (each attempt takes 40 s and each 429 wait 60 s; 300 s of wait).
LATE_ATTEMPTS = ((A4500, True), (A4500, True), (A4500, True), (A4500, False))
# Rate limits on the queued step until its fourth attempt, the first without `queue`.
UNTIL_THE_LATE_ATTEMPT = RATE_LIMITED_CREATE[: len(LATE_ATTEMPTS) - 1]
# The option of the unit tests (its figures do not matter there).
OPTION = GpuOption.model_validate(
    {
        "gpu_type_id": A4500,
        "name": "RTX A4500",
        "vram_gb": 20,
        "price_per_hour_usd": 0.25,
        "price_source": "catalog",
        "speed_factor": 0.93,
        "speed_source": "derived",
        "per_hundred_hours_usd": 0.836,
        "cost_ratio": 1,
        "extra_percent": 0,
        "above_cost_ratio": False,
        "cost": CostEstimate.model_validate(
            {"low_usd": 0, "high_usd": 0, "price_per_hour_usd": 0.25, "price_source": "catalog"},
        ),
        "checked": True,
        "required": True,
    },
)


@pytest.fixture
def ready(runs_world: RunsWorld) -> RunsWorld:
    """The cloud set up and the seeded batch uploaded, its manifest published."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return runs_world


def test_immediate_share_spent_goes_to_the_queued_step(ready: RunsWorld) -> None:
    """Past the immediate share after step 2, steps 3 to 7 are skipped and round 2 is still sent."""
    ready.cloud.settings.capacity = False
    ready.cloud.settings.on_request = AdvanceAt(ready, 2, timedelta(seconds=IMMEDIATE_STEPS_BUDGET_S) + SECOND)
    ran = launched(ready, ORDERED)
    assert isinstance(ran.response, LaunchWorkerResponse)
    round_two = [(gpu_type, True) for gpu_type in ORDERED]
    assert (ran.response.outcome, ran.steps) == ("queued", [(A4500, False), (A5000, False), *round_two])


def test_whole_budget_spent_maps_the_last_answer(ready: RunsWorld) -> None:
    """Past the whole budget after a 403 on step 1, nothing more is sent; that 403 gives the key code."""
    ready.cloud.settings.on_request = AdvanceAt(ready, 1, timedelta(seconds=LAUNCH_SEQUENCE_BUDGET_S) + SECOND)
    ran = launched(ready, ORDERED, Failure(status=FORBIDDEN))
    assert (ran.code, len(ran.steps), ran.status) == (ERROR_RUNPOD_KEY_SCOPE, 1, LAUNCH_FAILED)


def test_slow_immediate_step_starves_the_queued_one(ready: RunsWorld) -> None:
    """One immediate step slowed past the budget by its 429 waits: the queued step is not sent."""
    ready.cloud.sleeps.on_wait = FullWaits(ready)
    ready.cloud.settings.on_request = AdvanceAt(ready, 1, ATTEMPT)
    ran = launched(ready, (A5000,), *RATE_LIMITED_CREATE)
    assert (ran.code, ran.details["http_status"], ran.status) == (
        ERROR_LAUNCH_REFUSED,
        HTTP_TOO_MANY_REQUESTS,
        LAUNCH_FAILED,
    )
    assert ran.steps == [(A4500, False) for _ in range(MAX_ATTEMPTS)]


def test_budget_spent_before_the_first_step(ready: RunsWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    """A slow lease listing spends the budget: nothing is sent, the run is `launch_failed`, `launch_too_slow`."""
    slow_lease_listing(monkeypatch, ready, timedelta(seconds=LAUNCH_SEQUENCE_BUDGET_S) + SECOND)
    ran = outcome(ready, launch_on(ready, ORDERED))
    payload = run_row(ready, run_ids(ready)[0])[1]
    assert (ran.code, posts(ready), ran.status) == (ERROR_LAUNCH_TOO_SLOW, 0, LAUNCH_FAILED)
    assert (payload.posted_at, payload.sending_at, payload.launch_attempts) == (None, None, ())


@pytest.mark.parametrize(
    ("gpu_types", "late_s"),
    [(ORDERED, IMMEDIATE_STEPS_BUDGET_S), ((), LAUNCH_SEQUENCE_BUDGET_S)],
)
def test_last_send_within_the_lease_window(
    ready: RunsWorld,
    monkeypatch: pytest.MonkeyPatch,
    gpu_types: tuple[str, ...],
    late_s: int,
) -> None:
    """Rate limited throughout, each step starting as late as the budget allows: the last send stays in the window.

    Every attempt takes its longest normal time and every wait its full `Retry-After`.
    """
    timed = TimedAttempts(ready)
    ready.cloud.settings.on_request = timed
    ready.cloud.sleeps.on_wait = FullWaits(ready)
    ready.cloud.api.fail("POST", "/v2/pods", *RATE_LIMITED_CREATE * (len(ORDERED) + 1))
    started = ready.now()
    slow_lease_listing(monkeypatch, ready, timedelta(seconds=late_s))
    assert outcome(ready, launch_on(ready, gpu_types)).code == ERROR_LAUNCH_REFUSED
    latest = (max(timed.sent) - started).total_seconds()
    assert latest <= LEASE_LAUNCH_WINDOW_S - LAUNCH_SETTLE_S - HEARTBEAT_MARGIN_S
    assert latest <= LAUNCH_SEQUENCE_BUDGET_S + CREATE_BOUND_S


def test_lease_window_covers_the_latest_create() -> None:
    """The window: the latest create (budget + one create's bound), its list lag and the clock margin (1580 s)."""
    bound = MAX_ATTEMPTS * (CONNECT_TIMEOUT_S + READ_TIMEOUT_S) + (MAX_ATTEMPTS - 1) * RETRY_AFTER_MAX_S
    window = LAUNCH_SETTLE_S + LAUNCH_SEQUENCE_BUDGET_S + CREATE_BOUND_S + HEARTBEAT_MARGIN_S
    assert (CREATE_BOUND_S, LEASE_LAUNCH_WINDOW_S, window) == (bound, window, PLAN_WINDOW_S)


def test_queue_only_while_a_minute_of_the_wait_is_left() -> None:
    """The last step carries `queue` only while at least `QUEUE_MIN_LEFT_S` of the wait is left; an immediate one never."""
    walk = LaunchWalk("run", NOON)
    queued, immediate = Step(OPTION, queued=True), Step(OPTION, queued=False)
    left = timedelta(seconds=QUEUE_MIN_LEFT_S)
    assert walk.queues(queued, NOON + left, NOON)
    assert not walk.queues(queued, NOON + left - SECOND, NOON)
    assert not walk.queues(immediate, NOON + left * 2, NOON)


def test_steps_of_one_and_of_several() -> None:
    """One checked GPU gives only one queued create; several give each one immediately, then each one queued (a multi-queue run)."""
    walk = LaunchWalk("run", NOON)
    assert (immediate_steps([OPTION]), [step.multi_queue for step in walk.queued_steps([OPTION])]) == ((), [False])
    assert [step.queued for step in immediate_steps([OPTION, OPTION])] == [False, False]
    assert [step.multi_queue for step in walk.queued_steps([OPTION, OPTION])] == [True, True]


def test_budget_allows_by_kind_of_step() -> None:
    """An immediate step may start until the immediate share, the queued one until the whole budget."""
    walk = LaunchWalk("run", NOON)
    queued, immediate = Step(OPTION, queued=True), Step(OPTION, queued=False)
    share = NOON + timedelta(seconds=IMMEDIATE_STEPS_BUDGET_S)
    whole = NOON + timedelta(seconds=LAUNCH_SEQUENCE_BUDGET_S)
    assert (walk.allows(immediate, share), walk.allows(immediate, share + SECOND)) == (True, False)
    assert (walk.allows(queued, whole), walk.allows(queued, whole + SECOND)) == (True, False)


def test_late_queued_attempt_drops_the_queue(ready: RunsWorld) -> None:
    """Each attempt's body is built as it is sent: a 429 retry with less than a minute of the wait left has no `queue`."""
    ready.cloud.settings.on_request = TimedAttempts(ready)
    ready.cloud.sleeps.on_wait = FullWaits(ready)
    ran = launched(ready, (), *RATE_LIMITED_CREATE[1:], wait_s=WAIT_MIN_S)
    assert isinstance(ran.response, LaunchWorkerResponse)
    # The wait is 300 s; each attempt takes 40 s and each wait 60 s: sent at 0, 100, 200, 300 and 400 s.
    assert ran.steps == [(A4500, True), (A4500, True), (A4500, True), (A4500, False), (A4500, False)]
    assert (ran.response.outcome, ran.kept) == ("pod", [(A4500, HTTP_CREATED, False)])


def _late_attempt(ready: RunsWorld, answer: Failure) -> Ran:
    """Launch on the cheapest with the shortest wait; the queued step's fourth attempt (without `queue`) gets `answer`."""
    ready.cloud.settings.on_request = TimedAttempts(ready)
    ready.cloud.sleeps.on_wait = FullWaits(ready)
    return launched(ready, (), *UNTIL_THE_LATE_ATTEMPT, answer, wait_s=WAIT_MIN_S)


def test_late_ambiguous_attempt_is_kept_without_queue(ready: RunsWorld) -> None:
    """A lost answer on a late attempt without `queue`: the step is kept with no status and no `queue`, the pod adopted."""
    ran = _late_attempt(ready, Failure(lost_response=True))
    assert isinstance(ran.response, LaunchWorkerResponse)
    assert (ran.response.outcome, ran.response.adopted, tuple(ran.steps)) == ("pod", True, LATE_ATTEMPTS)
    assert ran.kept == [(A4500, None, False)]


def test_late_refused_attempt_is_launch_refused(ready: RunsWorld) -> None:
    """A 400 on a late attempt without `queue` (no free machine) ends the run `launch_refused`, said so in its text."""
    ran = _late_attempt(ready, REFUSAL)
    assert (ran.code, ran.details["http_status"], ran.status, tuple(ran.steps)) == (
        ERROR_LAUNCH_REFUSED,
        REFUSAL.status,
        LAUNCH_FAILED,
        LATE_ATTEMPTS,
    )
    assert ran.kept == [(A4500, REFUSAL.status, False)]
    assert "none was free" in code_text("error", ERROR_LAUNCH_REFUSED, ran.details)
