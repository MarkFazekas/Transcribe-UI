"""The engine process's start (architecture §5.3 "GPU and pricing log"), run in-process.

`serve` gets a recording pipe end that answers the stop message at once, so each test sees the
messages a start sends: the GPU facts first, then "ready" (settings, runtime versions, self-test
seconds) or "start_failed". The parent's side (`EngineProcess`) gets a scripted child process
and pipe instead of a spawned one, and a clock that moves a fixed step per reading, so a child
that dies or hangs after the GPU facts is seen without waiting for a real timeout.
"""

import logging
import pickle
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any, Self

import pytest

from transcribe_contracts.constants import STAGE_SELF_TEST_TORCH
from transcribe_worker.engine.classes import GpuFacts, StartFailure, Transcript
from transcribe_worker.engine.constants import (
    FAKE_CRASH_EXIT_CODE,
    FAKE_GPU_PROBE_FACTORY,
    FAKE_SELF_TEST_FAIL_FLAG_ENV,
    MESSAGE_GPU,
    MESSAGE_OK,
    MESSAGE_READY,
    MESSAGE_START_FAILED,
    WHISPERX_ASR_LOGGER,
)
from transcribe_worker.engine.convert import collect_runtime
from transcribe_worker.engine.fake import FakeTranscriber
from transcribe_worker.engine.fake_gpu import FakeGpuProbe
from transcribe_worker.engine.host import EngineError, EngineProcess, EngineStartError, drop_language_notice, serve

# The fake engine, as the worker names it (`pipeline.constants.ENGINE_FACTORIES`).
FAKE_FACTORY = "transcribe_worker.engine.fake:FakeTranscriber"
MISSING_PROBE = "transcribe_worker.engine.no_such_probe:Probe"
# The engine host's module: its logger's name, and where the scripted context and clock go.
HOST_MODULE = "transcribe_worker.engine.host"
# The error of a scripted self-test failure.
SELF_TEST_ERROR = "GPU self-test failed on Fake GPU (sm_86) after 0.1 s: FakeError: no kernel image"
# The fake engine's runtime version name.
FAKE_RUNTIME = "fake"
# The engine start limit the scripted starts get.
START_LIMIT_S = 1200.0
# Seconds the fake clock moves per reading (the start reads it for the deadline, then for the rest).
CLOCK_STEP_S = 7.0
# The self-test seconds a scripted "ready" reports.
SELF_TEST_S = 0.5
# A job's timeout in the scripted runs (never waited for: the scripted pipe answers at once).
JOB_TIMEOUT_S = 60.0
# The exit code of a process SIGKILL ended.
KILLED_EXIT_CODE = -9
# A job's audio and language, the audio of the job after it, and what a job that worked answers.
JOB = Path("job.wav")
NEXT_JOB = Path("next.wav")
LANGUAGE = "en"
JOB_TRANSCRIPT = Transcript(language=LANGUAGE, segments=(), aligned=False)
# The GPU name a restarted engine reports.
RESTARTED_GPU = "Restarted GPU"
# What the pipe gives that is no readable message, and the problem the error names: a message
# that cannot be unpickled (its read raises), and ones that are not (kind, payload) pairs.
UNREADABLE = MappingProxyType(
    {
        "unpickling": (pickle.UnpicklingError("bad data"), "UnpicklingError"),
        "missing-class": (AttributeError("no such class"), "AttributeError"),
        "not-a-pair": ("ready", "not a (kind, payload) pair: str"),
        "three-parts": (("ready", {}, None), "not a (kind, payload) pair: tuple"),
        "kind-not-text": ((1, {}), "not a (kind, payload) pair: tuple"),
    },
)


class RecordingConnection:
    """The parent's end of the pipe as `serve` sees it: it records what is sent, then asks to stop."""

    def __init__(self) -> None:
        """Start with nothing sent."""
        self.sent: list[tuple[str, Any]] = []

    def send(self, message: tuple[str, Any]) -> None:
        """Record a message."""
        self.sent.append(message)

    def recv(self) -> None:
        """Answer the stop message (None) at once."""


@pytest.fixture(autouse=True)
def _no_lasting_filter() -> Iterator[None]:
    """Remove the notice filter `serve` adds to WhisperX's logger."""
    yield
    logging.getLogger(WHISPERX_ASR_LOGGER).removeFilter(drop_language_notice)


def start_messages(probe: str = FAKE_GPU_PROBE_FACTORY) -> list[tuple[str, Any]]:
    """Run an engine process's start in-process and return what it sent."""
    connection = RecordingConnection()
    serve(connection, FAKE_FACTORY, probe)  # type: ignore[arg-type]  # a duck-typed pipe end
    return connection.sent


def failing(*_arguments: object) -> Any:  # noqa: ANN401 - stands in for any method
    """Fail as a broken call would."""
    msg = "broken call"
    raise RuntimeError(msg)


def test_start_sends_the_gpu_first_then_ready() -> None:
    """The GPU facts go before the models load; "ready" carries the runtime versions and the self-test time."""
    messages = start_messages()

    assert [kind for kind, _ in messages] == [MESSAGE_GPU, MESSAGE_READY]
    assert messages[0][1]["name"] == "Fake GPU"
    ready = messages[1][1]
    assert (ready["runtime"], ready["self_test_s"] >= 0) == ({"fake": "1"}, True)


def test_failing_runtime_is_reported_in_its_place(monkeypatch: pytest.MonkeyPatch) -> None:
    """A runtime read that raises does not stop the engine: the error stands in for the versions."""
    monkeypatch.setattr("transcribe_worker.engine.fake.runtime_versions", failing)

    messages = start_messages()

    assert messages[-1][0] == MESSAGE_READY
    assert messages[-1][1]["runtime"] == {"error": "RuntimeError: broken call"}


def test_one_failing_version_keeps_the_others() -> None:
    """Each runtime version is read on its own (e.g. the device name fails, torch's CUDA still counts)."""
    versions = collect_runtime({"torch_cuda": lambda: "12.8", "torch_device": failing})

    assert versions == {"torch_cuda": "12.8", "torch_device": "error: RuntimeError: broken call"}


def test_unbuildable_probe_leaves_the_gpu_unknown() -> None:
    """A bad probe path gives unknown GPU figures with the reason; the engine still starts."""
    messages = start_messages(MISSING_PROBE)

    assert [kind for kind, _ in messages] == [MESSAGE_GPU, MESSAGE_READY]
    gpu = messages[0][1]
    assert (gpu["name"], gpu["nvml_error"].startswith("GpuUnavailableError: ModuleNotFoundError")) == (None, True)


def test_failing_gpu_facts_do_not_stop_the_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """A probe whose facts raise gives the reason instead; the engine still starts."""
    monkeypatch.setattr(FakeGpuProbe, "facts", failing)

    messages = start_messages()

    assert [kind for kind, _ in messages] == [MESSAGE_GPU, MESSAGE_READY]
    assert messages[0][1]["nvml_error"] == "RuntimeError: broken call"


def test_a_failing_self_test_fails_the_start(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A GPU the kernels do not run on fails the start, after its facts were sent."""
    flag = tmp_path / "gpu-broken"
    flag.touch()
    monkeypatch.setenv(FAKE_SELF_TEST_FAIL_FLAG_ENV, str(flag))

    messages = start_messages()

    assert [kind for kind, _ in messages] == [MESSAGE_GPU, MESSAGE_START_FAILED]
    problem: str = messages[1][1]["error"]
    assert problem.startswith("GPU self-test failed on Fake GPU (sm_86) after ")
    assert problem.endswith(
        " s: FakeError: CUDA error: no kernel image is available for execution on the device; "
        "the image may not support this GPU",
    )


# A scripted message (a malformed one too), or the error its read raises (one that cannot be unpickled, Ctrl+C).
type Scripted = object


@dataclass
class Script:
    """What a scripted child does besides its messages: the errors its spawn and its sends raise, its pipe's closes."""

    start_error: BaseException | None = None
    send_error: BaseException | None = None
    # Raised by the context's `Process()` (the process object cannot be made).
    process_error: BaseException | None = None
    # Closes of the parent's pipe end, and of the parent's copy of the child's end.
    parent_closes: int = 0
    child_closes: int = 0


@dataclass(frozen=True)
class ChildEnd:
    """The parent's copy of the child's end of a scripted pipe: only its closes count."""

    script: Script

    def __enter__(self) -> Self:
        """Return the pipe end, closed on leaving."""
        return self

    def __exit__(self, *_exc_info: object) -> None:
        """Close it."""
        self.close()

    def close(self) -> None:
        """Count a close."""
        self.script.child_closes += 1


class ScriptedChild:
    """A scripted engine process and the parent's end of its pipe: it sends its messages, then dies or hangs.

    `exit_code` None means it hangs after its last message (the parent's wait times out);
    otherwise it dies with that exit code (the parent reads the end of the pipe). Its `script`
    names the errors its spawn and its sends raise, and counts the closes of its pipe ends.
    """

    def __init__(self, messages: Iterable[Scripted], exit_code: int | None) -> None:
        """Remember the script; nothing is sent or waited for yet."""
        self.messages = list(messages)
        self.exit_code = exit_code
        self.exitcode: int | None = None
        self.daemon = False
        self.waits: list[float] = []
        self.script = Script()

    @property
    def killed(self) -> bool:
        """Return whether the process was killed."""
        return self.exitcode == KILLED_EXIT_CODE

    def start(self) -> None:
        """Start (nothing to do), or raise the scripted spawn error."""
        if self.script.start_error is not None:
            raise self.script.start_error

    def is_alive(self) -> bool:
        """Return whether the process has not exited."""
        return self.exitcode is None

    def kill(self) -> None:
        """Exit as SIGKILL ends a process."""
        self.exitcode = KILLED_EXIT_CODE

    def join(self, timeout: float | None = None) -> None:
        """Return at once: the scripted process ends only through `recv` or `kill`."""

    def poll(self, timeout: float) -> bool:
        """Record the wait; return whether a message or the end of the pipe is there."""
        self.waits.append(timeout)
        return bool(self.messages) or self.exit_code is not None

    def recv(self) -> object:
        """Return the next message (or raise its scripted error); after the last one, exit and raise as a closed pipe does.

        Raises:
            EOFError: No message is left, so the process died.
        """
        if self.messages:
            message = self.messages.pop(0)
            if isinstance(message, BaseException):
                raise message
            return message
        self.exitcode = self.exit_code
        raise EOFError

    def send(self, _message: object) -> None:
        """Take a job or the stop message (the script does not depend on it), or raise the scripted send error."""
        if self.script.send_error is not None:
            raise self.script.send_error

    def close(self) -> None:
        """Count a close of the parent's pipe end."""
        self.script.parent_closes += 1


class ScriptedContext:
    """The "spawn" context as `EngineProcess` uses it: each start gets the next scripted child."""

    def __init__(self, children: list[ScriptedChild]) -> None:
        """Hand out the children in order."""
        self._children = children
        self._current: ScriptedChild | None = None

    def Pipe(self) -> tuple[ScriptedChild, ChildEnd]:  # noqa: N802 - mirrors multiprocessing's name
        """Return the next child as the parent's pipe end, and its child's end."""
        self._current = self._children.pop(0)
        return self._current, ChildEnd(self._current.script)

    def Process(self, **_options: object) -> ScriptedChild:  # noqa: N802 - mirrors multiprocessing's name
        """Return the child the last `Pipe` belongs to (its target and arguments do not matter)."""
        assert self._current is not None, "Pipe() comes first"
        if self._current.script.process_error is not None:
            raise self._current.script.process_error
        return self._current


class SteppingClock:
    """A monotonic clock that moves `CLOCK_STEP_S` at each reading."""

    def __init__(self) -> None:
        """Start at zero."""
        self._now = float(0)

    def monotonic(self) -> float:
        """Return the time, then move it on."""
        now = self._now
        self._now += CLOCK_STEP_S
        return now


def scripted_engine(monkeypatch: pytest.MonkeyPatch, children: list[ScriptedChild]) -> EngineProcess:
    """Return an EngineProcess whose starts get the scripted children and the stepping clock."""
    context = ScriptedContext(children)
    monkeypatch.setattr(f"{HOST_MODULE}.multiprocessing", SimpleNamespace(get_context=lambda _method: context))
    monkeypatch.setattr(f"{HOST_MODULE}.time", SimpleNamespace(monotonic=SteppingClock().monotonic))
    return EngineProcess(FAKE_FACTORY, START_LIMIT_S, FAKE_GPU_PROBE_FACTORY)


def gpu_message(name: str = "Fake GPU") -> tuple[str, Any]:
    """Return the "gpu" message a start sends first."""
    return MESSAGE_GPU, FakeGpuProbe().facts().model_copy(update={"name": name}).model_dump()


def ready_message(runtime_version: str = "1", self_test_s: float = SELF_TEST_S) -> tuple[str, Any]:
    """Return the "ready" message of a started fake engine."""
    modes = [FakeTranscriber().settings(careful=careful).model_dump() for careful in (False, True)]
    return MESSAGE_READY, {"modes": modes, "runtime": {"fake": runtime_version}, "self_test_s": self_test_s}


def start_script() -> list[Scripted]:
    """Return the messages of a start that gets ready."""
    return [gpu_message(), ready_message()]


def ok_message() -> tuple[str, Any]:
    """Return the answer of a job that worked (`JOB_TRANSCRIPT`)."""
    return MESSAGE_OK, JOB_TRANSCRIPT.model_dump()


def interrupted() -> None:
    """Stop as Ctrl+C does."""
    raise KeyboardInterrupt


def logged(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the messages the engine host logged."""
    return [record.getMessage() for record in caplog.records if record.name == HOST_MODULE]


@pytest.mark.parametrize(
    ("exit_code", "problem"),
    [
        (FAKE_CRASH_EXIT_CODE, f"engine process died during the start (exit code {FAKE_CRASH_EXIT_CODE})"),
        (None, f"engine start timed out after {START_LIMIT_S:.0f} s; engine restarted"),
    ],
    ids=["dies", "hangs"],
)
def test_start_failing_after_the_gpu_facts(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    exit_code: int | None,
    problem: str,
) -> None:
    """A child dying or hanging before "ready" fails the start; the GPU is logged.

    The wait for "ready" gets the rest of the one start limit, and a timeout names that limit.
    """
    caplog.set_level(logging.INFO, logger=HOST_MODULE)
    child = ScriptedChild([gpu_message()], exit_code)
    engine = scripted_engine(monkeypatch, [child])

    with pytest.raises(EngineStartError) as failure:
        engine.start()

    assert str(failure.value) == f"engine did not start: {problem}"
    # start() reads the clock twice (the deadline, then the rest), one step apart.
    assert child.waits == [START_LIMIT_S, START_LIMIT_S - CLOCK_STEP_S]
    assert [line for line in logged(caplog) if line.startswith("GPU: ")] == [
        "GPU: Fake GPU, compute capability 8.6, 24564 MiB total, driver 570.0 (CUDA 12.8)",
    ]
    # A dead child has exited already; a hung one is killed.
    assert child.killed == (exit_code is None)


def _ready_with(**fields: object) -> tuple[str, Any]:
    """Return the "ready" message of a started fake engine with these fields replaced."""
    kind, report = ready_message()
    return kind, {**report, **fields}


@pytest.mark.parametrize(
    "bad",
    [
        (MESSAGE_GPU, {"memory_total_mib": -1}),
        (MESSAGE_GPU, None),
        _ready_with(modes=[]),
        _ready_with(runtime="not a dict"),
        (MESSAGE_READY, None),
        (MESSAGE_READY, "not a dict"),
    ],
    ids=["bad-gpu", "no-gpu", "missing-modes", "bad-runtime", "no-ready", "bad-ready"],
)
def test_unreadable_start_message_fails_the_start(monkeypatch: pytest.MonkeyPatch, bad: tuple[str, Any]) -> None:
    """A start message the parent cannot read fails the start and kills the engine; a later start works.

    Nothing of an unreadable message is kept: after a bad GPU message the facts stay those of the
    start before it; after a bad "ready" the restart's GPU facts keep the last runtime.
    """
    first = ScriptedChild([gpu_message(), ready_message()], FAKE_CRASH_EXIT_CODE)
    script = [bad] if bad[0] == MESSAGE_GPU else [gpu_message(RESTARTED_GPU), bad]
    unreadable = ScriptedChild(script, exit_code=None)
    later = ScriptedChild([gpu_message("Later GPU"), ready_message("2", SELF_TEST_S * 2)], exit_code=None)
    engine = scripted_engine(monkeypatch, [first, unreadable, later])
    engine.start()
    with pytest.raises(EngineError, match="died during the job"):
        engine.transcribe(JOB, LANGUAGE, careful=False, timeout_s=JOB_TIMEOUT_S)

    with pytest.raises(EngineStartError, match=r"^engine sent an unreadable start message: "):
        engine.start()

    gpu = engine.gpu or GpuFacts()
    name = "Fake GPU" if bad[0] == MESSAGE_GPU else RESTARTED_GPU
    first_runtime = ready_message()[1]["runtime"]
    assert (unreadable.killed, gpu.name, gpu.runtime, gpu.self_test_s) == (True, name, first_runtime, SELF_TEST_S)
    engine.start()
    gpu = engine.gpu or GpuFacts()
    assert (gpu.name, gpu.self_test_s) == ("Later GPU", SELF_TEST_S * 2)


@pytest.mark.parametrize(("bad", "problem"), list(UNREADABLE.values()), ids=list(UNREADABLE))
def test_unreadable_message_fails_the_start(monkeypatch: pytest.MonkeyPatch, bad: object, problem: str) -> None:
    """A message that cannot be unpickled or is not a (kind, payload) pair fails the start and kills the engine."""
    child = ScriptedChild([gpu_message(), bad], exit_code=None)
    engine = scripted_engine(monkeypatch, [child])

    with pytest.raises(EngineStartError) as failure:
        engine.start()

    expected = f"engine did not start: engine sent an unreadable message during the start ({problem})"
    assert (str(failure.value), child.killed) == (expected, True)


@pytest.mark.parametrize(("bad", "problem"), list(UNREADABLE.values()), ids=list(UNREADABLE))
def test_unreadable_message_fails_the_job(monkeypatch: pytest.MonkeyPatch, bad: object, problem: str) -> None:
    """The same during a job fails the job and kills the engine; the next job starts a fresh one."""
    child = ScriptedChild([gpu_message(), ready_message(), bad], exit_code=None)
    fresh = ScriptedChild([gpu_message(RESTARTED_GPU), ready_message(), ok_message()], exit_code=None)
    engine = scripted_engine(monkeypatch, [child, fresh])
    engine.start()

    with pytest.raises(EngineError) as failure:
        engine.transcribe(JOB, LANGUAGE, careful=False, timeout_s=JOB_TIMEOUT_S)

    expected = f"engine sent an unreadable message during the job ({problem})"
    assert (str(failure.value), child.killed) == (expected, True)
    transcript = engine.transcribe(NEXT_JOB, LANGUAGE, careful=False, timeout_s=JOB_TIMEOUT_S)
    gpu = engine.gpu or GpuFacts()
    assert (transcript, gpu.name, fresh.messages) == (JOB_TRANSCRIPT, RESTARTED_GPU, [])


def test_interrupted_job_kills_the_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ctrl+C while a job waits for its answer kills the engine; the next job starts a fresh one."""
    child = ScriptedChild([gpu_message(), ready_message(), KeyboardInterrupt()], exit_code=None)
    fresh = ScriptedChild([gpu_message(), ready_message(), ok_message()], exit_code=None)
    engine = scripted_engine(monkeypatch, [child, fresh])
    engine.start()

    with pytest.raises(KeyboardInterrupt):
        engine.transcribe(JOB, LANGUAGE, careful=False, timeout_s=JOB_TIMEOUT_S)

    assert child.killed
    assert engine.transcribe(NEXT_JOB, LANGUAGE, careful=False, timeout_s=JOB_TIMEOUT_S) == JOB_TRANSCRIPT


def test_interrupted_spawn_kills_a_known_child(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ctrl+C late in the spawn, once the child has a handle (the scripted one always has), kills it; both ends close."""
    child = ScriptedChild(start_script(), exit_code=None)
    child.script.start_error = KeyboardInterrupt()
    engine = scripted_engine(monkeypatch, [child])

    with pytest.raises(KeyboardInterrupt):
        engine.start()

    assert (child.killed, child.script.child_closes, child.script.parent_closes) == (True, 1, 1)


@pytest.mark.parametrize(
    "error",
    [OSError("no memory"), ValueError("bad start method"), pickle.PicklingError("cannot pickle")],
    ids=["os", "value", "pickling"],
)
def test_failed_spawn_fails_the_start(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    """Any failure of the spawn is an engine start failure (the run stops); both pipe ends are closed."""
    child = ScriptedChild(start_script(), exit_code=None)
    child.script.start_error = error
    engine = scripted_engine(monkeypatch, [child])

    with pytest.raises(EngineStartError) as failure:
        engine.start()

    expected = f"engine process could not be spawned: {type(error).__name__}: {error}"
    assert (str(failure.value), child.script.child_closes, child.script.parent_closes) == (expected, 1, 1)


def test_a_process_that_cannot_be_made_fails_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pipe is made but `Process()` raises: an engine start failure, nothing to kill, both pipe ends closed."""
    child = ScriptedChild(start_script(), exit_code=None)
    child.script.process_error = OSError("no process")
    engine = engine_of(monkeypatch, child)

    with pytest.raises(EngineStartError, match=r"^engine process could not be spawned: OSError: no process$"):
        engine.start()

    assert (child.killed, child.script.child_closes, child.script.parent_closes) == (False, 1, 1)


def test_gone_engine_fails_the_job(monkeypatch: pytest.MonkeyPatch) -> None:
    """A job the pipe cannot take (the engine is gone) fails, and the engine is killed."""
    child = ScriptedChild(start_script(), exit_code=None)
    engine = scripted_engine(monkeypatch, [child])
    engine.start()
    assert (child.script.child_closes, child.script.parent_closes) == (1, 0)
    child.script.send_error = BrokenPipeError("gone")

    with pytest.raises(EngineError) as failure:
        engine.transcribe(JOB, LANGUAGE, careful=False, timeout_s=JOB_TIMEOUT_S)

    expected = "engine process was gone before the job: BrokenPipeError: gone"
    assert (str(failure.value), child.killed, child.script.parent_closes) == (expected, True, 1)


@dataclass(frozen=True)
class InterruptedJoin:
    """A child's join that Ctrl+C interrupts while the child runs (the kill's own wait returns)."""

    child: ScriptedChild

    def __call__(self, _timeout: float | None = None) -> None:
        """Stop as Ctrl+C does, unless the child was killed."""
        if not self.child.killed:
            interrupted()


def test_interrupted_close_kills_the_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ctrl+C while the close waits for the engine to exit still kills it."""
    child = ScriptedChild(start_script(), exit_code=None)
    engine = scripted_engine(monkeypatch, [child])
    engine.start()
    monkeypatch.setattr(child, "join", InterruptedJoin(child))

    with pytest.raises(KeyboardInterrupt):
        engine.close()

    assert (child.killed, child.script.parent_closes) == (True, 1)


def test_any_start_failure_kills_the_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """A start ended by something other than an engine error (here the GPU line's formatting) still kills the engine."""
    child = ScriptedChild([gpu_message(), ready_message()], exit_code=None)
    engine = scripted_engine(monkeypatch, [child])
    monkeypatch.setattr(f"{HOST_MODULE}.describe_gpu", failing)

    with pytest.raises(RuntimeError, match="broken call"):
        engine.start()

    assert child.killed


def test_failed_restart_keeps_runtime_and_self_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """A restart dying before "ready" keeps the last runtime and self-test time beside its new GPU facts."""
    crashing = ScriptedChild([gpu_message(), ready_message()], FAKE_CRASH_EXIT_CODE)
    restarting = ScriptedChild([gpu_message(RESTARTED_GPU)], FAKE_CRASH_EXIT_CODE)
    engine = scripted_engine(monkeypatch, [crashing, restarting])
    engine.start()
    with pytest.raises(EngineError, match="died during the job"):
        engine.transcribe(JOB, LANGUAGE, careful=False, timeout_s=JOB_TIMEOUT_S)

    with pytest.raises(EngineStartError, match="died during the start"):
        engine.transcribe(JOB, LANGUAGE, careful=False, timeout_s=JOB_TIMEOUT_S)

    gpu = engine.gpu or GpuFacts()
    assert (gpu.name, gpu.runtime, gpu.self_test_s) == (RESTARTED_GPU, {"fake": "1"}, SELF_TEST_S)


def test_ready_replaces_the_carried_over_values(monkeypatch: pytest.MonkeyPatch) -> None:
    """A restart that gets ready reports its own runtime and self-test time."""
    first = ScriptedChild([gpu_message(), ready_message()], FAKE_CRASH_EXIT_CODE)
    second = ScriptedChild([gpu_message(), ready_message("2", SELF_TEST_S * 2)], exit_code=None)
    engine = scripted_engine(monkeypatch, [first, second])
    engine.start()
    with pytest.raises(EngineError, match="died during the job"):
        engine.transcribe(JOB, LANGUAGE, careful=False, timeout_s=JOB_TIMEOUT_S)

    engine.start()

    gpu = engine.gpu or GpuFacts()
    assert (gpu.runtime, gpu.self_test_s) == ({"fake": "2"}, SELF_TEST_S * 2)


def engine_of(monkeypatch: pytest.MonkeyPatch, *children: ScriptedChild) -> EngineProcess:
    """Return an EngineProcess whose starts get these scripted children, in order."""
    return scripted_engine(monkeypatch, list(children))


def start_failed_message(runtime_version: str = "3") -> tuple[str, Any]:
    """Return the "start_failed" message of a start whose self-test's torch step failed."""
    failure = StartFailure(
        stage=STAGE_SELF_TEST_TORCH,
        error=SELF_TEST_ERROR,
        exceptions=("FakeError",),
        runtime={FAKE_RUNTIME: runtime_version},
    )
    return MESSAGE_START_FAILED, failure.model_dump()


def test_a_failed_start_reaches_the_parent(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first start's failure: `EngineStartError` carries the report, its text is the report's, and the versions are kept."""
    child = ScriptedChild([gpu_message(), start_failed_message()], exit_code=None)
    engine = engine_of(monkeypatch, child)

    with pytest.raises(EngineStartError) as raised:
        engine.start()

    assert str(raised.value) == f"engine did not start: {SELF_TEST_ERROR}"
    assert raised.value.failure == StartFailure.model_validate(start_failed_message()[1])
    gpu = engine.gpu or GpuFacts()
    assert (gpu.name, gpu.runtime, child.killed) == ("Fake GPU", {FAKE_RUNTIME: "3"}, True)


def test_a_start_that_dies_carries_no_report(monkeypatch: pytest.MonkeyPatch) -> None:
    """A child dying before any report: the error has no report (the run's diagnostic then says `unknown`)."""
    engine = scripted_engine(monkeypatch, [ScriptedChild([gpu_message()], FAKE_CRASH_EXIT_CODE)])

    with pytest.raises(EngineStartError) as failure:
        engine.start()

    assert failure.value.failure is None


def test_an_unreadable_report_fails_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """A "start_failed" payload that is not a `StartFailure` is an unreadable start message."""
    child = ScriptedChild([gpu_message(), (MESSAGE_START_FAILED, "a bare text")], exit_code=None)
    engine = engine_of(monkeypatch, child)

    with pytest.raises(EngineStartError, match=r"^engine sent an unreadable start message: ") as failure:
        engine.start()

    assert (failure.value.failure, child.killed) == (None, True)
