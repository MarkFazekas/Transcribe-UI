"""The runs lock held by another thread, as a launch holds it, for the tests of the bounded wait."""

import threading
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager

from transcribe_ui.state.locks import LockRegistry

# Seconds the holder and the test wait for each other at most.
THREAD_TIMEOUT_S = 10


@contextmanager
def runs_lock_held(locks: LockRegistry, on_hold: Callable[[], object] | None = None) -> Iterator[threading.Event]:
    """Hold the runs lock of `locks` in another thread until the block ends or the yielded event is set.

    `on_hold` runs once the lock is taken (a simulated launch records its run there). The lock is
    held until released, never for a fixed time, so a slow machine cannot see it free early.
    """
    entered = threading.Event()
    release = threading.Event()
    holder = threading.Thread(target=_hold, args=(locks, on_hold, entered, release))
    with ExitStack() as stack:
        holder.start()
        stack.callback(holder.join, THREAD_TIMEOUT_S)
        stack.callback(release.set)
        assert entered.wait(THREAD_TIMEOUT_S), "the holder did not take the runs lock"
        yield release
    assert not holder.is_alive(), "the holder did not release the runs lock"


def _hold(
    locks: LockRegistry, on_hold: Callable[[], object] | None, entered: threading.Event, release: threading.Event
) -> None:
    with locks.runs():
        if on_hold is not None:
            on_hold()
        entered.set()
        release.wait(THREAD_TIMEOUT_S)
