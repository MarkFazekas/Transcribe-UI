"""Request and response models of the cloud setup and of the Runpod key's access (architecture §3.6-3.7)."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, NonNegativeInt, PositiveInt

from transcribe_ui.api.base import FrozenModel
from transcribe_ui.credentials.classes import CredentialName, SecretModel, Token

# What a Runpod key may do: everything the app needs, only read (watch-only mode), or some scopes miss.
type KeyAccess = Literal["full", "read_only", "limited"]
# A cloud object the setup maintains by its fixed name.
type CloudObjectKind = Literal["global_volume", "secret", "template"]
# What `setup_cloud` did with an object.
type SetupOutcome = Literal["created", "updated", "unchanged"]
# How an object compares with what the app needs: fine, absent, different, or there several times.
type CloudObjectState = Literal["ok", "missing", "outdated", "duplicated"]
# Where a GPU's speed factor comes from: the app's own runs, the article of Runpod, or derived from similar GPUs.
type SpeedSource = Literal["measured", "article", "derived"]


class GpuCandidate(FrozenModel):
    """A GPU type a launch may request on Secure Cloud (plans/secure-gpus.md §2; the figures of `docs/gpus.md`)."""

    # The Runpod catalog id (`gpu.id` of the create body).
    gpu_type_id: str
    # The name the app shows (an id such as `NVIDIA RTX A5000` is not a display name).
    name: str
    vram_gb: PositiveInt
    # The speed relative to the RTX A5000 (1 is as fast; a decimal, so the cost question compares exactly).
    speed_factor: Annotated[Decimal, Field(gt=0)]
    speed_source: SpeedSource
    # The Secure price per hour (USD) used when the catalog does not list the type or cannot be read.
    fallback_price_usd: Annotated[Decimal, Field(ge=0)]

    @classmethod
    def of_row(cls, row: tuple[str, str, int, str, SpeedSource, str]) -> "GpuCandidate":
        """Return the candidate of a table row: type id, name, memory (GB), speed factor, its source, fallback price."""
        return cls(
            gpu_type_id=row[0],
            name=row[1],
            vram_gb=row[2],
            speed_factor=Decimal(row[3]),
            speed_source=row[4],
            fallback_price_usd=Decimal(row[5]),
        )


# Requests


class SetupCloudRequest(FrozenModel):
    """Create or update, by their fixed names, the Runpod objects the worker needs.

    The R2 secrets, the Global Volume and the worker template. Duplicate secrets and templates
    are deleted (one is kept: the exact-name, oldest secret; a stable pick of the templates that
    prefers an up-to-date one); Global Volumes are never deleted, so duplicates stop the request
    with `cloud_volume_duplicated`. Idempotent: run it again after an interruption or a
    credential rotation.
    """

    action: Literal["setup_cloud"]


class CloudSetupStatusRequest(FrozenModel):
    """Report which Runpod objects of the setup are missing, outdated or duplicated; changes nothing."""

    action: Literal["cloud_setup_status"]


class CheckRunpodKeyRequest(SecretModel):
    """Probe what the Runpod API key may do (`access`); changes nothing.

    The key given here is probed instead of the stored one, and is not stored (a key typed into
    a form, before it is saved); left out: the stored one. A "Read Only" key (`read_only`) lets
    this computer watch the cloud, but not start or stop a run, set up the cloud or delete the
    backup volume.
    """

    action: Literal["check_runpod_key"]
    runpod_api_key: Token | None = Field(default=None, description="Runpod API key to probe instead of the stored one.")

    def given(self) -> dict[CredentialName, str]:
        """Return the key the request gives, by credential name (empty: probe the stored one)."""
        if self.runpod_api_key is None:
            return {}
        return {"runpod_api_key": self.runpod_api_key.get_secret_value()}


class DeleteBackupVolumeRequest(FrozenModel):
    """Delete the Global Volume of the worker's result backups (every one with the app's name); needs confirming.

    The backups on it are lost for good; the next start of transcription needs the cloud setup
    again, which creates a new, empty volume. `confirm_volume_ids` must name exactly the volumes
    found now (the ids the question listed); otherwise the answer asks again with the new list,
    so no volume is deleted that the user was not shown. Refused while a run of this computer has
    not ended or Runpod lists a live pod or an active queued pod of the app
    (`cloud_volume_in_use`), for a read-only key (`runpod_key_read_only`) and for a key without
    `volumes:write`. Without a volume the answer lists none and nothing is asked.
    """

    action: Literal["delete_backup_volume"]
    confirm_volume_ids: tuple[str, ...] | None = Field(
        default=None,
        description="The ids the question listed (its `set_to`); without them, or with others, the answer asks first.",
    )


# Responses


class CloudObjectOutcome(FrozenModel):
    """What `setup_cloud` did with one object."""

    kind: CloudObjectKind
    name: str
    # The id Runpod gave the object kept.
    object_id: str
    outcome: SetupOutcome
    duplicates_removed: NonNegativeInt = 0


class SetupCloudResponse(FrozenModel):
    """Every object of the setup, in setup order (volume, secrets, template)."""

    status: Literal["ok"] = "ok"
    action: Literal["setup_cloud"] = "setup_cloud"
    cloud_objects: tuple[CloudObjectOutcome, ...]


class CloudObjectStatus(FrozenModel):
    """One object of the setup as found on Runpod."""

    kind: CloudObjectKind
    name: str
    state: CloudObjectState
    # Id of the object `launch_worker` would use (for duplicates: the one the setup keeps; none
    # for volumes, which the user resolves); None when missing.
    object_id: str | None = None
    # Fields that differ from what the app needs (names only, never values).
    outdated_fields: tuple[str, ...] = ()


class CloudSetupStatusResponse(FrozenModel):
    """Whether `launch_worker` can use the cloud setup as it is."""

    status: Literal["ok"] = "ok"
    action: Literal["cloud_setup_status"] = "cloud_setup_status"
    # True when every object is `ok`.
    ready: bool
    # The worker image the app needs the template to pin.
    worker_image: str
    cloud_objects: tuple[CloudObjectStatus, ...]


class CheckRunpodKeyResponse(FrozenModel):
    """What the Runpod API key may do."""

    status: Literal["ok"] = "ok"
    action: Literal["check_runpod_key"] = "check_runpod_key"
    access: KeyAccess
    # The required scopes the key lacks, in `REQUIRED_SCOPES` order (empty for `full`).
    missing_scopes: tuple[str, ...] = ()


class DeleteBackupVolumeResponse(FrozenModel):
    """The backup volume was deleted (every Global Volume with the app's name)."""

    status: Literal["ok"] = "ok"
    action: Literal["delete_backup_volume"] = "delete_backup_volume"
    name: str
    # The ids of the volumes deleted (gone already counts); empty: there was none.
    deleted_volume_ids: tuple[str, ...]
