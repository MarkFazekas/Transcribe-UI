"""Request and response of Windows' long-path switch, and the long-path state (architecture §3.5)."""

from typing import Literal

from pydantic import Field

from transcribe_ui.api.base import FrozenModel, OkResponse

# Whether this computer can place files at paths longer than MAX_PATH (architecture §3.5 "Long
# paths"): `enabled` (Windows' switch is on and this process uses it), `needs_restart` (the switch
# is on, but this process started before or cannot use it), `disabled` (the switch is off),
# `not_applicable` (not Windows: no such limit).
type LongPathState = Literal["enabled", "needs_restart", "disabled", "not_applicable"]


class EnableLongPathsRequest(FrozenModel):
    """Switch Windows' long paths on for every program (asks for administrator rights; no database)."""

    action: Literal["enable_long_paths"]


class EnableLongPathsResponse(OkResponse):
    """The long-path state after the request."""

    action: Literal["enable_long_paths"] = "enable_long_paths"
    state: LongPathState = Field(
        description="needs_restart once switched on: the app uses long paths after it is restarted.",
    )
    changed: bool = Field(
        description="Whether this request switched long paths on (false: already on, or not Windows).",
    )
