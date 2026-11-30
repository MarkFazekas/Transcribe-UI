"""The GPU diagnostic the run builds from a failed engine start (plans/secure-gpus.md §5a "The diagnostic")."""

from datetime import datetime

from transcribe_contracts.constants import (
    DIAGNOSTIC_NAME_MAX,
    DIAGNOSTIC_RUNTIME_MAX,
    DIAGNOSTIC_TEXT_MAX,
    SCHEMA_VERSION,
    STAGE_SELF_TEST_TORCH,
    STAGE_UNKNOWN,
)
from transcribe_contracts.diagnostic import DiagnosticFrame
from transcribe_worker.engine.classes import GpuFacts, StartFailure
from transcribe_worker.engine.constants import REDACTED
from transcribe_worker.engine.host import EngineStartError
from transcribe_worker.pipeline.diagnostic import DiagnosticContext, gpu_diagnostic
from transcribe_worker.pipeline.pod import HostFacts

NOW = datetime.fromisoformat("2026-11-30T12:00:00+00:00")
POD_ID = "abc123"
SECRET = "a-secret-value-123456"  # noqa: S105 - a fake credential
FACTS = GpuFacts(
    name="NVIDIA RTX PRO 4500 Blackwell",
    compute_capability="12.0",
    driver="570.124.06",
    cuda_driver="12.8",
    runtime={"torch": "2.8.0"},
)
HOST = HostFacts(started=0, environment=(("CUDA_VERSION", "12.8.1"),))
CONTEXT = DiagnosticContext(pod_id=POD_ID, host=HOST, now=lambda: NOW, secrets=(SECRET,))


def test_the_engine_report_goes_with_the_gpu() -> None:
    """The engine's report (stage, error, types, frames, versions) and the GPU's facts, the image's CUDA, the schema."""
    frame = DiagnosticFrame(filename="whisperx_engine.py", line=1, function="self_test_torch")
    failure = StartFailure(
        stage=STAGE_SELF_TEST_TORCH,
        error="GPU self-test failed",
        exceptions=("RuntimeError",),
        frames=(frame,),
        runtime={"torch": "2.8.0+cu128"},
    )

    diagnostic = gpu_diagnostic(EngineStartError("engine did not start", failure), FACTS, CONTEXT)

    expected = (POD_ID, NOW, STAGE_SELF_TEST_TORCH, "GPU self-test failed", ("RuntimeError",), (frame,))
    found = (
        diagnostic.pod_id,
        diagnostic.at,
        diagnostic.stage,
        diagnostic.error,
        diagnostic.exceptions,
        diagnostic.frames,
    )
    assert found == expected
    assert (diagnostic.gpu_name, diagnostic.compute_capability, diagnostic.runtime) == (
        FACTS.name,
        "12.0",
        {"torch": "2.8.0+cu128"},
    )
    assert (diagnostic.contracts_version, diagnostic.image_cuda, diagnostic.cuda_driver) == (
        SCHEMA_VERSION,
        "12.8.1",
        "12.8",
    )


def test_a_start_without_report_is_unknown() -> None:
    """A start that timed out or died sent no report: stage `unknown`, the parent's facts and types, no frames, sanitized."""
    error = EngineStartError(f"engine did not start: engine start timed out ({SECRET})")

    diagnostic = gpu_diagnostic(error, FACTS, CONTEXT)

    assert (diagnostic.stage, diagnostic.exceptions, diagnostic.frames) == (STAGE_UNKNOWN, ("EngineStartError",), ())
    assert (diagnostic.runtime, diagnostic.gpu_name) == (FACTS.runtime, FACTS.name)
    assert diagnostic.error == f"engine did not start: engine start timed out ({REDACTED})"


def test_every_field_is_bounded() -> None:
    """Over-long facts are cut to the contract's limits rather than failing the diagnostic."""
    long_facts = GpuFacts(
        name="G" * (DIAGNOSTIC_NAME_MAX * 2),
        runtime={f"library{index}": "v" * (DIAGNOSTIC_NAME_MAX * 2) for index in range(DIAGNOSTIC_RUNTIME_MAX * 2)},
    )
    error = EngineStartError("x" * (DIAGNOSTIC_TEXT_MAX * 2))

    diagnostic = gpu_diagnostic(error, long_facts, CONTEXT)

    assert len(diagnostic.error) == DIAGNOSTIC_TEXT_MAX
    assert (len(diagnostic.gpu_name or ""), len(diagnostic.runtime)) == (DIAGNOSTIC_NAME_MAX, DIAGNOSTIC_RUNTIME_MAX)
    assert {len(version) for version in diagnostic.runtime.values()} == {DIAGNOSTIC_NAME_MAX}


def test_no_gpu_facts_are_unknown() -> None:
    """An engine that never sent its GPU facts: every GPU field is None."""
    diagnostic = gpu_diagnostic(EngineStartError("engine process could not be spawned"), None, CONTEXT)

    assert (diagnostic.gpu_name, diagnostic.driver, diagnostic.runtime) == (None, None, {})


def test_the_runtime_versions_are_sanitized() -> None:
    """The parent's versions (a start without report) and the child's report alike: no secret, no URL credential."""
    leaky = {"torch": f"error {SECRET}", "ctranslate2": "https://user:pw@host.example/x?sig=abc"}
    expected = {"torch": f"error {REDACTED}", "ctranslate2": f"https://{REDACTED}@host.example/x"}
    parent_facts = FACTS.model_copy(update={"runtime": leaky})
    failure = StartFailure(stage=STAGE_SELF_TEST_TORCH, error="GPU self-test failed", runtime=leaky)

    parent_side = gpu_diagnostic(EngineStartError("engine start timed out"), parent_facts, CONTEXT)
    reported = gpu_diagnostic(EngineStartError("engine did not start", failure), FACTS, CONTEXT)

    assert (parent_side.runtime, reported.runtime) == (expected, expected)
