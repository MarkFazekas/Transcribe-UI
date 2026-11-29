"""The checks of the cloud: the poll, Refresh now, the start-up check (§3.1 "GUI"; §3.9 "Results poll").

Qt-free. While the run list holds a run that is not final (or right after a launch), the last
check said that results are still awaited (`awaiting_results`, with or without a Runpod key), or
a check is owed, the page sends `refresh_status` every `REFRESH_INTERVAL_S` on a single-flight
channel: a tick is skipped while the previous check is queued or running, and the timer stops
once none of these holds (the GUI does not derive the condition itself). A change of jobs
elsewhere (`batches_changed`: an upload, an adoption) owes a check and starts the timer again if
it stopped; only the answer of a check sent after the change settles it (a success, or an error
the next tick would only repeat), so a load of the run list or the answer of a check already in
flight does not stop the poll. A check's `runs_busy`, `state_busy` or `cloud_unreachable` shows
as "retrying" (the next tick tries again), never as an error dialog; another error shows in the
page. Each check reloads the run list (what the page shows), even a failed one, and reloads the
jobs it reported.

Refresh now checks at once with `recheck`: it also looks again for the jobs marked removed from
the cloud (architecture §3.9), and one that is back (the right bucket again, or published again)
is followed again; the next timed check then waits a whole interval. The start-up check also
rechecks; the timer's checks do not, so they stay cheap. A stopped run asks for a plain check
(`refresh_now(full=False)`: the results the worker wrote before the stop), the interval
unchanged. A check asked for while one is in flight is sent once that one answers: several merge
into one follow-up, a recheck if any of them was one. The timer is injected, so the poll's
timing is tested without sleeping.
"""

from collections.abc import Callable

from transcribe_ui.api.classes import ErrorResponse, Response
from transcribe_ui.api.constants import ERROR_CANCELLED
from transcribe_ui.gui.cloud.constants import REFRESH_INTERVAL_MS, RETRYING_CODES
from transcribe_ui.gui.cloud.display import local_time
from transcribe_ui.gui.cloud.ports import CloudOutlet, TimerFactory
from transcribe_ui.gui.cloud.runs import RunList
from transcribe_ui.gui.constants import BATCHES_CHANGED_SIGNAL, CALL_QUEUED, CALL_RUNNING
from transcribe_ui.gui.executor import Executor, SingleFlightChannel
from transcribe_ui.gui.feedback import ErrorView, error_view
from transcribe_ui.gui.viewmodel import ViewModel
from transcribe_ui.i18n.catalog import ntr, tr
from transcribe_ui.i18n.formats import format_number
from transcribe_ui.runs.classes import RefreshStatusRequest
from transcribe_ui.runs.responses import RefreshStatusResponse

# Called once a start-up step's request answered.
type Proceed = Callable[[], None]


class CloudPoll(ViewModel):
    """The checks of the cloud (`refresh_status`): the poll, Refresh now and the start-up check."""

    def __init__(self, executor: Executor, outlet: CloudOutlet, runs: RunList, timer: TimerFactory) -> None:
        """Check through `executor`; follow `runs` (poll while one is not final) on `timer`."""
        super().__init__(executor)
        self._channel = SingleFlightChannel(executor)
        self._outlet = outlet
        self._runs = runs
        self._timer = timer(REFRESH_INTERVAL_MS, self._timed)
        # The error of the last check (None after one that succeeded).
        self.error: ErrorView | None = None
        # Whether the last check said that some uploaded job still waits for its results.
        self.awaiting = False
        # How many interrupted cleanups of other computers' jobs the last check finished (a notice).
        self.finished_cleanups = 0
        # Jobs changed since the last check that answered: only a check's answer may stop the poll.
        self._owed = False
        # Count of job changes (`start` with ids), and its value when the check in flight was sent:
        # a check answers only for the changes made before it was sent.
        self._changes = 0
        self._sent_changes = 0
        # `proceed` of the start-up step waiting for the check in flight.
        self._waiting: list[Proceed] = []
        # A check asked for while one was in flight, sent once that one answers: None none, False a
        # plain one, True a recheck ("Refresh now"; `refresh_now`).
        self._again: bool | None = None
        runs.subscribe(self.follow)

    @property
    def checking(self) -> bool:
        """Return whether a check is queued or running."""
        return self._channel.state is not None

    def follow(self) -> None:
        """Poll while a listed run is not final, results are awaited or a check is owed; stop once none holds."""
        if not self._runs.run_active() and not self.awaiting and not self._owed:
            self._timer.stop()
        elif not self._timer.active:
            self._timer.start()

    def start(self, *batch_ids: object) -> None:
        """Poll from now on, if stopped: a run was launched (its list entry may not be loaded yet), or jobs changed.

        After a change of jobs elsewhere (`batches_changed`, which passes the job ids), the next check tells whether
        results are awaited now; until it answers, a load of the run list does not stop the poll. The area's own
        signals for its runs (launched, stopped, ended) owe no check.
        """
        if batch_ids and not self._runs.announcing_end:
            self._owed = True
            self._changes += 1
        if not self._timer.active:
            self._timer.start()

    def tick(self, proceed: Proceed | None = None, *, recheck: bool = False) -> bool:
        """Check the cloud unless the previous check is still queued or running; return whether one was sent.

        `recheck`: also look again for the jobs marked removed from the cloud.
        """
        if self.checking:
            return False
        if proceed is not None:
            # Before the send: an executor may answer inside it.
            self._waiting.append(proceed)
        request = RefreshStatusRequest(action="refresh_status", recheck=recheck)
        self._sent_changes = self._changes
        self._channel.send(request, self._answered, self.changed)
        self.changed()
        return True

    def refresh_now(self, *, full: bool = True) -> None:
        """Check the cloud now (after the check in flight, if any).

        `full` ("Refresh now"): the fuller check (`recheck`), and the next automatic one waits an
        interval; else a plain check as a timed one sends, the interval unchanged (after a stop).
        """
        if self.checking:
            self._again = self._again or full
        elif self.tick(recheck=full) and full and self._timer.active:
            self._timer.start()

    def note(self) -> str:
        """Return what the page says about the checks: one running or waiting, or the last one retrying."""
        state = self._channel.state
        if state == CALL_RUNNING:
            return tr("Checking the cloud...")
        if state == CALL_QUEUED:
            return tr("Waiting to check the cloud...")
        if self.error is None or self.error.code not in RETRYING_CODES:
            return _finished_text(self.finished_cleanups) if self.error is None else ""
        current = self._runs.current
        refreshed = None if current is None else current.refreshed_at
        if refreshed is None:
            return tr("The cloud could not be checked; retrying at the next check.")
        shown = local_time(refreshed, seconds=True)
        return tr("Last updated {time}; retrying at the next check.").format(time=shown)

    def shown_error(self) -> ErrorView | None:
        """Return the last check's error unless the next check simply retries it."""
        error = self.error
        return None if error is None or error.code in RETRYING_CODES else error

    def _timed(self) -> None:
        self.tick()

    def _answered(self, response: Response) -> None:
        # Before this check's own signal below: it answers for the changes made before it was sent.
        settled = _final(response) and self._changes == self._sent_changes
        reported: tuple[str, ...] = ()
        if isinstance(response, RefreshStatusResponse):
            self.error = None
            self.awaiting = response.awaiting_results
            self.finished_cleanups = len(response.finished_cleanups)
            reported = tuple(batch.batch_id for batch in response.batches)
        elif isinstance(response, ErrorResponse) and response.error.code != ERROR_CANCELLED:
            self.error = error_view(response)
        # Even a failed check may have changed a run before it failed: the list shows what is stored.
        self._runs.announce()
        if reported:
            self._outlet.emit(BATCHES_CHANGED_SIGNAL, reported)
        if settled:
            # After the signal: this check has answered for the jobs it reported, and for the changes before it.
            self._owed = False
        self.follow()
        self.changed()
        waiting = self._waiting
        self._waiting = []
        for proceed in waiting:
            proceed()
        again = self._again
        self._again = None
        if again is not None:
            self.refresh_now(full=again)


def _final(response: Response) -> bool:
    """Return whether a check's answer settles what it was sent for: a success, or an error the next tick would only repeat.

    A retrying error (`RETRYING_CODES`) or a cancel settles nothing; a lasting one (R2 missing, a
    revoked key) settles it, so the poll does not go on owing a check that keeps failing.
    """
    if isinstance(response, RefreshStatusResponse):
        return True
    if isinstance(response, ErrorResponse):
        return response.error.code not in RETRYING_CODES and response.error.code != ERROR_CANCELLED
    return False


def _finished_text(count: int) -> str:
    """Return the notice of the interrupted cleanups the last check finished, or ""."""
    if not count:
        return ""
    text = ntr(
        "Finished an interrupted cloud cleanup of another computer's job.",
        "Finished the interrupted cloud cleanups of {count} jobs of other computers.",
        count,
    )
    return text.format(count=format_number(count))
