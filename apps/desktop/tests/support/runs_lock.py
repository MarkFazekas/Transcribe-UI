"""The runs lock held by another thread, as a launch holds it, for the tests of the bounded wait."""

import threading
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager

from support.runs import RunsWorld

# Seconds the holder and the test wait for each other at most.
THREAD_TIMEOUT_S = 10


@contextmanager
def runs_lock_held(world: RunsWorld, on_hold: Callable[[], object] | None = None) -> Iterator[None]:
    """Hold the world's runs lock in another thread while the block runs; release it when the block ends.

    `on_hold` runs once the lock is taken (a simulated launch records its run there). The lock is
    held until the block ends, never for a fixed time, so a slow machine cannot see it free early.
    """
    entered = threading.Event()
    release = threading.Event()
    holder = threading.Thread(target=_hold, args=(world, on_hold, entered, release))
    with ExitStack() as stack:
        holder.start()
        stack.callback(holder.join, THREAD_TIMEOUT_S)
        stack.callback(release.set)
        assert entered.wait(THREAD_TIMEOUT_S), "the holder did not take the runs lock"
        yield
    assert not holder.is_alive(), "the holder did not release the runs lock"


def _hold(
    world: RunsWorld, on_hold: Callable[[], object] | None, entered: threading.Event, release: threading.Event
) -> None:
    with world.ports.state.locks.runs():
        if on_hold is not None:
            on_hold()
        entered.set()
        release.wait(THREAD_TIMEOUT_S)
