"""The engine process's start (run by `host.serve` in the child): GPU facts, models, self-test, report.

The start sends the GPU facts first, so a start that dies or hangs still names the GPU, then
either "ready" (a `ReadyReport`) or "start_failed" (a `StartFailure`). The runtime versions are
read before the models load by a reader that never raises, so every failure reports them.
"""

import importlib
import logging
import time
from multiprocessing.connection import Connection
from typing import Any

from transcribe_contracts.constants import STAGE_MODEL_LOAD, STAGE_SELF_TEST_DECODE, STAGE_SELF_TEST_TORCH
from transcribe_worker.engine.classes import GpuFacts, StartFailure
from transcribe_worker.engine.constants import (
    GPU_PROBE_FACTORY,
    MESSAGE_GPU,
    MESSAGE_READY,
    MESSAGE_START_FAILED,
    UNKNOWN,
)
from transcribe_worker.engine.failure import read_runtime, start_failure
from transcribe_worker.engine.gpu import architecture, describe_error, unavailable_probe
from transcribe_worker.engine.interface import GpuProbe, Transcriber

logger = logging.getLogger(__name__)

# The settings of normal and careful mode, in that order, as the "ready" message carries them.
type ModeSettings = list[dict[str, Any]]


def start_engine(
    conn: Connection,
    factory: str,
    gpu_probe: str,
    secrets: tuple[str, ...],
) -> tuple[Transcriber, GpuProbe] | None:
    """Build the engine and run its self-test, sending the start messages; return it and the probe, or None after a failure.

    Args:
        conn: The child's end of the pipe.
        factory: "module:callable" building the Transcriber.
        gpu_probe: "module:callable" building the GPU probe.
        secrets: The worker's secret values, replaced in a failure's texts.
    """
    probe = probe_of(gpu_probe)
    gpu = gpu_facts(probe)
    conn.send((MESSAGE_GPU, gpu.model_dump()))
    runtime: dict[str, str] = {}
    try:
        runtime = read_runtime(factory)
        transcriber, settings = _built(factory)
    except Exception as error:  # any start failure is reported to the parent
        logger.exception("the engine could not load its models")
        failure = start_failure(STAGE_MODEL_LOAD, describe_error(error), error, runtime, secrets)
        conn.send((MESSAGE_START_FAILED, failure.model_dump()))
        return None
    self_test_s, problem = _self_test(transcriber, gpu, runtime, secrets)
    if problem is not None:
        conn.send((MESSAGE_START_FAILED, problem.model_dump()))
        return None
    conn.send((MESSAGE_READY, {"modes": settings, "runtime": runtime, "self_test_s": self_test_s}))
    return transcriber, probe


def probe_of(factory: str) -> GpuProbe:
    """Build the GPU probe; a failure makes every GPU figure unknown instead of stopping the engine."""
    try:
        probe: GpuProbe = _build_object(factory)
    except Exception as error:
        logger.warning("GPU probe %s could not be built", factory, exc_info=True)
        return unavailable_probe(describe_error(error))
    return probe


def gpu_facts(probe: GpuProbe) -> GpuFacts:
    """Return the probe's GPU facts; a failure becomes the reason instead (the GPU log never stops the engine)."""
    try:
        return probe.facts()
    except Exception as error:  # noqa: BLE001 - the GPU log must never stop the engine
        return GpuFacts(nvml_error=describe_error(error))


def read_gpu_name(gpu_probe: str = GPU_PROBE_FACTORY) -> str | None:
    """Return the GPU's name read through the probe in this process, or None when unknown.

    NVML opens no CUDA context, so the worker's main process can read it beside the engine's.
    """
    return gpu_facts(probe_of(gpu_probe)).name


def _built(factory: str) -> tuple[Transcriber, ModeSettings]:
    """Build the Transcriber (its models load here) and return it with the settings of both modes."""
    transcriber: Transcriber = _build_object(factory)
    return transcriber, _settings_of(transcriber)


def _settings_of(transcriber: Transcriber) -> ModeSettings:
    return [transcriber.settings(careful=careful).model_dump() for careful in (False, True)]


def _self_test(
    transcriber: Transcriber,
    gpu: GpuFacts,
    runtime: dict[str, str],
    secrets: tuple[str, ...],
) -> tuple[float, StartFailure | None]:
    """Run the engine's GPU self-test, its decode then its torch step; return its seconds and, when it failed, why."""
    started = time.perf_counter()
    steps = (
        (STAGE_SELF_TEST_DECODE, transcriber.self_test_decode),
        (STAGE_SELF_TEST_TORCH, transcriber.self_test_torch),
    )
    for stage, step in steps:
        try:
            step()
        except Exception as error:
            logger.exception("GPU self-test failed (%s)", stage)
            spent_s = time.perf_counter() - started
            problem = _self_test_problem(gpu, spent_s, error)
            return spent_s, start_failure(stage, problem, error, runtime, secrets)
    return time.perf_counter() - started, None


def _self_test_problem(gpu: GpuFacts, spent_s: float, error: Exception) -> str:
    where = f"{gpu.name or UNKNOWN} ({architecture(gpu)})"
    problem = f"GPU self-test failed on {where} after {spent_s:.1f} s: {describe_error(error)}"
    return f"{problem}; the image may not support this GPU"


def _build_object(factory: str) -> Any:  # noqa: ANN401 - whatever the "module:callable" path builds
    module_name, _, attribute = factory.partition(":")
    builder = getattr(importlib.import_module(module_name), attribute)
    return builder()
