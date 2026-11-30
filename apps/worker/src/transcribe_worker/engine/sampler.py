"""Samples the GPU memory in use on a daemon thread while a job's engine step runs (engine process only).

A reading taken only after the step would miss the in-batch peak, so the sampler reads at the
step's start, every interval while it runs, and at its end. A failed reading stops the sampling
for the rest of the step and never fails the job.
"""

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

logger = logging.getLogger(__name__)

# Returns the memory in use (MiB), or None when it cannot be read.
type Reader = Callable[[], float | None]


class PeakMemory:
    """The highest memory reading of one step (MiB); shared by the step and the sampler thread."""

    def __init__(self) -> None:
        """Start with no reading."""
        self._lock = threading.Lock()
        self._peak: float | None = None
        self._stopped = False

    @property
    def mib(self) -> float | None:
        """Return the highest reading so far, or None when none succeeded."""
        with self._lock:
            return self._peak

    def sample(self, read: Reader) -> bool:
        """Take one reading; False once reading failed or memory is unknown (sampling then stops)."""
        with self._lock:
            if self._stopped:
                return False
        try:
            used = read()
        except Exception:
            logger.warning("GPU memory sampling stopped for this job", exc_info=True)
            used = None
        with self._lock:
            if used is None:
                self._stopped = True
            elif self._peak is None or used > self._peak:
                self._peak = used
        return used is not None


class MemorySampler:
    """Reads the device memory in use on a daemon thread while a `sampling` block runs."""

    def __init__(self, read: Reader, interval_s: float, stop_timeout_s: float) -> None:
        """Remember the reading function, the seconds between readings and how long to wait for the thread."""
        self._read = read
        self._interval_s = interval_s
        self._stop_timeout_s = stop_timeout_s

    @contextmanager
    def sampling(self, peak: PeakMemory) -> Iterator[None]:
        """Keep `peak` up to date while the block runs: readings at its start, every interval and at its end.

        The thread is stopped and joined when the block ends, also on an exception.
        """
        stop = threading.Event()
        thread: threading.Thread | None = None
        # The first reading runs on the engine's own thread; an NVML call that hangs there is
        # bounded by the job timeout, which kills the engine process.
        if peak.sample(self._read):
            thread = threading.Thread(
                target=self._sample_until,
                args=(peak, stop),
                name="gpu-memory-sampler",
                daemon=True,
            )
            thread.start()
        try:
            yield
        finally:
            stop.set()
            self._stop(thread, peak)

    def _sample_until(self, peak: PeakMemory, stop: threading.Event) -> None:
        while not stop.wait(self._interval_s):
            if not peak.sample(self._read):
                break

    def _stop(self, thread: threading.Thread | None, peak: PeakMemory) -> None:
        if thread is None:
            return
        thread.join(self._stop_timeout_s)
        if thread.is_alive():
            logger.warning("GPU memory sampler did not stop within %.0f s", self._stop_timeout_s)
        else:
            # The last reading, at the step's end, also on the engine's thread (bounded by the job timeout).
            peak.sample(self._read)
