"""The current run's clock on the Cloud page: remaining time, elapsed time and cost so far, each second (M8.8).

Qt-free. While the run is not final, the remaining time counts down to the backend's
`estimated_finish_at` and the elapsed time and the cost count on from the pod's creation by the
backend's rule (`runs/elapsed.py`); the counts and the progress stay as of the last check. Once
final, there is no remaining time and the others are as stored (to the run's end).
"""

from datetime import datetime

from transcribe_ui.gui.cloud.display import countdown_text, is_final, money
from transcribe_ui.i18n.formats import format_duration
from transcribe_ui.runs.elapsed import elapsed_at, ticks
from transcribe_ui.runs.responses import RunProgress

# Remaining time, elapsed time and cost so far, as shown ("" each when unknown).
type ClockTexts = tuple[str, str, str]


def clock_texts(progress: RunProgress | None, now: datetime) -> ClockTexts:
    """Return the remaining time, the elapsed time and the cost so far as of `now` ("" each when unknown)."""
    return RunClock().texts(progress, now)


def clock_moves(progress: RunProgress | None) -> bool:
    """Return whether `clock_texts` changes with time: a countdown to show, or an elapsed time that grows."""
    if progress is None or is_final(progress):
        return False
    return progress.estimated_finish_at is not None or ticks(progress)


class RunClock:
    """The run panel's clock: `clock_texts`, never stepping back for the same run.

    A final run's stored elapsed time ends at `ended_at`, which the backend records when a check
    sees the end, so it may lie before the panel's last tick: for the same run the clock keeps
    the larger of the two, and the elapsed time and the cost do not step back once at the end.
    The history shows the stored values.
    """

    def __init__(self) -> None:
        """Start without a run."""
        self._run_id: str | None = None
        self._elapsed: float = 0
        self._cost: float = 0

    def texts(self, progress: RunProgress | None, now: datetime) -> ClockTexts:
        """Return the remaining time, the elapsed time and the cost so far as of `now` ("" each when unknown)."""
        if progress is None:
            return "", "", ""
        self._follow(progress.run.run_id)
        finish = None if is_final(progress) else progress.estimated_finish_at
        elapsed, cost = elapsed_at(progress, now)
        elapsed_text = ""
        if elapsed is not None:
            self._elapsed = max(self._elapsed, elapsed)
            elapsed_text = format_duration(self._elapsed)
        cost_text = ""
        if cost is not None:
            self._cost = max(self._cost, cost)
            cost_text = money(self._cost)
        return countdown_text(finish, now, measured=progress.remaining_measured), elapsed_text, cost_text

    def _follow(self, run_id: str) -> None:
        """Start afresh for another run."""
        if run_id != self._run_id:
            self._run_id = run_id
            self._elapsed = 0
            self._cost = 0
