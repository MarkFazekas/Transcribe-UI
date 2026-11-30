"""The run's status uploads (`pipeline/status.py`): their order under the heartbeat, with an in-memory store."""

import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from transcribe_contracts import layout, reading
from transcribe_contracts.classes import JobRef, RunStatus
from transcribe_worker.pipeline import status as status_module
from transcribe_worker.pipeline.storage import ObjectMissingError

RUN_ID = "01JDA4B7C8D9E0F1G2H3J4K5M6"
STATUS_KEY = layout.run_status_key(RUN_ID)
START = datetime.fromisoformat("2026-11-26T12:00:00+00:00")
JOB = JobRef(batch_id="batch_20261126_143005", item_id="01JDA3Q5Z8V9K2M4N6P8R0T2W1", language="en")
# The heartbeat interval of these tests, how long the heartbeat gets to queue up, and the longest wait.
FAST_HEARTBEAT_S = 0.01
QUEUE_UP_S = 0.2
WAIT_S = 5.0


class HeldStatusStore:
    """An in-memory ObjectStore that records each status written, holding the first that names a job until released."""

    def __init__(self) -> None:
        """Start empty, with the gate closed."""
        self.stored: dict[str, bytes] = {}
        self.written: list[RunStatus] = []
        self.held = threading.Event()
        self.gate = threading.Event()

    def list_keys(self, prefix: str) -> list[str]:
        """List the keys under the prefix."""
        return [key for key in self.stored if key.startswith(prefix)]

    def read(self, key: str) -> bytes | None:
        """Return the object, or None."""
        return self.stored.get(key)

    def download(self, key: str, target: Path) -> None:
        """Copy the object to a file."""
        if key not in self.stored:
            raise ObjectMissingError(key)
        target.write_bytes(self.stored[key])

    def write(self, key: str, body: bytes, _content_type: str) -> None:
        """Store the object; a status is recorded once stored, the first naming a job only after the gate opens."""
        if key == STATUS_KEY:
            status = reading.read_run_status(key, body)
            if status.current is not None and not self.held.is_set():
                self.held.set()
                self.gate.wait(WAIT_S)
            self.written.append(status)
        self.stored[key] = body

    def write_new(self, key: str, body: bytes, content_type: str) -> bool:
        """Store the object unless it exists."""
        if key in self.stored:
            return False
        self.write(key, body, content_type)
        return True

    def delete(self, key: str) -> None:
        """Remove the object."""
        self.stored.pop(key, None)


def wait_for(condition: Callable[[], bool]) -> bool:
    """Wait until the condition holds or `WAIT_S` passes; return whether it holds."""
    deadline = time.monotonic() + WAIT_S
    while not condition() and time.monotonic() < deadline:
        time.sleep(FAST_HEARTBEAT_S)
    return condition()


def test_a_heartbeat_never_publishes_an_older_status(monkeypatch: pytest.MonkeyPatch) -> None:
    """A heartbeat waiting behind an upload publishes the status current when its turn comes, never an older one.

    The job's upload is held; meanwhile the heartbeat queues up behind it and the engine becomes
    ready. Every upload after the held one says `engine_ready`, so no older state is published
    again with a fresher `updated_at`.
    """
    monkeypatch.setattr(status_module, "HEARTBEAT_INTERVAL_S", FAST_HEARTBEAT_S)
    store = HeldStatusStore()
    initial = RunStatus(
        run_id=RUN_ID,
        pod_id="podowner",
        state="starting",
        started_at=START,
        updated_at=START,
        deadline_at=START + timedelta(hours=1),
        done_jobs=0,
        total_jobs=1,
    )
    reporter = status_module.StatusReporter(store, initial, Path("missing.log"), lambda: START)
    reporter.start_heartbeat()
    holder = threading.Thread(target=reporter.job_started, args=(JOB,))
    holder.start()
    assert store.held.wait(WAIT_S), "the job's status was not uploaded"
    time.sleep(QUEUE_UP_S)
    ready = threading.Thread(target=reporter.mark_engine_ready)
    ready.start()
    assert wait_for(lambda: reporter.snapshot().engine_ready), "the engine did not become ready"

    store.gate.set()
    for thread in (holder, ready):
        thread.join(WAIT_S)
    assert reporter.stop_for_release()

    after_held = 1 + next(index for index, status in enumerate(store.written) if status.current is not None)
    later = store.written[after_held:]
    assert later
    assert [status.engine_ready for status in later] == [True for _ in later]
