"""One lock serialises the credential stores and the keyring reads (architecture §3.6).

A store deletes a credential's entries, then writes the new value. Another store, or a lookup, on
another thread waits until it is done: the stores never interleave, and no lookup sees the
credential missing between the delete and the write. A gated keyring holds the first store in its
write; the store's lock tells the test once the other thread waits for it (no sleeps), and then
the write goes on.
"""

import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass, field
from functools import partial
from typing import override

import pytest

from support.credentials import MemoryKeyring
from transcribe_ui.credentials.constants import KEYRING_SERVICE, RUNPOD_API_KEY
from transcribe_ui.credentials.store import CredentialStore, Lookup

OLD_KEY = "rpa_OLDKEY0123456789"
FIRST_KEY = "rpa_FIRSTKEY0123456789"
SECOND_KEY = "rpa_SECONDKEY0123456789"
# Names of the threads of the held store and of the call that has to wait for it.
HELD = "held"
WAITING = "waiting"
# Seconds a test waits for a thread to reach a point, or to end.
WAIT_S = 10


@dataclass
class GatedKeyring(MemoryKeyring):
    """Records each call with the name of its thread; the write of `held_value` waits for `release`."""

    held_value: str = ""
    # Calls in order: the thread's name, the call, and the value written ("" for the others).
    calls: list[tuple[str, str, str]] = field(default_factory=list)
    writing: threading.Event = field(default_factory=threading.Event)
    release: threading.Event = field(default_factory=threading.Event)

    @override
    def get_password(self, service: str, username: str) -> str | None:  # noqa: WPS615 -- keyring's API.
        """Record the call, then return the stored value."""
        self._record("get", "")
        return super().get_password(service, username)

    @override
    def set_password(self, service: str, username: str, password: str) -> None:  # noqa: WPS615 -- keyring's API.
        """Record the call; hold the held value's write until released, then store it."""
        self._record("set", password)
        if password == self.held_value:
            self.writing.set()
            assert self.release.wait(WAIT_S), "the test never released the write"
        super().set_password(service, username, password)

    @override
    def delete_password(self, service: str, username: str) -> None:
        """Record the call, then delete the value."""
        self._record("delete", "")
        super().delete_password(service, username)

    def threads(self) -> list[str]:
        """Return the name of each call's thread, in call order."""
        return [thread for thread, _call, _written in self.calls]

    def _record(self, call: str, written: str) -> None:
        self.calls.append((threading.current_thread().name.split("_")[0], call, written))


class WatchedLock:
    """A lock that tells (`waited`) once a thread had to wait for it."""

    def __init__(self) -> None:
        """Start unlocked, nobody waited."""
        self._lock = threading.Lock()
        self.waited = threading.Event()

    def __enter__(self) -> None:
        """Take the lock; if another thread holds it, say so first, then wait."""
        if not self._lock.acquire(blocking=False):
            self.waited.set()
            self._lock.acquire()

    def __exit__(self, *_exception: object) -> None:
        """Release the lock."""
        self._lock.release()


class WatchedStore(CredentialStore):
    """A credential store over a gated keyring whose write lock tells when a thread waits for it."""

    def __init__(self, keyring: GatedKeyring) -> None:
        """Use `keyring` and no environment."""
        super().__init__(lambda: keyring, {})
        self.write_lock = WatchedLock()
        # The store takes its write lock as a context manager only.
        self._write_lock = self.write_lock  # type: ignore[assignment]  # a watched stand-in for threading.Lock


@dataclass
class Held:
    """A store held in its write over the old key, with the threads of the test."""

    keyring: GatedKeyring
    store: WatchedStore
    stack: ExitStack

    def run(self, name: str, call: Callable[[], object]) -> Future[object]:
        """Run `call` on a thread of its own named `name`; the thread is joined at the end, the write released first."""
        pool = self.stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix=name))
        # Callbacks run last in, first out: the held write is released before the thread is joined.
        self.stack.callback(self.keyring.release.set)
        return pool.submit(call)

    def finish(self, waiting: Future[object]) -> object:
        """Release the held write once the other thread waits for the lock; return the other call's result."""
        assert self.store.write_lock.waited.wait(WAIT_S), "the other call did not wait for the store"
        self.keyring.release.set()
        return waiting.result(WAIT_S)


@pytest.fixture
def held() -> Iterator[Held]:
    """Yield a store of `FIRST_KEY` over `OLD_KEY`, held in its write (its old key deleted, the new one not written).

    Afterwards, also when the test failed, the write is released, the store must have written the key,
    and every thread is joined.
    """
    keyring = GatedKeyring(held_value=FIRST_KEY)
    keyring.entries[KEYRING_SERVICE, RUNPOD_API_KEY] = OLD_KEY
    store = WatchedStore(keyring)
    with ExitStack() as stack:
        created = Held(keyring, store, stack)
        stored = created.run(HELD, partial(store.store, {RUNPOD_API_KEY: FIRST_KEY}))
        assert keyring.writing.wait(WAIT_S)
        yield created
        keyring.release.set()
        assert stored.result(WAIT_S) == (RUNPOD_API_KEY,)


def test_a_store_waits_for_the_store_in_progress(held: Held) -> None:
    """Another store waits until the first has written: their calls never interleave, the later value stays."""
    held.finish(held.run(WAITING, partial(held.store.store, {RUNPOD_API_KEY: SECOND_KEY})))
    threads = held.keyring.threads()
    assert threads == sorted(threads, key=[HELD, WAITING].index)
    assert held.keyring.entries == {(KEYRING_SERVICE, RUNPOD_API_KEY): SECOND_KEY}


def _lookup(store: CredentialStore) -> Lookup:
    return store.lookup((RUNPOD_API_KEY,))


def test_a_lookup_waits_for_the_store_in_progress(held: Held) -> None:
    """A lookup during a store (its old key deleted, the new one not written yet) answers the new key."""
    found = held.finish(held.run(WAITING, partial(_lookup, held.store)))
    assert isinstance(found, Lookup)
    assert (found.text(RUNPOD_API_KEY), found.source(RUNPOD_API_KEY)) == (FIRST_KEY, "keyring")
    assert held.keyring.calls[-1] == (WAITING, "get", "")
