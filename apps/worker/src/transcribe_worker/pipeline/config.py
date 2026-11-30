"""Worker configuration read from the environment (the values are never logged)."""

from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, PositiveFloat, PositiveInt, SecretStr, StringConstraints

from transcribe_contracts.constants import ULID_PATTERN
from transcribe_contracts.ids import new_ulid
from transcribe_worker.engine.sanitize import hidden_values
from transcribe_worker.entry.config import EntryConfig
from transcribe_worker.entry.constants import DEFAULT_API_BASE_URL, TRUE_VALUES
from transcribe_worker.pipeline import constants


class R2Settings(BaseModel):
    """Connection to the R2 bucket; secrets stay out of `repr` and logs."""

    model_config = ConfigDict(frozen=True)

    endpoint_url: HttpUrl
    bucket: Annotated[str, StringConstraints(min_length=1)]
    access_key_id: SecretStr
    secret_access_key: SecretStr


class WorkerConfig(BaseModel):
    """Settings of one worker run; the secrets stay out of `repr` and of every dump."""

    model_config = ConfigDict(frozen=True)

    run_id: Annotated[str, StringConstraints(pattern=ULID_PATTERN)]
    pod_id: Annotated[str, StringConstraints(min_length=1)]
    max_runtime_s: PositiveInt
    r2: R2Settings
    backup_dir: Path
    work_dir: Path
    audio_cache_gb: PositiveFloat
    engine_factory: str = Field(description="'module:callable' that builds the Transcriber.")
    job_timeout_min_s: PositiveFloat = Field(
        default=constants.JOB_TIMEOUT_MIN_S,
        description="Shortest per-job timeout (not read from the environment; tests lower it).",
    )
    handoff: bool = Field(default=False, description="A multi-queue run (`TRANSCRIBE_HANDOFF`).")
    redacted_values: tuple[SecretStr, ...] = Field(
        default=(),
        repr=False,
        exclude=True,
        description="The secret values a GPU diagnostic must not show (R2 credentials, the Runpod key).",
    )
    runpod_api_key: SecretStr | None = Field(
        default=None,
        repr=False,
        exclude=True,
        description="The pod-scoped Runpod key (`RUNPOD_API_KEY`), for the owner's cancel of the other queued pods.",
    )
    runpod_api_base_url: str = DEFAULT_API_BASE_URL
    competitor_cancel_budget_s: PositiveFloat = Field(
        default=constants.COMPETITOR_CANCEL_BUDGET_S,
        description="Budget of the owner's cancel (not read from the environment; tests lower it).",
    )

    @classmethod
    def from_env(cls, env: Mapping[str, str], now: datetime) -> Self:
        """Read the configuration.

        Raises:
            pydantic.ValidationError: A required value is missing or invalid (the message
                names the field, never its value).
            KeyError: The engine name is unknown.
        """
        entry = EntryConfig.from_env(env)
        r2 = R2Settings.model_validate(
            {
                "endpoint_url": env.get(constants.ENV_R2_ENDPOINT_URL),
                "bucket": env.get(constants.ENV_R2_BUCKET),
                "access_key_id": env.get(constants.ENV_R2_ACCESS_KEY_ID),
                "secret_access_key": env.get(constants.ENV_R2_SECRET_ACCESS_KEY),
            },
        )
        secrets = (r2.access_key_id.get_secret_value(), r2.secret_access_key.get_secret_value(), entry.api_key)
        return cls(
            run_id=env.get(constants.ENV_RUN_ID) or new_ulid(now),
            pod_id=entry.pod_id or constants.LOCAL_POD_ID,
            max_runtime_s=entry.max_runtime_s,
            r2=r2,
            handoff=env.get(constants.ENV_HANDOFF, "").strip().lower() in TRUE_VALUES,
            redacted_values=tuple(SecretStr(secret) for secret in hidden_values(secrets)),
            runpod_api_key=None if entry.api_key is None else SecretStr(entry.api_key),
            runpod_api_base_url=entry.api_base_url,
            backup_dir=Path(env.get(constants.ENV_BACKUP_DIR) or constants.DEFAULT_BACKUP_DIR),
            work_dir=Path(env.get(constants.ENV_WORK_DIR) or constants.DEFAULT_WORK_DIR),
            audio_cache_gb=env.get(constants.ENV_AUDIO_CACHE_GB) or constants.DEFAULT_AUDIO_CACHE_GB,
            engine_factory=constants.ENGINE_FACTORIES[env.get(constants.ENV_ENGINE) or constants.DEFAULT_ENGINE],
        )

    @property
    def audio_cache_bytes(self) -> int:
        """Return the audio cache limit in bytes."""
        return int(self.audio_cache_gb * constants.BYTES_PER_GB)
