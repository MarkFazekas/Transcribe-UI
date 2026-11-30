"""Elapsed time and cost so far as of a moment (`runs/elapsed.py`) and the run panel's clock (`RunClock`; plan m8 M8.8).

Pure: the run is the end-to-end flow's transcribing run (its golden response: the pod created at
12:00, last refreshed at 12:20, 0.25 USD per hour, the RTX A4500), changed field by field.
"""

import json
from datetime import datetime, timedelta

import pytest

from support.golden import GOLDEN_DIR
from transcribe_ui.gui.cloud.clock import RunClock
from transcribe_ui.runs.elapsed import elapsed_at
from transcribe_ui.runs.responses import RunProgress

# The run's golden response, the moment of its last refresh, and a minute.
GOLDEN = GOLDEN_DIR / "end_to_end_08_refresh_transcribing.json"
REFRESHED = datetime.fromisoformat("2026-11-27T12:20:00+00:00")
MINUTE = timedelta(minutes=1)
# Seconds from the pod's creation to the refresh, and the price per hour.
TO_REFRESH_S = 1200.0
PRICE = 0.25
# Seconds from the pod's creation to ten minutes after the refresh, and in an hour.
LATER_S = 1800.0
# The cost so far at the refresh (20 min at that price).
COST_AT_REFRESH = 0.08
HOUR_S = 3600


def _transcribing() -> RunProgress:
    document = json.loads(GOLDEN.read_text(encoding="utf-8"))
    progress = RunProgress.model_validate(document["response"]["runs"][0])
    assert (progress.elapsed_s, progress.price_per_hour_usd, progress.elapsed_until) == (TO_REFRESH_S, PRICE, REFRESHED)
    return progress


def _changed(**fields: object) -> RunProgress:
    return _transcribing().model_copy(update=fields)


def _final(progress: RunProgress) -> RunProgress:
    return progress.model_copy(update={"run": progress.run.model_copy(update={"status": "finished"})})


@pytest.mark.parametrize(
    ("progress", "now", "expected"),
    [
        # Counts on from the pod's creation at the price per hour.
        (_transcribing(), REFRESHED + 10 * MINUTE, (LATER_S, round(PRICE * LATER_S / HOUR_S, 2))),
        # A clock behind the last refresh never shows less than it.
        (_transcribing(), REFRESHED - 10 * MINUTE, (TO_REFRESH_S, COST_AT_REFRESH)),
        # Without the pod's creation, as stored.
        (_changed(pod_created_at=None), REFRESHED + 10 * MINUTE, (TO_REFRESH_S, COST_AT_REFRESH)),
        # Without a price, no cost.
        (_changed(price_per_hour_usd=None), REFRESHED + 10 * MINUTE, (LATER_S, None)),
        # A final run, as stored (to its end).
        (_final(_transcribing()), REFRESHED + 10 * MINUTE, (TO_REFRESH_S, COST_AT_REFRESH)),
        # A run whose end is recorded, as stored.
        (_changed(ended_at=REFRESHED), REFRESHED + 10 * MINUTE, (TO_REFRESH_S, COST_AT_REFRESH)),
    ],
    ids=["counts", "clock-behind", "no-pod-start", "no-price", "final", "ended"],
)
def test_elapsed_at(progress: RunProgress, now: datetime, expected: tuple[float, float | None]) -> None:
    """Elapsed seconds and cost so far as of `now`: counted on while the run goes on, else as stored."""
    assert elapsed_at(progress, now) == expected


def test_the_panel_clock_does_not_step_back_at_the_end() -> None:
    """The last tick lies after the recorded end: the clock keeps it for that run; another run starts afresh."""
    clock = RunClock()
    running = _transcribing()
    ticking = clock.texts(running, REFRESHED + 5 * MINUTE)
    ended = _final(running)
    assert clock.texts(ended, REFRESHED + 6 * MINUTE)[1:] == ticking[1:] == ("25 min 0 s", "0.10 USD")
    other = ended.model_copy(update={"run": ended.run.model_copy(update={"run_id": "01M8EE0VG0SF0HC9WMQZPAKEPZ"})})
    assert clock.texts(other, REFRESHED + 6 * MINUTE)[1:] == ("20 min 0 s", "0.08 USD")
