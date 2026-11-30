"""Windows' long paths on the download page (architecture §3.1 "GUI" "Download", §3.5 "Long paths").

Qt-free. A plan whose targets are too long for Windows says, in its `path_too_long` errors'
details, whether long paths are off (`disabled`) or on but not yet used by this app
(`needs_restart`). Only then does the page show a note: with "Enable long paths" while they are
off, which sends `enable_long_paths` (Windows asks for administrator rights), or that the app
needs a restart. The answer of that request is newer than the plan's state, so it wins; its error
(declined, failed) is shown in the note, and the button stays for another try.
"""

from collections.abc import Callable
from dataclasses import dataclass

from transcribe_ui.api.classes import ErrorResponse, Response
from transcribe_ui.gui.download import constants
from transcribe_ui.gui.executor import ExclusiveChannel, Executor
from transcribe_ui.gui.feedback import ErrorView, error_view
from transcribe_ui.i18n.catalog import tr
from transcribe_ui.long_paths.classes import EnableLongPathsRequest, EnableLongPathsResponse
from transcribe_ui.placement.classes import PlacementPlan
from transcribe_ui.placement.constants import ERROR_PATH_TOO_LONG, LONG_PATHS_DETAIL


@dataclass(frozen=True)
class LongPathsData:
    """What the page shows about long paths: a note, and whether "Enable long paths" is offered."""

    # The note next to the plan's errors ("" for none).
    note: str = ""
    # Whether "Enable long paths" is shown (long paths are off).
    can_enable: bool = False
    # Whether the request is on its way (the button is shown disabled).
    enabling: bool = False


class LongPathsSwitch:
    """The page's `enable_long_paths` request and its answer."""

    def __init__(self, executor: Executor, on_change: Callable[[], None]) -> None:
        """Send through `executor`, one request at a time; `on_change` is told when it is sent and answered."""
        self._channel = ExclusiveChannel(executor)
        self._on_change = on_change
        # The long-path state the last answer reported; None before one succeeded.
        self.state: str | None = None
        # The error of the last request (declined, failed), or None.
        self.error: ErrorView | None = None

    def busy(self) -> bool:
        """Return whether the request is on its way."""
        return self._channel.busy(constants.LONG_PATHS_KEY)

    def enable(self) -> None:
        """Ask Windows to switch long paths on (refused while a request is on its way)."""
        if self.busy():
            return
        self.error = None
        request = EnableLongPathsRequest(action="enable_long_paths")
        self._channel.send(constants.LONG_PATHS_KEY, request, self._answered)
        self._on_change()

    def _answered(self, response: Response) -> None:
        if isinstance(response, EnableLongPathsResponse):
            self.state = response.state
        elif isinstance(response, ErrorResponse):
            self.error = error_view(response)
        self._on_change()


def plan_state(plan: PlacementPlan) -> str | None:
    """Return the long-path state the plan's `path_too_long` errors report, or None when it has none."""
    for error in plan.errors:
        if error.code == ERROR_PATH_TOO_LONG:
            state = error.details.get(LONG_PATHS_DETAIL)
            return state if isinstance(state, str) else None
    return None


def long_paths_data(planned: str | None, switch: LongPathsSwitch) -> LongPathsData:
    """Return what the page shows about long paths: from the state the plan shown reports (None: none) and the switch."""
    if planned is None:
        return LongPathsData()
    state = planned if switch.state is None else switch.state
    if state == "needs_restart":
        return LongPathsData(note=tr("Long paths are now enabled in Windows. Restart the app to use them."))
    if state != "disabled":
        return LongPathsData()
    note = tr(
        "Windows allows paths this long only when long paths are enabled. Enabling them needs administrator "
        "rights; restart the app afterwards.",
    )
    if switch.error is not None:
        note = f"{note}\n{switch.error.message}"
    return LongPathsData(note=note, can_enable=True, enabling=switch.busy())
