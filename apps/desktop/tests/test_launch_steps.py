"""The launch sequence's steps and outcomes (plans/secure-gpus.md §5, §5a): one create per checked GPU, then each one queued.

Each step's answer decides the next: a pod ends the sequence, a queued pod goes on to the next
queued create, an immediate step's 400 or 403 goes on, its final 429 skips to round 2, anything
else ends the run; an ambiguous answer is never followed by another create. Every sent step is
kept with its outcome.
"""

import pytest

from support.launch import (
    A4000,
    A4500,
    A5000,
    ADA,
    ORDERED,
    PRO4500,
    RTX3090,
    RTX4090,
    launch_on,
    posted_bodies,
    run_ids,
    run_row,
    set_up_cloud,
)
from support.launch_steps import (
    ALL_STEPS,
    FORBIDDEN,
    LAUNCH_FAILED,
    NO_BALANCE,
    QUEUED,
    RATE_LIMITED,
    RATE_LIMITED_CREATE,
    REFUSAL,
    REFUSED,
    ROUND_ONE,
    ROUND_TWO,
    Ran,
    launched,
)
from support.runpod_api import Failure
from support.runs import RunsWorld, seed_ready
from transcribe_ui.runpod.constants import ERROR_RUNPOD_KEY_SCOPE, HTTP_CREATED, HTTP_TOO_MANY_REQUESTS, MAX_ATTEMPTS
from transcribe_ui.runs.constants import ERROR_LAUNCH_REFUSED
from transcribe_ui.runs.responses import LaunchWorkerResponse

# Every candidate checked (the cheapest is checked anyway).
ALL = ORDERED
# The cheapest and the next one checked.
TWO = (A5000,)
# The number of candidates (the steps of each round of an all-checked launch).
SEVEN = len(ORDERED)
# The first two steps of a launch on two or more GPUs.
FIRST_TWO = ((A4500, False), (A5000, False))


@pytest.fixture
def ready(runs_world: RunsWorld) -> RunsWorld:
    """The cloud set up and the seeded batch uploaded, its manifest published."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return runs_world


def _outcome_of(ran: Ran) -> str | None:
    response = ran.response
    return response.outcome if isinstance(response, LaunchWorkerResponse) else None


def test_cheapest_answers_first(ready: RunsWorld) -> None:
    """With capacity on the A4500 the first step creates the pod; nothing more is sent."""
    ran = launched(ready, TWO)
    assert (_outcome_of(ran), ran.steps, ran.kept) == ("pod", [(A4500, False)], [(A4500, HTTP_CREATED, False)])


def test_refused_step_goes_on_to_the_next(ready: RunsWorld) -> None:
    """A 400 on the A4500 goes on: the A5000's immediate create makes the pod."""
    ran = launched(ready, TWO, REFUSAL)
    assert (_outcome_of(ran), ran.steps) == ("pod", list(FIRST_TWO))
    assert ran.kept == [(A4500, REFUSED, False), (A5000, HTTP_CREATED, False)]
    assert run_row(ready, run_ids(ready)[0])[1].gpu_type_id == A5000


def test_no_capacity_anywhere_queues_every_checked(ready: RunsWorld) -> None:
    """No capacity: seven immediate 400s, then a queued create (202) per checked GPU, in the plan's order."""
    ready.cloud.settings.capacity = False
    ran = launched(ready, ALL)
    assert (_outcome_of(ran), ran.steps) == ("queued", list(ALL_STEPS))
    assert [status for _gpu, status, _queued in ran.kept] == [*(REFUSED for _ in ORDERED), *(QUEUED for _ in ORDERED)]
    payload = run_row(ready, run_ids(ready)[0])[1]
    assert [entry.gpu_type_id for entry in payload.queued_pods] == list(ORDERED)
    assert (payload.handoff, payload.queued_pod_id) == (True, payload.queued_pods[0].queued_pod_id)


def test_bodies_differ_only_in_the_gpu_and_the_queue(ready: RunsWorld) -> None:
    """Every step's body is the same but for `gpu.id` and, in round 2, `queue` and the handoff flag."""
    ready.cloud.settings.capacity = False
    launch_on(ready, ALL)
    bodies = posted_bodies(ready)
    plain = bodies[0]
    round_one, round_two = bodies[:SEVEN], bodies[SEVEN:]
    for body, gpu_type in zip(round_one, ORDERED, strict=True):
        assert body == {**plain, "gpu": {**plain["gpu"], "id": gpu_type}}
    for body, gpu_type in zip(round_two, ORDERED, strict=True):
        flagged = {**plain["env"], "TRANSCRIBE_HANDOFF": "true"}
        expected = {**plain, "gpu": {**plain["gpu"], "id": gpu_type}, "env": flagged, "queue": body["queue"]}
        assert body == expected
    assert (plain["gpu"]["id"], "queue" in plain, "TRANSCRIBE_HANDOFF" in plain["env"]) == (A4500, False, False)


def test_only_the_checked_are_tried(ready: RunsWorld) -> None:
    """An unchecked GPU is never tried; the checked ones go in the plan's order, whatever the request's order."""
    ready.cloud.settings.capacity = False
    ran = launched(ready, (RTX4090, A4000))
    assert ran.steps == [
        (A4500, False),
        (A4000, False),
        (RTX4090, False),
        (A4500, True),
        (A4000, True),
        (RTX4090, True),
    ]


def test_only_the_cheapest_sends_one_queued_body(ready: RunsWorld) -> None:
    """The default (`gpu_types` empty) sends a single create, with `queue`, for the cheapest; no handoff flag."""
    ready.cloud.settings.capacity = False
    assert launched(ready, ()).steps == [(A4500, True)]
    assert "TRANSCRIBE_HANDOFF" not in posted_bodies(ready)[0]["env"]
    assert run_row(ready, run_ids(ready)[0])[1].handoff is False


def test_forbidden_step_goes_on(ready: RunsWorld) -> None:
    """A 403 on step 1 (no access to that GPU's pool) goes on to the next step."""
    ran = launched(ready, TWO, Failure(status=FORBIDDEN))
    assert (_outcome_of(ran), ran.steps) == ("pod", list(FIRST_TWO))


def test_forbidden_everywhere_is_the_key_code(ready: RunsWorld) -> None:
    """A key without pod write access gets 403 on every step: the last one's answer gives the key code."""
    ran = launched(ready, TWO, *(Failure(status=FORBIDDEN),) * 3)
    assert (ran.code, len(ran.steps), ran.status) == (ERROR_RUNPOD_KEY_SCOPE, 3, LAUNCH_FAILED)


def test_refused_everywhere_is_launch_refused(ready: RunsWorld) -> None:
    """A 400 on every step (no capacity, nothing queued) gives `launch_refused` with that status."""
    ran = launched(ready, ALL, *(REFUSAL,) * len(ALL_STEPS))
    assert (ran.code, ran.details["http_status"], len(ran.steps)) == (ERROR_LAUNCH_REFUSED, REFUSED, len(ALL_STEPS))
    assert (ran.end_reason, len(ran.kept)) == (LAUNCH_FAILED, len(ALL_STEPS))


def test_other_refusal_stops_the_sequence(ready: RunsWorld) -> None:
    """A 402 (no balance) on step 1 ends the run at once: no other GPU is tried."""
    ran = launched(ready, ALL, Failure(status=NO_BALANCE))
    assert (ran.code, ran.details["http_status"], ran.steps) == (ERROR_LAUNCH_REFUSED, NO_BALANCE, [(A4500, False)])


def test_rate_limit_retried_within_its_step(ready: RunsWorld) -> None:
    """A 429 on step 2 is retried there (the client's retry): the A5000 still makes the pod."""
    ran = launched(ready, (A5000, A4000), REFUSAL, RATE_LIMITED)
    assert (_outcome_of(ran), ran.steps) == ("pod", [*FIRST_TWO, (A5000, False)])


def test_lasting_rate_limit_skips_to_the_queued_step(ready: RunsWorld) -> None:
    """A 429 still there after the retries on step 2 skips steps 3 to 7; round 2 is sent next."""
    ready.cloud.settings.capacity = False
    ran = launched(ready, ALL, REFUSAL, *RATE_LIMITED_CREATE)
    retried = [(A5000, False) for _ in range(MAX_ATTEMPTS)]
    assert ran.steps == [(A4500, False), *retried, *ROUND_TWO]
    queued = [(gpu_type, QUEUED, True) for gpu_type, _queue in ROUND_TWO]
    assert ran.kept == [(A4500, REFUSED, False), (A5000, HTTP_TOO_MANY_REQUESTS, False), *queued]


def test_rate_limit_on_the_queued_step_is_final(ready: RunsWorld) -> None:
    """A 429 on the queued step after its retries ends the run as before: `launch_refused` with 429."""
    ran = launched(ready, ALL, REFUSAL, *RATE_LIMITED_CREATE, *RATE_LIMITED_CREATE)
    assert (ran.code, ran.details["http_status"], ran.steps[-1]) == (
        ERROR_LAUNCH_REFUSED,
        HTTP_TOO_MANY_REQUESTS,
        (A4500, True),
    )


def test_ambiguous_step_stops_and_adopts_by_name(ready: RunsWorld) -> None:
    """A lost answer on step 2 is never followed by another create: the pod is adopted by its name."""
    ran = launched(ready, ALL, REFUSAL, Failure(lost_response=True))
    response = ran.response
    assert isinstance(response, LaunchWorkerResponse)
    assert (response.outcome, response.adopted, ran.steps) == ("pod", True, list(FIRST_TWO))
    assert ran.kept == [(A4500, REFUSED, False), (A5000, None, False)]


def test_checked_candidates_kept_from_the_start(ready: RunsWorld) -> None:
    """`gpu_candidates` (the checked ids in the plan's order) is in the payload, also of a run whose first step failed."""
    launched(ready, (RTX3090, ADA, PRO4500), Failure(status=NO_BALANCE))
    payload = run_row(ready, run_ids(ready)[0])[1]
    assert payload.gpu_candidates == (A4500, ADA, RTX3090, PRO4500)


def test_queued_step_skips_a_forbidden_pool(ready: RunsWorld) -> None:
    """The cheapest refused access (403), the A5000 without capacity (400): the queued step waits for the A5000."""
    ready.cloud.settings.capacity = False
    ran = launched(ready, TWO, Failure(status=FORBIDDEN))
    assert (_outcome_of(ran), ran.steps) == ("queued", [*FIRST_TWO, (A5000, True)])
    assert ran.kept == [(A4500, FORBIDDEN, False), (A5000, REFUSED, False), (A5000, QUEUED, True)]


def test_forbidden_queued_step_on_a_dearer_gpu(ready: RunsWorld) -> None:
    """The queued step waits for the A5000 (the cheapest refused access); its own 403 ends the run with the key code."""
    ran = launched(ready, TWO, Failure(status=FORBIDDEN), REFUSAL, Failure(status=FORBIDDEN))
    assert (ran.code, ran.status, ran.steps) == (ERROR_RUNPOD_KEY_SCOPE, LAUNCH_FAILED, [*FIRST_TWO, (A5000, True)])
    assert ran.kept == [(A4500, FORBIDDEN, False), (A5000, REFUSED, False), (A5000, FORBIDDEN, True)]


def test_ambiguous_queued_step_adopts_the_queued_pod(ready: RunsWorld) -> None:
    """A lost answer on the queued (last) step: the queued pod it made is adopted by its name."""
    ready.cloud.settings.capacity = False
    passed = (Failure(),) * len(ORDERED)
    ran = launched(ready, ALL, *passed, Failure(lost_response=True))
    response = ran.response
    assert isinstance(response, LaunchWorkerResponse)
    assert (response.outcome, response.adopted, ran.steps) == ("queued", True, [*ROUND_ONE, ROUND_TWO[0]])
    assert ran.kept[-1] == (A4500, None, True)
    payload = run_row(ready, run_ids(ready)[0])[1]
    assert (payload.handoff, len(payload.queued_pods)) == (True, 1)
