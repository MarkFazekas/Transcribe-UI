"""Runs the Transcriber in a child process, so a hung or crashed job cannot stop the run.

A CUDA call cannot be interrupted from Python, so the per-job timeout kills the whole engine
process; the next job starts a fresh one (models load again from the image). The child is
started with "spawn" (no inherited threads or CUDA state) and builds the Transcriber and the GPU
probe from "module:callable" paths. The GPU is read only here (architecture §5.3 "GPU and pricing
log"): its facts come with the "ready" message, each job's peak memory with its phase times.
"""

import importlib
import logging
import multiprocessing
import time
from multiprocessing.connection import Connection
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeGuard

from pydantic import BaseModel, ValidationError

from transcribe_contracts.classes import EngineInfo
from transcribe_worker.engine.classes import GpuFacts, ReadyReport, Transcript
from transcribe_worker.engine.constants import (
    GPU_PROBE_FACTORY,
    GPU_SAMPLE_INTERVAL_S,
    GPU_SAMPLER_STOP_TIMEOUT_S,
    MESSAGE_ERROR,
    MESSAGE_GPU,
    MESSAGE_OK,
    MESSAGE_PARTS,
    MESSAGE_READY,
    MESSAGE_START_FAILED,
    NO_LANGUAGE_NOTICE,
    STOP_TIMEOUT_S,
    UNKNOWN,
    WHISPERX_ASR_LOGGER,
)
from transcribe_worker.engine.gpu import (
    architecture,
    describe_error,
    describe_gpu,
    describe_runtime,
    unavailable_probe,
)
from transcribe_worker.engine.interface import GpuProbe, Transcriber
from transcribe_worker.engine.sampler import MemorySampler, PeakMemory

if TYPE_CHECKING:
    from multiprocessing.process import BaseProcess

logger = logging.getLogger(__name__)

# A job as the engine process takes it: the audio path, the language, careful or not.
type JobRequest = tuple[str, str, bool]


class EngineError(Exception):
    """The engine could not transcribe a file (failure, crash, or timeout)."""


class EngineStartError(EngineError):
    """The engine process could not be started; no job can run, so the run must stop."""


class EngineProcess:
    """A Transcriber in a child process, restarted after a crash or a timeout."""

    def __init__(self, factory: str, start_timeout_s: float, gpu_probe: str = GPU_PROBE_FACTORY) -> None:
        """Remember how to build the engine and the GPU probe; nothing starts until `start` or the first job."""
        self._factory = factory
        self._start_timeout_s = start_timeout_s
        self._gpu_probe = gpu_probe
        self._gpu: GpuFacts | None = None
        self._context = multiprocessing.get_context("spawn")
        self._process: BaseProcess | None = None
        self._conn: Connection | None = None
        self._settings: dict[bool, EngineInfo] = {}

    def start(self) -> None:
        """Start the engine process and wait until its models are loaded.

        Raises:
            EngineStartError: The engine failed to start or did not get ready in time.
        """
        parent_conn, child_conn = self._context.Pipe()
        self._conn = parent_conn
        try:
            # The parent's copy of the child's pipe end is closed whatever happens.
            with child_conn:
                arguments = (child_conn, self._factory, self._gpu_probe)
                process = self._context.Process(target=serve, args=arguments)
                process.daemon = True
                # Kept before the spawn, so an interrupt once `start()` has a handle of the child
                # (also late in `start()`) kills it. One earlier in `start()` cannot: that child
                # ends at its first send, on the pipe `_kill` closed.
                self._process = process
                _spawn(process)
            self._await_ready()
        except BaseException:
            # Whatever ends the start early (also a log failure or Ctrl+C) leaves no engine running;
            # a no-op when it is gone already or was never spawned.
            self._kill()
            raise

    @property
    def gpu(self) -> GpuFacts | None:
        """Return the GPU facts the engine reported at its last start (None before the first start)."""
        return self._gpu

    def settings(self, *, careful: bool) -> EngineInfo:
        """Return the engine settings of a mode (known once the engine has started)."""
        if not self._settings:
            self.start()
        return self._settings[careful]

    def transcribe(self, audio: Path, language: str, *, careful: bool, timeout_s: float) -> Transcript:
        """Transcribe in the engine process; restart it first if it is not running.

        Raises:
            EngineStartError: The engine had to be (re)started and could not be.
            EngineError: The job failed, the engine crashed, or the timeout passed (the engine
                process is then killed and restarted for the next job).
        """
        if self._conn is None:
            self.start()
        assert self._conn is not None  # set by start(), which raises otherwise
        job: JobRequest = (str(audio), language, careful)
        try:
            self._conn.send(job)
            # Turns its own pipe failures into an error message (the engine killed).
            kind, payload = self._receive(timeout_s, timeout_s, "job")
        except OSError as error:
            self._kill()
            msg = f"engine process was gone before the job: {describe(error)}"
            raise EngineError(msg) from error
        except BaseException:
            # Whatever interrupts the job (also Ctrl+C in the wait) leaves no engine running with
            # a half-sent job or an unread answer.
            self._kill()
            raise
        return job_transcript(kind, payload)

    def close(self) -> None:
        """Ask the engine process to exit, and kill it if it does not (also when the wait is interrupted)."""
        try:
            if self._conn is not None and self._process is not None:
                self._conn.send(None)
                self._process.join(STOP_TIMEOUT_S)
        except OSError:
            logger.warning("engine pipe already closed")
        finally:
            self._kill()

    def _await_ready(self) -> None:
        """Wait for the started engine's GPU facts and "ready" within the one start limit.

        Each message is read in full before anything is kept, so an unreadable one changes nothing.

        Raises:
            EngineStartError: The engine failed, died or timed out during its start, or sent a
                start message that could not be read (the caller kills the engine).
        """
        deadline = time.monotonic() + self._start_timeout_s
        kind, payload = self._receive(self._start_timeout_s, self._start_timeout_s, "start")
        if kind == MESSAGE_GPU:
            # Sent before the models load, so a start that dies or hangs still names the GPU.
            self._gpu = carried_over(self._gpu, start_message(GpuFacts, payload))
            logger.info("GPU: %s", describe_gpu(self._gpu))
            # The wait for "ready" gets the rest of the one start limit; a timeout names the limit.
            remaining_s = max(0, deadline - time.monotonic())
            kind, payload = self._receive(remaining_s, self._start_timeout_s, "start")
        if kind != MESSAGE_READY:
            msg = f"engine did not start: {payload}"
            raise EngineStartError(msg)
        self._ready(start_message(ReadyReport, payload))

    def _ready(self, report: ReadyReport) -> None:
        """Keep the settings, runtime versions and self-test time of a started engine, and log them."""
        normal, careful = report.modes
        self._settings = {False: normal, True: careful}
        logger.info("engine ready: %s", self._settings[False].model_dump())
        update = {"runtime": report.runtime, "self_test_s": report.self_test_s}
        self._gpu = (self._gpu or GpuFacts()).model_copy(update=update)
        logger.info("engine runtime: %s", describe_runtime(self._gpu))
        logger.info("GPU self-test passed in %.1f s", report.self_test_s)

    def _receive(self, timeout_s: float, limit_s: float, what: str) -> tuple[str, Any]:
        """Wait up to `timeout_s` for a message; a timeout names `limit_s` (the whole limit `timeout_s` is left of).

        A timeout, a dead engine, or a message that cannot be unpickled or is not a (kind, payload)
        pair gives an error message instead, and the engine is killed (restarted by the next start).
        """
        assert self._conn is not None  # only called while a process runs
        try:
            ready = self._conn.poll(timeout_s)
        except OSError:
            ready = False
        if not ready:
            self._kill()
            return MESSAGE_ERROR, f"engine {what} timed out after {limit_s:.0f} s; engine restarted"
        try:
            message = self._conn.recv()
        except (EOFError, OSError):
            exit_code = _exit_code(self._process)
            self._kill()
            return MESSAGE_ERROR, f"engine process died during the {what} (exit code {exit_code})"
        except Exception as error:  # UnpicklingError, AttributeError, ImportError, ...: never leave it running
            logger.warning("engine message could not be read", exc_info=True)
            # The full error is in the log; the message names its type.
            problem = type(error).__name__
        else:
            if is_message(message):
                return message
            problem = f"not a (kind, payload) pair: {type(message).__name__}"
        self._kill()
        return MESSAGE_ERROR, f"engine sent an unreadable message during the {what} ({problem})"

    def _kill(self) -> None:
        if self._process is not None and self._process.is_alive():
            self._process.kill()
            self._process.join(STOP_TIMEOUT_S)
        if self._conn is not None:
            self._conn.close()
        self._process = None
        self._conn = None


def job_transcript(kind: str, payload: object) -> Transcript:
    """Return the transcript a job's answer carries.

    Raises:
        EngineError: The job failed (its error), or the transcript could not be read.
    """
    if kind != MESSAGE_OK:
        raise EngineError(str(payload))
    try:
        return Transcript.model_validate(payload)
    except ValidationError as error:
        msg = f"engine returned an invalid transcript: {error.error_count()} errors"
        raise EngineError(msg) from error


def _spawn(process: "BaseProcess") -> None:
    """Start the engine process.

    Raises:
        EngineStartError: The process could not be spawned (an OS error, but also a failed pickling
            or import): no job can run, so the run stops instead of every job trying again.
    """
    try:
        process.start()
    except Exception as error:
        msg = f"engine process could not be spawned: {describe(error)}"
        raise EngineStartError(msg) from error


def serve(conn: Connection, factory: str, gpu_probe: str) -> None:
    """Child process main loop: build the engine, then answer jobs until None arrives."""
    logging.basicConfig(level=logging.INFO)
    logging.getLogger(WHISPERX_ASR_LOGGER).addFilter(drop_language_notice)
    probe = _probe(gpu_probe)
    gpu = _facts(probe)
    conn.send((MESSAGE_GPU, gpu.model_dump()))
    try:
        transcriber: Transcriber = _build_object(factory)
        settings = _settings_of(transcriber)
    except Exception as error:  # noqa: BLE001 - any start failure is reported to the parent
        conn.send((MESSAGE_START_FAILED, describe(error)))
        return
    self_test_s, problem = _self_test(transcriber, gpu)
    if problem is not None:
        conn.send((MESSAGE_START_FAILED, problem))
        return
    report = {"modes": settings, "runtime": _runtime_of(transcriber), "self_test_s": self_test_s}
    conn.send((MESSAGE_READY, report))
    sampler = MemorySampler(probe.memory_used_mib, GPU_SAMPLE_INTERVAL_S, GPU_SAMPLER_STOP_TIMEOUT_S)
    while True:
        request = conn.recv()
        if request is None:
            return
        conn.send(_answer(transcriber, sampler, request))


def drop_language_notice(record: logging.LogRecord) -> bool:
    """Drop WhisperX's notice that the model was loaded without a language (it would detect one).

    The model is shared by every language, so it is loaded without one; each job then passes
    its own language, and no detection runs. The engine logs that itself instead.
    """
    return not record.getMessage().startswith(NO_LANGUAGE_NOTICE)


def is_message(received: object) -> TypeGuard[tuple[str, Any]]:
    """Return whether what the pipe gave is a message: a (kind, payload) pair with a text kind."""
    if not isinstance(received, tuple) or len(received) != MESSAGE_PARTS:
        return False
    kind = received[0]
    return isinstance(kind, str)


def start_message[ModelT: BaseModel](model: type[ModelT], payload: object) -> ModelT:
    """Return a start message's payload read as the model.

    Raises:
        EngineStartError: The payload does not fit the model.
    """
    try:
        return model.model_validate(payload)
    except ValidationError as error:
        msg = f"engine sent an unreadable start message: {describe(error)}"
        raise EngineStartError(msg) from error


def carried_over(previous: GpuFacts | None, gpu: GpuFacts) -> GpuFacts:
    """Return a start's GPU facts with the runtime and self-test time of the last start that got ready.

    Its own "ready" replaces them; a restart that fails before "ready" (also by a failed
    self-test) would otherwise leave the pricing summary without them.
    """
    if previous is None:
        return gpu
    return gpu.model_copy(update={"runtime": previous.runtime, "self_test_s": previous.self_test_s})


def _exit_code(process: "BaseProcess | None") -> int | None:
    """Wait briefly for a dying engine process and return its exit code (None if unknown)."""
    if process is None:
        return None
    process.join(STOP_TIMEOUT_S)
    return process.exitcode


def describe(error: BaseException) -> str:
    """Return an error as 'Type: message' for job results and logs."""
    return f"{type(error).__name__}: {error}"


def _answer(transcriber: Transcriber, sampler: MemorySampler, request: JobRequest) -> tuple[str, Any]:
    """Run one job while the sampler reads the GPU memory; the peak goes with the phase times."""
    audio, language, careful = request
    peak = PeakMemory()
    try:
        with sampler.sampling(peak):
            transcript = transcriber.transcribe(Path(audio), language, careful=careful)
    except Exception as error:
        logger.exception("transcription failed")
        return MESSAGE_ERROR, describe(error)
    return MESSAGE_OK, with_peak(transcript, peak.mib).model_dump()


def with_peak(transcript: Transcript, peak_mib: float | None) -> Transcript:
    """Return the transcript with the step's peak GPU memory in its phase times (none: unchanged)."""
    if transcript.phases is None:
        return transcript
    phases = transcript.phases.model_copy(update={"peak_memory_mib": peak_mib})
    return transcript.model_copy(update={"phases": phases})


def _probe(factory: str) -> GpuProbe:
    """Build the GPU probe; a failure makes every GPU figure unknown instead of stopping the engine."""
    try:
        probe: GpuProbe = _build_object(factory)
    except Exception as error:
        logger.warning("GPU probe %s could not be built", factory, exc_info=True)
        return unavailable_probe(describe_error(error))
    return probe


def _self_test(transcriber: Transcriber, gpu: GpuFacts) -> tuple[float, str | None]:
    """Run the engine's GPU self-test; return its seconds and, when it failed, why."""
    started = time.perf_counter()
    try:
        transcriber.self_test()
    except Exception as error:
        logger.exception("GPU self-test failed")
        spent_s = time.perf_counter() - started
        where = f"{gpu.name or UNKNOWN} ({architecture(gpu)})"
        problem = f"GPU self-test failed on {where} after {spent_s:.1f} s: {describe(error)}"
        return spent_s, f"{problem}; the image may not support this GPU"
    return time.perf_counter() - started, None


def _facts(probe: GpuProbe) -> GpuFacts:
    """Return the probe's GPU facts; a failure becomes the reason instead (the GPU log never stops the engine)."""
    try:
        return probe.facts()
    except Exception as error:  # noqa: BLE001 - the GPU log must never stop the engine
        return GpuFacts(nvml_error=describe_error(error))


def _runtime_of(transcriber: Transcriber) -> dict[str, str]:
    """Return the engine's runtime versions; a failure is reported in place of them."""
    try:
        return transcriber.runtime()
    except Exception as error:  # noqa: BLE001 - the GPU log must never stop the engine
        return {"error": describe(error)}


def _settings_of(transcriber: Transcriber) -> list[dict[str, Any]]:
    return [transcriber.settings(careful=careful).model_dump() for careful in (False, True)]


def _build_object(factory: str) -> Any:  # noqa: ANN401 - whatever the "module:callable" path builds
    module_name, _, attribute = factory.partition(":")
    builder = getattr(importlib.import_module(module_name), attribute)
    return builder()
