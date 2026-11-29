"""`cleanup_cloud` racing `launch_worker` (threads; plan m5 M5.14).

Whichever takes the runs lock first wins. A cleanup that waits for a launch sees the new run and
is refused. A launch during a cleanup is refused, by the runs lock (`runs_busy`) while the cleanup
checks and records, or by the cleanup's `cleanup_pending` marker while it deletes; once the
cleanup is done, the launch plans again and finds nothing left to transcribe. A worker never
gets a batch whose data is being deleted.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import override

import httpx
import pytest

from support.batch_backend import error_code
from support.batches import FIRST_BATCH_ID
from support.cleanup import confirmed, flags, keys_under, patch_store, send
from support.interrupt import TripStore, Tripwire
from support.launch import LAUNCH, PODS, document, plan_fingerprint, posts, set_up_cloud
from support.runs import RunsWorld, seed_ready
from transcribe_contracts.layout import manifest_key
from transcribe_ui.api.classes import Response
from transcribe_ui.api.ports import CancelFlag

# Seconds a test thread waits for an event at most.
THREAD_TIMEOUT_S = 10


class _WaitingFlag(CancelFlag):
    """A request's cancel token that tells when the request first asks it: it waits for the runs lock then.

    Both requests here take the runs lock first, and the lock asks the token only after a poll
    found the lock held, so the first question is the handshake: the request is waiting now.
    """

    def __init__(self) -> None:
        """Start not cancelled and not asked."""
        super().__init__()
        self.waiting = threading.Event()

    @override
    def is_cancelled(self) -> bool:
        """Note that the request waits, then answer as a plain flag."""
        self.waiting.set()
        return super().is_cancelled()


@dataclass(frozen=True)
class _PausedAtPost:
    """A fake-API hook that pauses the first pod request once, until the other request waits for the runs lock."""

    reached: threading.Event
    other: _WaitingFlag

    def __call__(self, request: httpx.Request) -> None:
        """Pause the first `POST /v2/pods`."""
        if (request.method, request.url.path) != ("POST", PODS) or self.reached.is_set():
            return
        self.reached.set()
        self.other.waiting.wait(THREAD_TIMEOUT_S)


@dataclass
class _InThread:
    """A request sent from another thread."""

    world: RunsWorld
    request: str
    response: Response | None = None
    _thread: threading.Thread | None = field(default=None, repr=False)

    def start(self) -> None:
        """Send the request in a new thread."""
        self._thread = threading.Thread(target=self._run)
        self._thread.start()

    def join(self) -> Response:
        """Wait for the request; return its response."""
        assert self._thread is not None
        self._thread.join(THREAD_TIMEOUT_S)
        assert self.response is not None
        return self.response

    def _run(self) -> None:
        self.response = send(self.world, self.request)


@pytest.fixture
def ready(runs_world: RunsWorld) -> RunsWorld:
    """The cloud set up and the batch published (`ready`, its jobs pending)."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return runs_world


def test_cleanup_waiting_for_a_launch_sees_its_run(ready: RunsWorld) -> None:
    """The launch holds the runs lock at its pod request; the cleanup then finds the run: `run_active`."""
    reached = threading.Event()
    waiting = _WaitingFlag()
    ready.cloud.settings.on_request = _PausedAtPost(reached, waiting)
    launch = _InThread(ready, document(LAUNCH, confirm_fingerprint=plan_fingerprint(ready)))
    launch.start()
    assert reached.wait(THREAD_TIMEOUT_S)
    cleanup = send(ready, confirmed("everything"), waiting)
    launched = launch.join()
    # The rest of the launch may outlast the cleanup's bounded wait on a slow machine. The first
    # attempt already proved the wait (its token was asked, asserted below), so the resend needs
    # no waiting token.
    if error_code(cleanup) == "runs_busy":
        cleanup = send(ready, confirmed("everything"))
    # The cleanup waited for the launch's runs lock (its first question to its token).
    assert (launched.status, error_code(cleanup), waiting.waiting.is_set()) == ("ok", "run_active", True)
    assert flags(ready) == ("ready", False)
    assert manifest_key(FIRST_BATCH_ID) in keys_under(ready.store)


@dataclass
class _Pause(Tripwire):
    """Pauses the first object-store call once (the cleanup holds its runs lock), until the other request waits for it."""

    other: _WaitingFlag = field(default_factory=_WaitingFlag)
    reached: threading.Event = field(default_factory=threading.Event)

    def around[ResultT](self, call: Callable[[], ResultT]) -> ResultT:
        """Pause before the first call, then make it."""
        if not self.reached.is_set():
            self.reached.set()
            self.other.waiting.wait(THREAD_TIMEOUT_S)
        return call()


def test_launch_waiting_for_a_cleanup_finds_nothing(ready: RunsWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    """The cleanup holds the runs lock; the launch then plans again: the batch is gone, nothing starts."""
    fingerprint = plan_fingerprint(ready)
    pause = _Pause()
    patch_store(monkeypatch, "known", lambda store: TripStore(store, pause))
    cleanup = _InThread(ready, confirmed("everything"))
    cleanup.start()
    assert pause.reached.wait(THREAD_TIMEOUT_S)
    launched = send(ready, document(LAUNCH, confirm_fingerprint=fingerprint), pause.other)
    # The launch waited for the cleanup's runs lock (its first question to its token).
    assert (cleanup.join().status, pause.other.waiting.is_set()) == ("ok", True)
    # Refused by the marker or the lock, or planned again after the cleanup, as the rest of the cleanup took.
    assert error_code(launched) in {"cleanup_pending", "nothing_to_launch", "runs_busy"}
    again = send(ready, document(LAUNCH, confirm_fingerprint=fingerprint))
    assert (error_code(again), posts(ready)) == ("nothing_to_launch", 0)
    assert (flags(ready), keys_under(ready.store)) == (("cleaned", True), [])
