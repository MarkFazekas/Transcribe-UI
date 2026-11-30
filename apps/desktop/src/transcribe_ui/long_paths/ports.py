"""The long-path port: the state of Windows' long-path switch, and switching it on (architecture §3.5).

Injected through `Ports.long_paths`, so the tests fake it; the real one exists only on Windows
(`long_paths/windows.py`). Elsewhere paths have no such limit: `not_applicable`.
"""

import sys
from dataclasses import dataclass
from typing import Literal, Protocol

from transcribe_ui.long_paths.classes import LongPathState

# What switching long paths on did: switched on, the user declined the administrator prompt, failed.
type ElevationOutcome = Literal["enabled", "declined", "failed"]


@dataclass(frozen=True)
class Elevation:
    """The result of running `reg.exe` with administrator rights, and why it failed."""

    outcome: ElevationOutcome
    # Why it failed ("" otherwise): the Windows error number, `reg.exe`'s exit code, or `timeout`.
    reason: str = ""


class LongPathsPort(Protocol):
    """Windows' long-path switch."""

    def state(self) -> LongPathState:
        """Return the long-path state now (the switch is read at every call)."""
        ...

    def enable(self) -> Elevation:
        """Switch long paths on with administrator rights (the user is asked); wait until it is done."""
        ...


def state_of(*, process: bool, switch: bool) -> LongPathState:
    """Return the state on Windows: whether this process can use long paths, and whether the switch is on."""
    if process:
        return "enabled"
    return "needs_restart" if switch else "disabled"


class NoLongPaths:
    """The port where paths have no MAX_PATH limit (not Windows)."""

    def state(self) -> LongPathState:
        """Return `not_applicable`."""
        return "not_applicable"

    def enable(self) -> Elevation:
        """Fail: there is nothing to switch on (never called: the state is not `disabled`)."""
        return Elevation("failed", "not_windows")


def host_long_paths() -> LongPathsPort:
    """Return the port of the running OS."""
    if sys.platform == "win32":
        from transcribe_ui.long_paths.windows import WindowsLongPaths  # noqa: PLC0415 - the module is Windows-only

        return WindowsLongPaths()
    return NoLongPaths()
