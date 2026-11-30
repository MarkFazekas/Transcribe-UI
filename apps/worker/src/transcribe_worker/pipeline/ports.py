"""The external dependencies of a run, injected so flow tests can replace them."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from transcribe_worker.engine.host import EngineProcess
from transcribe_worker.engine.startup import read_gpu_name
from transcribe_worker.pipeline.pod import HostFacts
from transcribe_worker.pipeline.prefetch import Decoder
from transcribe_worker.pipeline.storage import ObjectStore


@dataclass(frozen=True)
class WorkerPorts:
    """External dependencies of a run, injected so flow tests can replace them."""

    store: ObjectStore
    engine: EngineProcess
    decode: Decoder
    now: Callable[[], datetime]
    # Monotonic seconds, for phase times.
    monotonic: Callable[[], float]
    # The pod's facts read at the worker's start (log only; `started` uses `monotonic`).
    host: HostFacts
    # The GPU's NVML name read in the worker's process (no CUDA context), or None when unknown.
    gpu_name: Callable[[], str | None] = read_gpu_name
    # Waits the given number of seconds (the claim's backoff, the release's retries).
    sleep: Callable[[float], None] = time.sleep
