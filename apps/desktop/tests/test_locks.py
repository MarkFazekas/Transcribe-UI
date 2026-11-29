"""Flow tests of the in-process locks (plan m5 M5.2): batch locks never wait, the runs lock waits bounded."""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from functools import partial
from pathlib import Path

import pytest

from support.fakes import seeded_ports
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.classes import ErrorResponse, GetAppInfoRequest, GetAppInfoResponse, Response
from transcribe_ui.api.errors import CancelledError
from transcribe_ui.api.info import get_app_info
from transcribe_ui.api.ports import CancelFlag, RequestContext
from transcribe_ui.api.routes import Route
from transcribe_ui.state.errors import RunsBusyError
from transcribe_ui.state.locks import LockRegistry

GET_APP_INFO = GetAppInfoRequest(action="get_app_info")
BATCH_ID = "batch_20261127_120000"
# Longest a test waits for another thread (to take, hand over or release a lock).
THREAD_TIMEOUT_S = 10


def _hold_batch(
    entered: threading.Event,
    release: threading.Event,
    request: GetAppInfoRequest,
    context: RequestContext,
) -> Response:
    with context.ports.state.locks.batch(BATCH_ID):
        entered.set()
        release.wait(THREAD_TIMEOUT_S)
        return get_app_info(request, context)


def test_batch_lock_refuses_a_concurrent_request(tmp_path: Path) -> None:
    """A request that finds its batch locked by another thread gets `batch_busy` at once (the holder still holds it)."""
    entered = threading.Event()
    release = threading.Event()
    run = partial(_hold_batch, entered, release)
    backend = Backend(seeded_ports(tmp_path), {"get_app_info": Route(run=run, needs_database=False)})
    outcomes: list[Response] = []
    holder = threading.Thread(target=lambda: outcomes.append(backend.execute(GET_APP_INFO)))
    holder.start()
    assert entered.wait(THREAD_TIMEOUT_S)
    # Refused while the holder still holds the lock: the request did not wait for it.
    refused = backend.execute(GET_APP_INFO)
    release.set()
    holder.join(THREAD_TIMEOUT_S)
    assert isinstance(refused, ErrorResponse)
    assert (refused.error.code, refused.error.details) == ("batch_busy", {"batch_id": BATCH_ID})
    assert [type(outcome) for outcome in (outcomes[0], backend.execute(GET_APP_INFO))] == [
        GetAppInfoResponse,
        GetAppInfoResponse,
    ]


@contextmanager
def _runs_held(locks: LockRegistry) -> Iterator[threading.Event]:
    """Hold the runs lock in another thread until the yielded event is set (or the block ends).

    Held until released, never for a fixed time, so a slow machine cannot see it free early.
    """
    entered = threading.Event()
    release = threading.Event()
    holder = threading.Thread(target=_hold_runs, args=(locks, entered, release))
    with ExitStack() as stack:
        holder.start()
        stack.callback(holder.join, THREAD_TIMEOUT_S)
        stack.callback(release.set)
        assert entered.wait(THREAD_TIMEOUT_S), "the holder did not take the runs lock"
        yield release
    assert not holder.is_alive(), "the holder did not release the runs lock"


def _hold_runs(locks: LockRegistry, entered: threading.Event, release: threading.Event) -> None:
    with locks.runs():
        entered.set()
        release.wait(THREAD_TIMEOUT_S)


class WhileWaiting:
    """A cancel check that runs `then` the first time the waiter asks (it found the runs lock held).

    `_acquire_runs` asks only after a poll found the lock held, so the first question is the
    handshake: the waiter is waiting now.
    """

    def __init__(self, then: Callable[[], None], *, cancel: bool = False) -> None:
        """Run `then` at the first question; answer `cancel` to every question."""
        self._then = then
        self._cancel = cancel
        self.asked = 0

    def __call__(self) -> bool:
        """Count the question (running `then` the first time); return whether the wait is cancelled."""
        self.asked += 1
        if self.asked == 1:
            self._then()
        return self._cancel


def test_runs_lock_waits_then_gives_runs_busy() -> None:
    """The runs lock is waited for at least the bounded wait, then the request gets `runs_busy`."""
    wait_s = 0.3
    locks = LockRegistry(runs_wait_s=wait_s)
    with _runs_held(locks):
        started = time.monotonic()
        with pytest.raises(RunsBusyError), locks.runs():
            pytest.fail("the runs lock was taken while held")
        waited = time.monotonic() - started
    assert waited >= wait_s


def test_runs_lock_is_handed_over_within_the_wait() -> None:
    """A holder that finishes while the request waits hands the runs lock over."""
    locks = LockRegistry(runs_wait_s=THREAD_TIMEOUT_S)
    with _runs_held(locks) as release:
        waiting = WhileWaiting(release.set)
        with locks.runs(waiting):
            assert locks.holds_runs()
    assert waiting.asked >= 1


def test_runs_lock_wait_stops_on_cancel() -> None:
    """Cancelling while the runs lock is waited for stops the wait with `cancelled` (not `runs_busy`)."""
    locks = LockRegistry(runs_wait_s=THREAD_TIMEOUT_S)
    with _runs_held(locks):
        flag = CancelFlag()
        waiting = WhileWaiting(flag.cancel, cancel=True)
        with pytest.raises(CancelledError), locks.runs(waiting):
            pytest.fail("the runs lock was taken while held")
    assert (waiting.asked, flag.is_cancelled()) == (1, True)


def test_try_batch_skips_a_busy_batch() -> None:
    """`try_batch` takes a free batch lock and yields False for a held one, which it leaves held."""
    locks = LockRegistry()
    with locks.try_batch(BATCH_ID) as first:
        with locks.try_batch(BATCH_ID) as second:
            assert (first, second) == (True, False)
        with locks.try_batch(BATCH_ID) as third:
            assert third is False
    with locks.try_batch(BATCH_ID) as again:
        assert again is True


def test_holds_runs_is_per_thread() -> None:
    """Only the thread holding the runs lock is told it holds it."""
    locks = LockRegistry()
    seen: list[bool] = []
    with locks.runs():
        other = threading.Thread(target=lambda: seen.append(locks.holds_runs()))
        other.start()
        other.join(THREAD_TIMEOUT_S)
        assert (locks.holds_runs(), seen) == (True, [False])
    assert locks.holds_runs() is False
