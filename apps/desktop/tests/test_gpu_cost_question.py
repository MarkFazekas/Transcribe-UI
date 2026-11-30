"""The cost question of a launch (plans/secure-gpus.md §7) and the plan confirmation naming the GPUs.

A checked GPU more than 30% above the cheapest per 100 h of audio asks `launch_gpu_cost` (field
`confirm_gpu_cost`, the plan's fingerprint) at every start; with the plan unconfirmed too, both
are asked, the plan's first. A plan confirmed on other GPUs, or whose GPUs crossed the line after
a price change, is asked again.
"""

import math
from types import MappingProxyType
from typing import TYPE_CHECKING

import pytest

from support.confirm import confirmed_document
from support.launch import (
    A4000,
    A4500,
    A5000,
    ADA,
    LAUNCH,
    ORDERED,
    RTX3090,
    RTX4090,
    document,
    ok_as,
    plan_fingerprint,
    plan_of,
    posts,
    run_ids,
    run_row,
    send,
    set_up_cloud,
)
from support.runpod_api import FAKE_GPU_PRICES
from support.runs import RunsWorld, seed_ready
from transcribe_ui.api.classes import NeedsConfirmation, Response
from transcribe_ui.i18n.catalog import activate
from transcribe_ui.i18n.texts import code_text
from transcribe_ui.runs.constants import (
    EXPECTED_REAL_TIME_FACTOR,
    EXPECTED_STARTUP_S,
    GPU_CANDIDATES,
    HUNDRED_HOURS_AUDIO_S,
    PERCENT,
    SECONDS_PER_HOUR,
)
from transcribe_ui.runs.responses import LaunchWorkerResponse

if TYPE_CHECKING:
    from pydantic import JsonValue

# The confirmation codes.
PLAN_CODE = "launch_plan"
COST_CODE = "launch_gpu_cost"
# The cost per 100 h of audio of each GPU at the fake catalog's prices, by the plan's formula:
# price x (one typical start-up + 100 h x the typical pace / speed factor).
SPEEDS = MappingProxyType({candidate.gpu_type_id: float(candidate.speed_factor) for candidate in GPU_CANDIDATES})
HUNDRED_HOURS_COST = MappingProxyType(
    {
        gpu_type: FAKE_GPU_PRICES[gpu_type]
        * (EXPECTED_STARTUP_S + HUNDRED_HOURS_AUDIO_S * EXPECTED_REAL_TIME_FACTOR / SPEEDS[gpu_type])
        / SECONDS_PER_HOUR
        for gpu_type in ORDERED
    },
)
# A price that puts the RTX 4000 Ada just above the line (its order unchanged).
DEAR_ADA = 0.29


@pytest.fixture
def ready(runs_world: RunsWorld) -> RunsWorld:
    """The cloud set up and the seeded batch uploaded, its manifest published."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return runs_world


def _codes(response: Response) -> list[str]:
    assert isinstance(response, NeedsConfirmation), response
    return [confirmation.code for confirmation in response.confirmations]


def test_below_the_line_needs_no_cost_question(ready: RunsWorld) -> None:
    """With the first four checked, `confirm_fingerprint` alone starts the run."""
    four = [A5000, A4000, ADA]
    fingerprint = plan_fingerprint(ready, gpu_types=four)
    launched = send(ready, LAUNCH, gpu_types=four, confirm_fingerprint=fingerprint)
    assert ok_as(launched, LaunchWorkerResponse).outcome == "pod"


def test_the_cost_question(ready: RunsWorld) -> None:
    """A checked 3090: the plan's fingerprint alone asks only the cost question; both missing ask both; both start."""
    gpus = [RTX3090]
    fingerprint = plan_fingerprint(ready, gpu_types=gpus)
    only_cost = send(ready, LAUNCH, gpu_types=gpus, confirm_fingerprint=fingerprint)
    assert _codes(only_cost) == [COST_CODE]
    both = send(ready, LAUNCH, gpu_types=gpus)
    assert _codes(both) == [PLAN_CODE, COST_CODE]
    other = plan_fingerprint(ready, gpu_types=[RTX4090])
    stale = send(ready, LAUNCH, gpu_types=gpus, confirm_fingerprint=fingerprint, confirm_gpu_cost=other)
    assert _codes(stale) == [COST_CODE]
    assert (run_ids(ready), posts(ready)) == ([], 0)
    resent = ready.leg.backend.execute_json(confirmed_document(document(LAUNCH, gpu_types=gpus), both))
    assert ok_as(resent, LaunchWorkerResponse).outcome == "pod"


def test_the_cost_question_details_and_texts(ready: RunsWorld) -> None:
    """Its details name each GPU above the line with its figure and percent (rounded up); its texts follow them."""
    asked = send(ready, LAUNCH, gpu_types=[RTX4090, RTX3090])
    assert isinstance(asked, NeedsConfirmation)
    question = asked.confirmations[1]
    figures = [round(HUNDRED_HOURS_COST[gpu_type], 3) for gpu_type in (RTX3090, RTX4090)]
    extra = [_extra_percent(gpu_type) for gpu_type in (RTX3090, RTX4090)]
    assert question.details == {
        "gpu_names": ["RTX 3090", "RTX 4090"],
        "per_hundred_hours_usd": figures,
        "extra_percent": extra,
        "cheapest_name": "RTX A4500",
        "cheapest_per_hundred_hours_usd": round(HUNDRED_HOURS_COST[A4500], 3),
        "ratio_percent": 30,
    }
    assert (question.field, question.set_to) == ("confirm_gpu_cost", asked.confirmations[0].set_to)
    assert question.message.startswith(
        f"The RTX 3090 and the RTX 4090 cost more than 30% above the RTX A4500 per 100 h of audio (RTX 3090 "
        f"${figures[0]:.2f}, +{extra[0]}%; RTX 4090 ${figures[1]:.2f}, +{extra[1]}%; against $0.84).",
    )
    activate("en")
    assert code_text("confirmation", COST_CODE, question.details).startswith(question.message[:60])


def test_the_cost_question_texts_of_one_gpu() -> None:
    """One GPU above the line: its figures in the sentence, in English and in Hungarian."""
    details: dict[str, JsonValue] = {
        "gpu_names": ["RTX 3090"],
        "per_hundred_hours_usd": [1.605],
        "extra_percent": [93],
        "cheapest_name": "RTX A4500",
        "cheapest_per_hundred_hours_usd": 0.836,
        "ratio_percent": 30,
    }
    activate("en")
    english = code_text("confirmation", COST_CODE, details)
    assert english.startswith(
        "The RTX 3090 costs more than 30% above the RTX A4500 per 100 h of audio ($1.60, +93%, against $0.84). "
        "The machine starts on the first free GPU from the top",
    )
    activate("hu")
    hungarian = code_text("confirmation", COST_CODE, details, "<fell back>")
    activate("en")
    assert "RTX 3090" in hungarian
    assert "1,60" in hungarian
    assert hungarian != english


def test_a_price_crossing_the_line_asks_again(ready: RunsWorld) -> None:
    """A price change that moves a checked GPU above the line (same order) changes the fingerprint: both are asked."""
    gpus = [ADA]
    fingerprint = plan_fingerprint(ready, gpu_types=gpus)
    ready.cloud.settings.gpu_prices = {**FAKE_GPU_PRICES, ADA: DEAR_ADA}
    moved = plan_of(ready, gpu_types=gpus)
    assert [option.gpu_type_id for option in moved.gpu_options] == list(ORDERED)
    assert moved.fingerprint != fingerprint
    asked = send(ready, LAUNCH, gpu_types=gpus, confirm_fingerprint=fingerprint)
    assert _codes(asked) == [PLAN_CODE, COST_CODE]


def test_the_changed_plan_names_the_gpus(ready: RunsWorld) -> None:
    """A plan confirmed on other GPUs asks again; its text and details name the checked GPUs in order."""
    old = plan_fingerprint(ready)
    asked = send(ready, LAUNCH, gpu_types=[A4000], confirm_fingerprint=old)
    assert isinstance(asked, NeedsConfirmation)
    confirmation = asked.confirmations[0]
    assert confirmation.message.startswith("The plan changed since it was confirmed")
    assert "on RTX A4500, then RTX A4000;" in confirmation.message
    details = confirmation.details
    assert (details["gpu_types"], details["gpu_names"], details["changed"]) == (
        [A4500, A4000],
        ["RTX A4500", "RTX A4000"],
        True,
    )
    activate("en")
    shown = code_text("confirmation", PLAN_CODE, details)
    assert "RTX A4500, RTX A4000" in shown


def test_a_cli_flow_on_chosen_gpus(ready: RunsWorld) -> None:
    """JSON requests as a script sends them: the same `gpu_types` launch on the plan's fingerprint; others ask again."""
    fingerprint = plan_fingerprint(ready, gpu_types=[A5000])
    asked = send(ready, LAUNCH, gpu_types=[A4000], confirm_fingerprint=fingerprint)
    assert _codes(asked) == [PLAN_CODE]
    launched = send(ready, LAUNCH, gpu_types=[A5000], confirm_fingerprint=fingerprint)
    run = ok_as(launched, LaunchWorkerResponse).run
    assert run_row(ready, run.run_id)[1].gpu_candidates == (A4500, A5000)


def _extra_percent(gpu_type: str) -> int:
    """Return how many percent above the cheapest the GPU is by the formula, rounded up."""
    return math.ceil((HUNDRED_HOURS_COST[gpu_type] / HUNDRED_HOURS_COST[A4500] - 1) * PERCENT)
