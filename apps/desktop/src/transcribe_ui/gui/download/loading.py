"""What the download page loads, and the delay of its plan loads (architecture §3.1 "GUI" "Download").

Qt-free. Each answer of a load becomes the page's `Loaded` state; a plan's rows, errors and
summary are built once, when it arrives.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol

from transcribe_ui.api.classes import ErrorResponse, Response
from transcribe_ui.batches.responses import BatchSummary, GetBatchResponse
from transcribe_ui.gui.download.display import PlanView, plan_view
from transcribe_ui.gui.feedback import ErrorView, error_view
from transcribe_ui.i18n.catalog import ntr, tr
from transcribe_ui.placement.classes import (
    FolderLevel,
    ImportCustomPlanResponse,
    PlacementPlan,
    PlanDownloadResponse,
    RunDownloadResponse,
)


class Deferral(Protocol):
    """Calls a function once after `PLAN_DELAY_MS`, unless asked again or cancelled first (a Qt timer; tests fire it)."""

    def call_later(self, callback: Callable[[], None]) -> None:
        """Call `callback` after the delay; a pending call is replaced (its delay starts again)."""
        ...

    def cancel(self) -> None:
        """Drop the pending call, if any."""
        ...


@dataclass(frozen=True)
class Loaded:
    """What the page loaded: the batch, its folder levels and the plan of the current choices."""

    summary: BatchSummary | None = None
    levels: tuple[FolderLevel, ...] = ()
    # The plan of the current choices (or of the imported custom plan); None before one arrived.
    plan: PlacementPlan | None = None
    # How the plan is shown (built once per plan); None without a plan.
    view: PlanView | None = None
    # Whether a plan for the current choices is on its way (the plan shown may be the previous one).
    loading: bool = False
    # The error of the last load, shown on the page with Retry; None after a load that succeeded.
    error: ErrorView | None = None
    # The error is of a batch load: the next batch that loads clears it (a plan's error waits for a plan).
    batch_failed: bool = False


def failure_count(response: Response) -> int:
    """Return how many subtitles a download's answer says it could not place (0 for any other answer)."""
    if not isinstance(response, RunDownloadResponse | ImportCustomPlanResponse) or response.download is None:
        return 0
    return len(response.download.failures)


def failures_note(response: Response, job: str) -> str | None:
    """Return the status bar's note for a download whose answer lists files it could not place (None: it lists none).

    The activity panel's "Finished" would hide them: the note says where they are listed.
    """
    if not failure_count(response):
        return None
    note = tr("Some subtitles of job {job} were not placed; its Download step lists them.")
    return note.format(job=job)


def unplaced_status(response: Response) -> str:
    """Return the activity entry's status for a download that could not place some subtitles ("" when it placed all).

    It stays in the activity panel until dismissed, so a user who was elsewhere still learns it.
    """
    count = failure_count(response)
    if not count:
        return ""
    text = ntr(
        "Finished, {count} subtitle not placed; the job's Download step lists it.",
        "Finished, {count} subtitles not placed; the job's Download step lists them.",
        count,
    )
    return text.format(count=count)


def _after_error(loaded: Loaded, response: ErrorResponse) -> Loaded:
    error = error_view(response)
    if response.action == "get_batch":
        return replace(loaded, error=error, batch_failed=True)
    # The plan of the current choices could not be made: none is shown.
    without_plan = replace(loaded, plan=None, view=None, loading=False)
    return replace(without_plan, error=error, batch_failed=False)


def _batch_loaded(loaded: Loaded, summary: BatchSummary) -> Loaded:
    # A batch that loads clears the error of a failed batch load; a plan's error stays until a plan loads.
    error = None if loaded.batch_failed else loaded.error
    return replace(loaded, summary=summary, error=error, batch_failed=False)


def plan_asked(loaded: Loaded, *, planning: bool) -> Loaded:
    """Return what the page shows once the current choices asked for their plan (`planning`) or make none.

    Choices that make no plan (a choice is missing) drop the error of an earlier choices' plan; the
    error of a batch load stays until a batch loads.
    """
    if planning or loaded.batch_failed:
        return replace(loaded, loading=planning)
    return replace(loaded, loading=False, error=None)


def _planned(summary: BatchSummary, levels: tuple[FolderLevel, ...], plan: PlacementPlan) -> Loaded:
    return Loaded(summary=summary, levels=levels, plan=plan, view=plan_view(plan))


def after_load(loaded: Loaded, response: Response) -> Loaded:
    """Return what the page has loaded once a load answered."""
    if isinstance(response, GetBatchResponse):
        return _batch_loaded(loaded, response.batch.summary)
    if isinstance(response, PlanDownloadResponse):
        return _planned(response.batch, response.folder_levels, response.plan)
    if isinstance(response, ImportCustomPlanResponse):
        return _planned(response.batch, loaded.levels, response.plan)
    if isinstance(response, ErrorResponse):
        return _after_error(loaded, response)
    return loaded
