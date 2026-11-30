"""Run heartbeat: `runs/<run_id>/status.json` and the uploaded log (architecture §4).

The status is published on every change and every heartbeat. A run that releases its claim
(plans/secure-gpus.md §5a "The release") stops the heartbeat and closes the publisher instead
of publishing a final status, so no late upload can recreate `status.json` after the release
deleted it.
"""

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from transcribe_contracts import layout
from transcribe_contracts.classes import JobRef, RunState, RunStatus
from transcribe_contracts.diagnostic import GpuDiagnostic
from transcribe_worker.pipeline.constants import (
    HEARTBEAT_INTERVAL_S,
    JSON_CONTENT_TYPE,
    LOG_CONTENT_TYPE,
    LOG_FILE_NAME,
    THREAD_STOP_TIMEOUT_S,
)
from transcribe_worker.pipeline.storage import ObjectStore

if TYPE_CHECKING:
    from transcribe_worker.pipeline.config import WorkerConfig

logger = logging.getLogger(__name__)


class _Publisher:
    """Uploads a status and the log; whole publishes are serialised, failures only logged."""

    def __init__(self, store: ObjectStore, log_file: Path, now: Callable[[], datetime]) -> None:
        """Publish to `store`; `now` stamps each upload's `updated_at`."""
        self._store = store
        self._log_file = log_file
        self._now = now
        # Serialises whole publishes; each reads the current status only once it holds the lock,
        # so an older snapshot never overwrites a newer one in R2 (except the final status, which
        # writes over an upload stuck for longer than 60 s). Lock order: this lock, then the
        # reporter's (never the other way round).
        self._lock = threading.Lock()
        self._closed = False
        # Set once a status with `engine_ready` is in R2 (the owner's cancel waits for it).
        self.engine_ready_published = threading.Event()

    def publish(self, current: Callable[[], RunStatus], lock_timeout_s: float = -1) -> None:
        """Upload the current status and the log, unless closed.

        Args:
            current: Returns the status to upload, called once the upload may start (its
                `updated_at` is set now), so a publish never uploads a status older than the last.
            lock_timeout_s: How long to wait for an upload in flight (-1: as long as it takes).
        """
        acquired = self._lock.acquire(timeout=lock_timeout_s)
        if not acquired:
            # Only the final status waits with a limit: it is written over the stuck upload.
            logger.warning("an earlier status upload is still running; publishing over it")
        try:
            if not self._closed:
                self._upload(current())
        except Exception:
            logger.warning("could not publish the run status", exc_info=True)
        finally:
            if acquired:
                self._lock.release()

    def close(self, timeout_s: float) -> bool:
        """Wait up to `timeout_s` for an upload in flight, then publish nothing more; False if it did not end."""
        if not self._lock.acquire(timeout=timeout_s):
            return False
        self._closed = True
        self._lock.release()
        return True

    def _upload(self, status: RunStatus) -> None:
        current = status.model_copy(update={"updated_at": self._now()})
        key = layout.run_status_key(current.run_id)
        self._store.write(key, current.model_dump_json().encode(), JSON_CONTENT_TYPE)
        if current.engine_ready:
            self.engine_ready_published.set()
        if self._log_file.exists():
            log_key = layout.run_log_key(current.run_id)
            self._store.write(log_key, self._log_file.read_bytes(), LOG_CONTENT_TYPE)


class _Heartbeat:
    """Calls `beat` every heartbeat interval from a background thread until stopped."""

    def __init__(self, beat: Callable[[], None]) -> None:
        """Remember what each heartbeat does; nothing runs until `start`."""
        self._do_beat = beat
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Start the heartbeat thread."""
        self._thread = threading.Thread(target=self._beat, name="heartbeat", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float) -> bool:
        """Stop the thread and wait up to `timeout_s` for it (and its upload in flight); False if it still runs."""
        self._stop.set()
        if self._thread is None:
            return True
        self._thread.join(timeout_s)
        return not self._thread.is_alive()

    def _beat(self) -> None:
        while not self._stop.wait(HEARTBEAT_INTERVAL_S):
            self._do_beat()


class StatusReporter:
    """Keeps the run's progress and publishes it with the log, on change and every heartbeat.

    Publishing failures are logged and never stop the run.
    """

    def __init__(  # noqa: WPS211 - each argument is a distinct, injected dependency
        self,
        store: ObjectStore,
        status: RunStatus,
        log_file: Path,
        now: Callable[[], datetime],
    ) -> None:
        """Start from an initial status (state "starting")."""
        self._status = status
        self._now = now
        self._lock = threading.Lock()
        self._publisher = _Publisher(store, log_file, now)
        self._heartbeat = _Heartbeat(lambda: self._publisher.publish(self.snapshot))
        # Set once a status with `engine_ready` is in R2 (the owner's cancel waits for it).
        self.engine_ready_published = self._publisher.engine_ready_published

    def start_heartbeat(self) -> None:
        """Publish now and then every heartbeat interval from a background thread."""
        self._publisher.publish(self.snapshot)
        self._heartbeat.start()

    def snapshot(self) -> RunStatus:
        """Return the current status."""
        with self._lock:
            return self._status

    def transcribing(self, total_jobs: int) -> None:
        """Mark the run as transcribing `total_jobs` jobs."""
        self._update(state="transcribing", total_jobs=total_jobs)

    def mark_engine_ready(self) -> None:
        """Record that the engine started and passed its GPU self-test (published at once)."""
        self._update(engine_ready=True)

    def job_started(self, current: JobRef) -> None:
        """Record the job being processed."""
        self._update(current=current)

    def job_finished(self) -> None:
        """Count a finished job."""
        with self._lock:
            done_jobs = self._status.done_jobs + 1
        self._update(done_jobs=done_jobs, current=None)

    def finish(self, error: str | None, diagnostic: GpuDiagnostic | None = None) -> None:
        """Stop the heartbeat and publish the final state ("failed" with an error and maybe a GPU diagnostic)."""
        self._heartbeat.stop(THREAD_STOP_TIMEOUT_S)
        state: RunState = "failed" if error else "finished"
        # Bounded wait for a heartbeat upload still in flight; the R2 timeouts bound the rest.
        self._update(
            state=state,
            current=None,
            error=error,
            diagnostic=diagnostic,
            lock_timeout_s=THREAD_STOP_TIMEOUT_S,
        )

    def stop_for_release(self) -> bool:
        """Stop the heartbeat, wait for its upload in flight and publish nothing more; False if they did not end in time.

        Then nothing can recreate `status.json` after a release deleted it. On False the release
        is skipped (a late upload could still land), and the non-final status stays.
        """
        if not self._heartbeat.stop(THREAD_STOP_TIMEOUT_S):
            return False
        return self._publisher.close(THREAD_STOP_TIMEOUT_S)

    def _update(self, *, lock_timeout_s: float = -1, **changes: object) -> None:
        with self._lock:
            merged = {**self._status.model_dump(), **changes, "updated_at": self._now()}
            self._status = RunStatus.model_validate(merged)
        # Not under the reporter's lock: the publisher takes its own first (see `_Publisher`).
        self._publisher.publish(self.snapshot, lock_timeout_s)


def failed_status(
    status: RunStatus,
    error: str,
    diagnostic: GpuDiagnostic | None,
    now: Callable[[], datetime],
) -> RunStatus:
    """Return the failed status `StatusReporter.finish` would have published (a release's report carries it)."""
    changes = {
        "state": "failed",
        "current": None,
        "error": error,
        "diagnostic": diagnostic,
        "updated_at": now(),
    }
    return RunStatus.model_validate({**status.model_dump(), **changes})


def start_status(store: ObjectStore, config: "WorkerConfig", now: Callable[[], datetime]) -> StatusReporter:
    """Publish the "starting" status of a run and start its heartbeat."""
    started_at = now()
    status = RunStatus(
        run_id=config.run_id,
        pod_id=config.pod_id,
        state="starting",
        started_at=started_at,
        updated_at=started_at,
        deadline_at=started_at + timedelta(seconds=config.max_runtime_s),
        done_jobs=0,
        total_jobs=0,
    )
    reporter = StatusReporter(store, status, config.work_dir / LOG_FILE_NAME, now)
    reporter.start_heartbeat()
    return reporter
