"""Elapsed time and cost so far of a run: one rule for the stored response and the frontends' live display.

Elapsed time counts from the pod's creation (`pod_created_at`); the cost so far is that time at
the pod's price per hour. `RunProgress` measures both to the run's end, else to its last refresh
(`runs/progress.py`); a frontend that shows a run that is not final may measure them to its own
clock each second (`elapsed_at`), never below the stored values. Once the run has ended they are
the stored values, to `ended_at`, which the check that saw the end records and which may lie
before a frontend's last tick: a frontend that must not step back keeps the larger value for the
same run (the GUI's `RunClock`). Both are display estimates; Runpod's own bill is what counts.
"""

from datetime import datetime

from transcribe_ui.runs.constants import COST_SO_FAR_DECIMALS, FINAL_RUN_STATUSES, SECONDS_PER_HOUR
from transcribe_ui.runs.responses import RunProgress


def elapsed_s(started: datetime | None, until: datetime | None) -> float | None:
    """Return the seconds from `started` to `until` (never negative; None when either is unknown)."""
    if started is None or until is None:
        return None
    return max((until - started).total_seconds(), 0)


def cost_usd(elapsed: float | None, price_per_hour: float | None) -> float | None:
    """Return the cost of `elapsed` seconds at `price_per_hour` USD (None when either is unknown)."""
    if elapsed is None or price_per_hour is None:
        return None
    return round(price_per_hour * elapsed / SECONDS_PER_HOUR, COST_SO_FAR_DECIMALS)


def ticks(progress: RunProgress) -> bool:
    """Return whether the run's elapsed time still grows: it has not ended and its pod's creation is known."""
    ended = progress.run.status in FINAL_RUN_STATUSES or progress.ended_at is not None
    return not ended and progress.pod_created_at is not None


def elapsed_at(progress: RunProgress, now: datetime) -> tuple[float | None, float | None]:
    """Return the run's elapsed time and cost so far as of `now` while it ticks, else as stored.

    Never below the stored values, so a clock behind the backend's never shows less than the last refresh.
    """
    if not ticks(progress):
        return progress.elapsed_s, progress.cost_so_far_usd
    counted = elapsed_s(progress.pod_created_at, now) or 0
    elapsed = max(counted, progress.elapsed_s or 0)
    return elapsed, cost_usd(elapsed, progress.price_per_hour_usd)
