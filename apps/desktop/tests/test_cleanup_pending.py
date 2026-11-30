"""An interrupted cloud cleanup blocks every launch until it is repeated; its deletes never hold the runs lock.

`cleanup_cloud` records `cleanup_pending` before its first delete and clears it after its last,
so a manifest or audio left in R2 by a kill or an R2 failure is never transcribed meanwhile
(`plan_launch` and `launch_worker` refuse with `cleanup_pending`). The runs lock is given up
once the cleanup is recorded, so a slow delete never blocks `refresh_status`.
"""

import contextlib
import hashlib
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

import pytest

from support.batch_backend import error_of, run_ok
from support.batches import FIRST_BATCH_ID, batch_request
from support.cleanup import AUDIO, EVERYTHING, cleanup_pending, confirmed, keys_under, patch_store, seed_world, send
from support.credentials import moto_bucket
from support.interrupt import Crash, StoreWrap, TripStore, Tripwire
from support.launch import LAUNCH, PLAN, document
from support.monitor import REFRESH
from support.runs import RunsWorld, seed_uploaded
from support.upload import upload_world
from transcribe_ui.storage.r2 import ObjectStore

# A fingerprint the launch never gets to compare.
ANY_FINGERPRINT = hashlib.sha256(b"any plan").hexdigest()
# Seconds a test thread waits for an event at most.
THREAD_TIMEOUT_S = 10


@dataclass
class _CrashingDeletes(TripStore):
    """The bucket, but every delete is a kill of the app."""

    def delete(self, key: str) -> None:
        """Crash instead of deleting the key."""
        raise Crash(key)


@dataclass(frozen=True)
class DeleteGate:
    """When the first delete starts, and when it may go on."""

    started: threading.Event = field(default_factory=threading.Event)
    release: threading.Event = field(default_factory=threading.Event)


@dataclass
class _HeldDeletes(TripStore):
    """The bucket, but the first delete says that it starts and waits until released."""

    gate: DeleteGate = field(default_factory=DeleteGate)

    @classmethod
    def wrapping(cls, gate: DeleteGate) -> "StoreWrap":
        """Return a store wrap whose stores share `gate`."""
        return partial(cls._wrapped, gate)

    def delete(self, key: str) -> None:
        """Hold the first delete until released, then delete."""
        if not self.gate.started.is_set():
            self.gate.started.set()
            self.gate.release.wait(THREAD_TIMEOUT_S)
        self.inner.delete(key)

    @classmethod
    def _wrapped(cls, gate: DeleteGate, store: ObjectStore) -> ObjectStore:
        return cls(store, Tripwire(), gate)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[RunsWorld]:
    """A backend over moto and the fake Runpod API (fixed clock) with the transcribed source batch."""
    with moto_bucket(), upload_world(tmp_path / "leg") as created:
        seed_world(created)
        yield created


def test_interrupted_cleanup_blocks_launches(world: RunsWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    """Killed at its first delete: the batch shows the marker and no plan or launch starts; repeating ends it."""
    patch_store(monkeypatch, "known", lambda store: _CrashingDeletes(store, Tripwire()))
    with contextlib.suppress(Crash):
        send(world, confirmed(EVERYTHING))
    patch_store(monkeypatch, "known", lambda store: store)
    summary = run_ok(world.leg, batch_request("get_batch"))["batch"]["summary"]
    assert (summary["phase"], summary["cleanup_pending"]) == ("cleaned", EVERYTHING)
    # The batch is named as it is shown too (its default name: no rename in this world).
    refusal = ("cleanup_pending", {"batches": [{"batch_id": FIRST_BATCH_ID, "name": "20261127_media"}]})
    for request in (document(PLAN), document(LAUNCH, confirm_fingerprint=ANY_FINGERPRINT)):
        assert error_of(send(world, request)) == refusal
    assert send(world, confirmed(EVERYTHING)).status == "ok"
    assert (cleanup_pending(world), keys_under(world.store)) == (None, [])
    assert send(world, document(PLAN)).status == "ok"


def test_audio_cleanup_then_everything(world: RunsWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    """An interrupted `audio` cleanup leaves its marker; `everything` takes it over, then clears it."""
    patch_store(monkeypatch, "known", lambda store: _CrashingDeletes(store, Tripwire()))
    with contextlib.suppress(Crash):
        send(world, confirmed(AUDIO))
    assert cleanup_pending(world) == AUDIO
    with contextlib.suppress(Crash):
        send(world, confirmed(EVERYTHING))
    assert cleanup_pending(world) == EVERYTHING
    patch_store(monkeypatch, "known", lambda store: store)
    assert send(world, confirmed(EVERYTHING)).status == "ok"
    assert (cleanup_pending(world), keys_under(world.store)) == (None, [])


def test_refresh_runs_while_a_cleanup_deletes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The deletes run without the runs lock: `refresh_status` answers meanwhile, not `runs_busy`."""
    with moto_bucket(), upload_world(tmp_path / "leg") as world:
        seed_uploaded(world)
        gate = DeleteGate()
        patch_store(monkeypatch, "known", _HeldDeletes.wrapping(gate))
        cleanup = threading.Thread(target=send, args=(world, confirmed(EVERYTHING)))
        cleanup.start()
        assert gate.started.wait(THREAD_TIMEOUT_S)
        # The delete goes on only after the check answered: a runs lock held meanwhile would give `runs_busy`.
        refreshed = send(world, document(REFRESH))
        gate.release.set()
        cleanup.join(THREAD_TIMEOUT_S)
        assert refreshed.status == "ok", refreshed
        assert (cleanup_pending(world), keys_under(world.store)) == (None, [])
