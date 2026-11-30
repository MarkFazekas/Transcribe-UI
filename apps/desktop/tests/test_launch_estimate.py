"""The runtime limit and the cost estimate of a run (plan m5 §1; cost factors from the measured pace, Q47)."""

from transcribe_ui.runpod.classes import GpuCandidate
from transcribe_ui.runs.classes import PendingJob
from transcribe_ui.runs.constants import (
    CAREFUL_WEIGHT,
    MAX_RUNTIME_CAP_S,
    STARTUP_ALLOWANCE_S,
    TEST_MODE_RUNTIME_S,
)
from transcribe_ui.runs.estimate import cost_estimate, max_runtime_s, weighted_duration
from transcribe_ui.runs.gpu_options import Priced, Prices

# The GPU type of the cost tests.
GPU_ID = "TEST GPU"

# One hour of audio.
HOUR_S = 3600.0
# Per job: audio x 0.2 x 2 + 60 s overhead.
NORMAL_HOUR_RUNTIME_S = 1500
# Price per hour of the tests.
PRICE = 0.3
# Audio long enough to pass the cap.
LONG_S = float(MAX_RUNTIME_CAP_S * 3)


def _job(mode: str, duration_s: float = HOUR_S) -> PendingJob:
    return PendingJob.model_validate({"item_id": "item", "language": "en", "mode": mode, "duration_s": duration_s})


def test_careful_jobs_count_three_times() -> None:
    """A `careful` job weighs three `normal` ones (M8.9, measured) in the runtime and the duration the cost uses."""
    normal = [_job("normal")]
    careful = [_job("careful")]
    assert max_runtime_s(normal, test_mode=False) == STARTUP_ALLOWANCE_S + NORMAL_HOUR_RUNTIME_S
    assert max_runtime_s(careful, test_mode=False) == STARTUP_ALLOWANCE_S + CAREFUL_WEIGHT * NORMAL_HOUR_RUNTIME_S
    assert weighted_duration(careful) == CAREFUL_WEIGHT * weighted_duration(normal)


def test_runtime_is_capped_and_fixed_in_test_mode() -> None:
    """At most 24 h; a fixed 2 h in test mode; the start-up allowance alone without jobs."""
    assert max_runtime_s([_job("normal", LONG_S)], test_mode=False) == MAX_RUNTIME_CAP_S
    assert max_runtime_s([_job("normal")], test_mode=True) == TEST_MODE_RUNTIME_S
    assert max_runtime_s([], test_mode=False) == STARTUP_ALLOWANCE_S


def _priced(speed_factor: str) -> Priced:
    """Return a GPU at `PRICE` with this speed factor, priced from the catalog."""
    candidate = GpuCandidate.of_row((GPU_ID, "Test GPU", 24, speed_factor, "measured", "9.99"))
    return Prices({GPU_ID: PRICE}).priced([candidate])[0]


def test_cost_range() -> None:
    """Price x (5 to 20 min start-up + audio x 0.03 to 0.1 / speed factor, Q47), in dollars with cents."""
    estimate = cost_estimate(HOUR_S, _priced("1"), None, test_mode=False)
    assert (estimate.low_usd, estimate.high_usd, estimate.price_source) == (0.03, 0.13, "catalog")
    slower = cost_estimate(HOUR_S, _priced("0.5"), None, test_mode=False)
    assert (slower.low_usd, slower.high_usd) == (0.04, 0.16)
    fallback = cost_estimate(HOUR_S, _priced("0.5"), "no price list", test_mode=True)
    assert (fallback.low_usd, fallback.high_usd, fallback.price_source) == (0.62, 0.7, "fallback")
