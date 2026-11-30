"""A run's claim and its releases (1.3, architecture §4): which pod owns a run with several queued pods."""

from typing import Self

from pydantic import AwareDatetime, Field, model_validator

from transcribe_contracts.base import ContractModel, OpenName, PodId, SchemaVersion, ShortText, fail
from transcribe_contracts.classes import RunStatus, Ulid
from transcribe_contracts.constants import SCHEMA_VERSION, UNKNOWN_GPU_NAME


class RunClaim(ContractModel):
    """Claim `runs/<run_id>/claim.json`: the pod that owns the run.

    Created once with `If-None-Match: *` by the first pod of the run that starts, so it can only
    be created, never replaced; only its owner's release (or the run's collection) deletes it.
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


class RunRelease(ContractModel):
    """Release report `runs/<run_id>/released-<pod_id>.json`: a claimant gave the run back before it was ready.

    Written once with `If-None-Match: *`, by the releasing worker or, for a claimant that died,
    by the desktop. `status` is the failed status the claimant would have ended with.
    """

    schema_version: SchemaVersion = SCHEMA_VERSION
    claim: RunClaim
    reason: OpenName = Field(
        description="An open set: `self_test`, `engine_start` or `died`; a reader shows an unknown one generically.",
    )
    status: RunStatus

    @model_validator(mode="after")
    def _check_status(self) -> Self:
        claim = self.claim
        status = self.status
        if not status.failed:
            fail("a release's status must be 'failed'")
        if status.run_id != claim.run_id or status.pod_id != claim.pod_id:
            fail("a release's status must be its claimant's")
        return self
