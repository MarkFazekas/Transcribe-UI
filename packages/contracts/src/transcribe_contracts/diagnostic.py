"""The GPU diagnostic a worker writes when its engine cannot start on the GPU (1.3, architecture §4)."""

from typing import Annotated

from pydantic import AwareDatetime, Field, NonNegativeInt, StringConstraints

from transcribe_contracts.base import ContractModel, OpenName, ShortText
from transcribe_contracts.constants import (
    DIAGNOSTIC_EXCEPTIONS_MAX,
    DIAGNOSTIC_FILE_MAX,
    DIAGNOSTIC_FRAMES_MAX,
    DIAGNOSTIC_RUNTIME_MAX,
    DIAGNOSTIC_TEXT_MAX,
)


class DiagnosticFrame(ContractModel):
    """One frame of a traceback summary: where it ran, never its locals or arguments."""

    filename: Annotated[str, StringConstraints(min_length=1, max_length=DIAGNOSTIC_FILE_MAX)]
    line: NonNegativeInt
    function: ShortText


class GpuDiagnostic(ContractModel):
    """What the worker knew when its engine could not start on the GPU; an allow-list, each None when unknown.

    Written into a failed pod's report (`PodFailure`) on a model load or GPU self-test
    failure before the claim, or into a claimant's failed `RunStatus` when its engine cannot
    start again later; the desktop renders it as the user's GPU report. Every field is bounded,
    so an object read from R2 cannot bloat what the desktop keeps.
    """

    pod_id: ShortText
    at: AwareDatetime = Field(description="When the worker built the diagnostic.")
    stage: OpenName = Field(
        description=(
            "An open set: `model_load`, `self_test_decode`, `self_test_torch`, or `unknown` (the start timed "
            "out or the engine died without saying where)."
        ),
    )
    gpu_name: ShortText | None = Field(default=None, description="The NVML device name.")
    compute_capability: ShortText | None = None
    driver: ShortText | None = None
    cuda_driver: ShortText | None = Field(default=None, description="Newest CUDA version the driver supports.")
    runtime: dict[ShortText, ShortText] = Field(
        default_factory=dict,
        max_length=DIAGNOSTIC_RUNTIME_MAX,
        description="Versions of the engine's stack (torch, its CUDA build, cuDNN, CTranslate2), when read.",
    )
    contracts_version: ShortText | None = Field(default=None, description="The worker's contracts schema version.")
    image_cuda: ShortText | None = Field(default=None, description="The base image's CUDA_VERSION.")
    error: Annotated[str, StringConstraints(min_length=1, max_length=DIAGNOSTIC_TEXT_MAX)] = Field(
        description="The sanitized error text.",
    )
    exceptions: tuple[ShortText, ...] = Field(
        default=(),
        max_length=DIAGNOSTIC_EXCEPTIONS_MAX,
        description="Exception types, the error first, then its causes.",
    )
    frames: tuple[DiagnosticFrame, ...] = Field(
        default=(),
        max_length=DIAGNOSTIC_FRAMES_MAX,
        description="The last frames of the error's traceback, innermost last.",
    )
