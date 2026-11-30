"""Building blocks of the Runpod REST v2 response models (the reaper's lists, the owner's cancel).

Only the fields a reader needs are declared; everything else (including `env`, which can hold
secrets) is ignored and never logged.
"""

from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


class ApiModel(BaseModel):
    """Base of the response models: immutable, unknown fields ignored."""

    model_config = ConfigDict(frozen=True, extra="ignore")


class Pagination(ApiModel):
    """Cursor pagination block of every v2 list response."""

    next_cursor: str | None = Field(default=None, alias="nextCursor")
    has_next_page: bool = Field(alias="hasNextPage")


def _text_or_none(raw: object) -> str | None:
    return raw if isinstance(raw, str) else None


# A field kept only if it is a JSON string; any other value (or none) becomes None.
type LenientText = Annotated[str | None, BeforeValidator(_text_or_none)]
