"""The engine process's start messages (architecture §5.3 "GPU and pricing log"), run in-process.

`serve` gets a recording pipe end that answers the stop message at once, so each test sees the
messages a start sends: the GPU facts first, then "ready" (settings, runtime versions, self-test
seconds) or "start_failed".
"""

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from transcribe_worker.engine.constants import (
    FAKE_GPU_PROBE_FACTORY,
    FAKE_SELF_TEST_FAIL_FLAG_ENV,
    MESSAGE_GPU,
    MESSAGE_READY,
    MESSAGE_START_FAILED,
    WHISPERX_ASR_LOGGER,
)
from transcribe_worker.engine.convert import collect_runtime
from transcribe_worker.engine.fake import FakeTranscriber
from transcribe_worker.engine.fake_gpu import FakeGpuProbe
from transcribe_worker.engine.host import drop_language_notice, serve

# The fake engine, as the worker names it (`pipeline.constants.ENGINE_FACTORIES`).
FAKE_FACTORY = "transcribe_worker.engine.fake:FakeTranscriber"
MISSING_PROBE = "transcribe_worker.engine.no_such_probe:Probe"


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
    _, runtime, self_test_s = messages[1][1]
    assert (runtime, self_test_s >= 0) == ({"fake": "1"}, True)


def test_failing_runtime_is_reported_in_its_place(monkeypatch: pytest.MonkeyPatch) -> None:
    """A runtime read that raises does not stop the engine: the error stands in for the versions."""
    monkeypatch.setattr(FakeTranscriber, "runtime", failing)

    messages = start_messages()

    assert messages[-1][0] == MESSAGE_READY
    assert messages[-1][1][1] == {"error": "RuntimeError: broken call"}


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
    problem: str = messages[1][1]
    assert problem.startswith("GPU self-test failed on Fake GPU (sm_86) after ")
    assert problem.endswith(
        " s: FakeError: CUDA error: no kernel image is available for execution on the device; "
        "the image may not support this GPU",
    )
