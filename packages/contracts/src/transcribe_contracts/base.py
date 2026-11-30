"""The base of the contract models: the model class, the schema version check and shared field types.

See `transcribe_contracts.classes` for the compatibility rule every model follows.
"""

import re
from typing import Annotated, NoReturn

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

from transcribe_contracts.constants import (
    DIAGNOSTIC_NAME_MAX,
    OPEN_NAME_PATTERN,
    POD_ID_PATTERN,
    SCHEMA_MAJOR,
    SCHEMA_VERSION_PATTERN,
)


def fail(message: str) -> NoReturn:
    """Raise the ValueError a model validator reports as a validation error.

    Raises:
        ValueError: Always, with the message.
    """
    raise ValueError(message)


def schema_major(version: str) -> int:
    """Return the major part of a schema version string.

    Raises:
        ValueError: If the string is not '<major>.<minor>'.
    """
    match = re.fullmatch(SCHEMA_VERSION_PATTERN, version)
    if match is None:
        fail(f"schema version {version!r} is not '<major>.<minor>'")
    return int(match.group(1))


def _check_schema_version(version: str) -> str:
    if schema_major(version) != SCHEMA_MAJOR:
        fail(f"schema version {version!r} is not supported (supported major: {SCHEMA_MAJOR})")
    return version


type SchemaVersion = Annotated[str, AfterValidator(_check_schema_version)]
# A Runpod pod id in a claim or a failed pod's report: letters and digits only.
type PodId = Annotated[str, StringConstraints(pattern=POD_ID_PATTERN)]
# A short bounded text of a claim or a diagnostic (a GPU name, a version, a function name).
type ShortText = Annotated[str, StringConstraints(min_length=1, max_length=DIAGNOSTIC_NAME_MAX)]
# An open set of lower-case names (`OPEN_NAME_PATTERN`): failure reasons and diagnostic stages.
type OpenName = Annotated[str, StringConstraints(pattern=OPEN_NAME_PATTERN)]


class ContractModel(BaseModel):
    """Base of every contract model: immutable, unknown fields ignored (see `classes`)."""

    model_config = ConfigDict(frozen=True, extra="ignore")
