"""The GPU options of a plan (plans/secure-gpus.md §7): their figures, their order, the cost line, the checked set.

The plan lists the seven candidates, cheapest per 100 h of audio first, priced from the fake
catalog (the Runpod list of 2026-11-30 unless a test changes it). The cheapest is always checked;
an option more than 30% above it is above the cost line (compared exactly).
"""

from types import MappingProxyType

import pytest

from support.launch import (
    A4000,
    A4500,
    A5000,
    ADA,
    LAUNCH,
    ORDERED,
    PLAN,
    PRO4500,
    RTX3090,
    RTX4090,
    error_of,
    launch_on,
    plan_of,
    posted_steps,
    posts,
    run_ids,
    send,
    set_up_cloud,
)
from support.runpod_api import FAKE_GPU_PRICES
from support.runs import RunsWorld, seed_ready
from transcribe_ui.runpod.classes import GpuCandidate
from transcribe_ui.runs.classes import LaunchScope
from transcribe_ui.runs.constants import (
    COST_CONFIRM_RATIO,
    COST_DECIMALS,
    ERROR_GPU_TYPE_UNKNOWN,
    EXPECTED_REAL_TIME_FACTOR,
    EXPECTED_STARTUP_S,
    GPU_CANDIDATES,
    HUNDRED_HOURS_AUDIO_S,
    LOSER_STARTUP_S,
    SECONDS_PER_HOUR,
)
from transcribe_ui.runs.estimate import GpuChoice, launch_plan
from transcribe_ui.runs.gpu_options import Prices

# The GPUs above the cost line at the fake catalog's prices (the RTX 4000 Ada is just below it).
ABOVE = (RTX3090, PRO4500, RTX4090)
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
# How close a rounded figure of the plan is to the formula's (it keeps 3 decimals, the ratio 4).
FIGURE_TOLERANCE = 0.0005
RATIO_TOLERANCE = 0.0001
# A price that puts the RTX A5000 first.
CHEAP_A5000 = 0.2
# The candidates after the cheapest: none of them checked by default.
UNCHECKED = len(ORDERED) - 1
# The percent above the cheapest exactly at the cost line.
EXACT_LINE_PERCENT = 30
# The percent above the cheapest of 0.27 against 0.20 (exactly 35).
ABOVE_LINE_PERCENT = 35
# Catalog prices that are not usable (the candidate is priced at its fallback).
UNUSABLE_PRICES = (0, -0.5)
# An id that is not a candidate.
UNKNOWN_GPU = "NVIDIA H100 80GB HBM3"


@pytest.fixture
def ready(runs_world: RunsWorld) -> RunsWorld:
    """The cloud set up and the seeded batch uploaded, its manifest published."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return runs_world


def _priced_scope() -> LaunchScope:
    return LaunchScope(batches=(), unreadable=(), pending_jobs=0, pending_duration_s=0, fingerprint="scope")


def test_options_ordered_by_cost_per_hundred_hours(ready: RunsWorld) -> None:
    """Cheapest per 100 h of audio first, not per GPU hour: the A4000 ($0.25/h) comes after the A5000 ($0.27/h)."""
    options = plan_of(ready).gpu_options
    assert tuple(option.gpu_type_id for option in options) == ORDERED
    assert [(option.checked, option.required) for option in options] == [
        (True, True),
        *((False, False) for _ in range(UNCHECKED)),
    ]
    shown = {option.gpu_type_id: option.per_hundred_hours_usd for option in options}
    assert shown == {
        gpu_type: pytest.approx(figure, abs=FIGURE_TOLERANCE) for gpu_type, figure in HUNDRED_HOURS_COST.items()
    }
    sources = [(option.price_source, option.speed_source) for option in options]
    assert sources[:2] == [("catalog", "derived"), ("catalog", "measured")]


def test_the_cost_line(ready: RunsWorld) -> None:
    """The A5000, A4000 and 4000 Ada are below 30% above the cheapest; the 3090, PRO 4500 and 4090 above it."""
    options = plan_of(ready, gpu_types=list(ORDERED)).gpu_options
    above = tuple(option.gpu_type_id for option in options if option.above_cost_ratio)
    ratios = {option.gpu_type_id: option.cost_ratio for option in options}
    assert above == ABOVE
    assert ratios[A4500] == 1
    assert ratios[ADA] == pytest.approx(HUNDRED_HOURS_COST[ADA] / HUNDRED_HOURS_COST[A4500], abs=RATIO_TOLERANCE)
    assert ratios[ADA] < float(COST_CONFIRM_RATIO) < ratios[RTX3090]


@pytest.mark.parametrize(
    ("price", "above", "extra"),
    [(0.26, False, EXACT_LINE_PERCENT), (0.27, True, ABOVE_LINE_PERCENT)],
)
def test_the_line_is_exact(*, price: float, above: bool, extra: int) -> None:
    """With speed 1.0 the figure is price x 187 min exactly: 0.26 against 0.20 is exactly 1.3, not above; 0.27 is.

    The percent above the cheapest comes from the exact ratio: exactly 30 at the line, never 31.
    """
    cheap = GpuCandidate.of_row(("CHEAP", "Cheap", 16, "1.0", "measured", "0.2"))
    gpus = (cheap, cheap.model_copy(update={"gpu_type_id": "OTHER", "name": "Other"}))
    choice = GpuChoice(gpus, Prices({"CHEAP": 0.2, "OTHER": price}), ("OTHER",))
    options = launch_plan(_priced_scope(), choice, test_mode=False).gpu_options
    assert [option.above_cost_ratio for option in options] == [False, above]
    assert [option.extra_percent for option in options] == [0, extra]


def test_catalog_prices_decide_the_cheapest(ready: RunsWorld) -> None:
    """A cheaper A5000 in the catalog comes first, is required, and is the first GPU round 2 queues for."""
    ready.cloud.settings.gpu_prices = {**FAKE_GPU_PRICES, A5000: CHEAP_A5000}
    options = plan_of(ready).gpu_options
    assert (options[0].gpu_type_id, options[0].required, options[1].gpu_type_id) == (A5000, True, A4500)
    ready.cloud.settings.capacity = False
    launch_on(ready, (A4500,))
    assert posted_steps(ready) == [(A5000, False), (A4500, False), (A5000, True), (A4500, True)]


def test_the_cheapest_is_always_checked(ready: RunsWorld) -> None:
    """`gpu_types` without the cheapest still checks it; the order, repeats or naming it change nothing."""
    plan = plan_of(ready, gpu_types=[A4000])
    assert [option.gpu_type_id for option in plan.gpu_options if option.checked] == [A4500, A4000]
    same = plan_of(ready, gpu_types=[A4000, A4500, A4000])
    assert same.fingerprint == plan.fingerprint
    assert plan_of(ready, gpu_types=[A5000]).fingerprint != plan.fingerprint


def test_an_unknown_gpu_type_is_refused(ready: RunsWorld) -> None:
    """An id that is not a candidate: `gpu_type_unknown` from both requests; nothing is launched or recorded."""
    for action in (PLAN, LAUNCH):
        code, details = error_of(send(ready, action, gpu_types=[UNKNOWN_GPU, A5000]))
        assert (code, details["unknown"], details["candidates"]) == (
            ERROR_GPU_TYPE_UNKNOWN,
            [UNKNOWN_GPU],
            [candidate.gpu_type_id for candidate in GPU_CANDIDATES],
        )
    assert (run_ids(ready), posts(ready)) == ([], 0)


def test_the_overall_range_spans_the_checked(ready: RunsWorld) -> None:
    """The plan's cost runs from the least low to the largest high of the checked GPUs plus the losers' bound (in test mode too).

    Every checked GPU but the cheapest may start as a loser and cost its start-up (`LOSER_STARTUP_S`).
    """
    for test_mode in (False, True):
        plan = plan_of(ready, gpu_types=[RTX4090], test_mode=test_mode)
        checked = [option.cost for option in plan.gpu_options if option.checked]
        losers_usd = FAKE_GPU_PRICES[RTX4090] * LOSER_STARTUP_S / SECONDS_PER_HOUR
        assert (plan.cost.low_usd, plan.cost.high_usd) == (
            min(cost.low_usd for cost in checked),
            round(max(cost.high_usd for cost in checked) + losers_usd, COST_DECIMALS),
        )
        assert plan.cost.price_per_hour_usd == FAKE_GPU_PRICES[A4500]


def test_mixed_price_sources(ready: RunsWorld) -> None:
    """The A5000 missing from the catalog: on its fallback with a note naming it; without it checked, no note."""
    ready.cloud.settings.gpu_prices = {gpu: price for gpu, price in FAKE_GPU_PRICES.items() if gpu != A5000}
    both = plan_of(ready, gpu_types=[A5000])
    assert (both.cost.price_source, both.cost.note) == (
        "fallback",
        "The Runpod price list does not list the RTX A5000; the estimate uses its usual price.",
    )
    alone = plan_of(ready)
    assert (alone.cost.price_source, alone.cost.note) == ("catalog", None)
    option = next(option for option in alone.gpu_options if option.gpu_type_id == A5000)
    assert (option.price_source, option.cost.price_source) == ("fallback", "fallback")


@pytest.mark.parametrize("listed", UNUSABLE_PRICES)
def test_an_unusable_catalog_price_uses_the_fallback(ready: RunsWorld, listed: float) -> None:
    """A price of 0 or below in the catalog is not used: the candidate's usual price, with the note."""
    ready.cloud.settings.gpu_prices = {**FAKE_GPU_PRICES, A4500: listed}
    plan = plan_of(ready)
    cheapest = plan.gpu_options[0]
    assert (cheapest.gpu_type_id, cheapest.price_source, cheapest.price_per_hour_usd) == (A4500, "fallback", 0.25)
    assert (plan.cost.price_source, cheapest.extra_percent) == ("fallback", 0)
    assert plan.cost.note == "The Runpod price list does not list the RTX A4500; the estimate uses its usual price."
