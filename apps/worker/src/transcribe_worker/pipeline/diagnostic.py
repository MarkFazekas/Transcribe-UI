"""The GPU diagnostic of a run whose engine could not start (plans/secure-gpus.md §5a "The diagnostic").

Built in the worker's main process from the engine's `StartFailure` (stage, sanitized error, the
engine process's frames, runtime versions) and the GPU facts the engine sent first. A start that
timed out, died or could not be spawned sent no report: its diagnostic has the stage `unknown`,
the parent's GPU facts and exception types, and no frames. An allow-list of fields only, each
bounded to the contract's limits; never the environment, never request or response data.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from transcribe_contracts.constants import (
    DIAGNOSTIC_NAME_MAX,
    DIAGNOSTIC_RUNTIME_MAX,
    SCHEMA_VERSION,
    STAGE_UNKNOWN,
)
from transcribe_contracts.diagnostic import GpuDiagnostic
from transcribe_worker.engine.classes import GpuFacts, StartFailure
from transcribe_worker.engine.failure import Versions, exception_types
from transcribe_worker.engine.host import EngineStartError
from transcribe_worker.engine.sanitize import bounded, sanitized
from transcribe_worker.pipeline.constants import IMAGE_CUDA_VARIABLE
from transcribe_worker.pipeline.pod import HostFacts


@dataclass(frozen=True)
class DiagnosticContext:
    """What the run adds to the engine's report."""

    pod_id: str
    host: HostFacts
    now: Callable[[], datetime]
    secrets: tuple[str, ...]


def gpu_diagnostic(error: EngineStartError, gpu: GpuFacts | None, context: DiagnosticContext) -> GpuDiagnostic:
    """Return the diagnostic of a failed engine start."""
    facts = gpu or GpuFacts()
    failure = error.failure or _parent_side(error, facts, context.secrets)
    return GpuDiagnostic(
        pod_id=bounded(context.pod_id, DIAGNOSTIC_NAME_MAX),
        at=context.now(),
        stage=failure.stage,
        gpu_name=_short(facts.name),
        compute_capability=_short(facts.compute_capability),
        driver=_short(facts.driver),
        cuda_driver=_short(facts.cuda_driver),
        runtime=_sanitized_runtime(failure.runtime or facts.runtime, context.secrets),
        contracts_version=SCHEMA_VERSION,
        image_cuda=_short(context.host.setting(IMAGE_CUDA_VARIABLE)),
        error=failure.error or type(error).__name__,
        exceptions=failure.exceptions,
        frames=failure.frames,
    )


def _parent_side(error: EngineStartError, facts: GpuFacts, secrets: tuple[str, ...]) -> StartFailure:
    """Return what the parent knows of a start that sent no report: the stage `unknown`, no frames."""
    return StartFailure(
        stage=STAGE_UNKNOWN,
        error=sanitized(str(error), secrets),
        exceptions=exception_types(error),
        runtime=facts.runtime,
    )


def _short(text: str | None) -> str | None:
    return bounded(text, DIAGNOSTIC_NAME_MAX) if text else None


def _sanitized_runtime(runtime: Versions, secrets: tuple[str, ...]) -> Versions:
    """Return at most `DIAGNOSTIC_RUNTIME_MAX` versions, each name and value sanitized and bounded (empty ones dropped).

    The parent's GPU facts carry the versions of the last "ready" report, which the engine
    process does not sanitize, and a failed reading's text may hold anything: both sources are
    sanitized here, as the child sanitizes its start failure's.
    """
    kept: Versions = {}
    for name, version in runtime.items():
        if name and version and len(kept) < DIAGNOSTIC_RUNTIME_MAX:
            shown_name = sanitized(name, secrets, DIAGNOSTIC_NAME_MAX)
            kept[shown_name] = sanitized(version, secrets, DIAGNOSTIC_NAME_MAX)
    return kept
