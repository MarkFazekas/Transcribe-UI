"""Handler of the `enable_long_paths` request (architecture §3.5 "Long paths"); needs no database."""

from transcribe_ui.api.ports import RequestContext
from transcribe_ui.long_paths.classes import EnableLongPathsRequest, EnableLongPathsResponse
from transcribe_ui.long_paths.constants import REASON_NOT_SET
from transcribe_ui.long_paths.errors import LongPathsDeclinedError, LongPathsFailedError


def enable_long_paths(_request: EnableLongPathsRequest, context: RequestContext) -> EnableLongPathsResponse:
    """Switch Windows' long paths on when they are off (the user is asked for administrator rights).

    In any other state nothing is done and the state is returned as it is.

    Raises:
        LongPathsDeclinedError: The user declined the administrator prompt.
        LongPathsFailedError: The switch could not be set, or it is still off afterwards.
    """
    port = context.ports.long_paths
    state = port.state()
    if state != "disabled":
        return EnableLongPathsResponse(state=state, changed=False)
    elevation = port.enable()
    if elevation.outcome == "declined":
        raise LongPathsDeclinedError
    if elevation.outcome == "failed":
        raise LongPathsFailedError(elevation.reason)
    state = port.state()
    if state == "disabled":
        raise LongPathsFailedError(REASON_NOT_SET)
    return EnableLongPathsResponse(state=state, changed=True)
