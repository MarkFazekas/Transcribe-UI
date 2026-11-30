"""Domain errors of switching Windows' long paths on; the backend turns them into error responses (§6)."""

from transcribe_ui.api.errors import DomainError
from transcribe_ui.long_paths.constants import ERROR_LONG_PATHS_DECLINED, ERROR_LONG_PATHS_FAILED


class LongPathsDeclinedError(DomainError):
    """The user declined the administrator prompt; nothing was changed."""

    def __init__(self) -> None:
        """Use the fixed code and message."""
        super().__init__(
            ERROR_LONG_PATHS_DECLINED,
            "Long paths were not enabled: the administrator prompt was declined.",
        )


class LongPathsFailedError(DomainError):
    """Long paths could not be switched on."""

    def __init__(self, reason: str) -> None:
        """Name why (a Windows error number, `reg.exe`'s exit code, `timeout`, `not_set`)."""
        super().__init__(ERROR_LONG_PATHS_FAILED, "Long paths could not be enabled.", {"reason": reason})
