"""A run's claim and a failed pod's report (1.3, architecture §4): which pod owns a run with several queued pods."""

from typing import Self

from pydantic import AwareDatetime, Field, model_validator

from transcribe_contracts.base import ContractModel, OpenName, PodId, SchemaVersion, ShortText, fail
from transcribe_contracts.classes import Ulid
from transcribe_contracts.constants import SCHEMA_VERSION, UNKNOWN_GPU_NAME
from transcribe_contracts.diagnostic import GpuDiagnostic


class RunClaim(ContractModel):
    """Claim `runs/<run_id>/claim.json`: the pod that owns the run.

    Created once with `If-None-Match: *` by the first pod of the run whose engine started and
    passed its GPU self-test, so it can only be created, never replaced; only the run's
    collection deletes it.
    """

    schema_version: SchemaVersion = SCHEMA_VERSION
    run_id: Ulid
    pod_id: PodId
    gpu: ShortText = Field(description="The NVML device name; `unknown` (a missing name) without NVML.")
    claimed_at: AwareDatetime = Field(description="The claiming worker's clock (UTC).")

    @property
    def gpu_name(self) -> str | None:
        """Return the GPU name, or None when the worker could not read it."""
        return None if self.gpu == UNKNOWN_GPU_NAME else self.gpu


class PodFailure(ContractModel):
    """Report `runs/<run_id>/failed-<pod_id>.json`: a pod whose engine could not start on its GPU.

    Written once with `If-None-Match: *` by that pod, before any claim (a pod claims only after
    its GPU self-test passed), next to its log `failed-<pod_id>.log`; the pod then ends, and the
    run's other queued pods may still claim the run. `diagnostic` is the sanitized GPU report.
    """

    schema_version: SchemaVersion = SCHEMA_VERSION
    run_id: Ulid
    pod_id: PodId
    reason: OpenName = Field(
        description="An open set: `self_test` or `engine_start`; a reader shows an unknown one generically.",
    )
    diagnostic: GpuDiagnostic

    @model_validator(mode="after")
    def _check_pod(self) -> Self:
        if self.diagnostic.pod_id != self.pod_id:
            fail("a failed pod's diagnostic must be its own")
        return self
