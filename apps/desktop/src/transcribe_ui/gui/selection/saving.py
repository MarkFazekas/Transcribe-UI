"""Creating the job, or saving an edited job's selection (architecture §3.3).

Qt-free. `create_batch` (or `edit_batch` for a job reopened with "Edit selection") goes out one
at a time. When a selected file already has a subtitle in a target language, the backend asks
first (`existing_languages`); Confirm re-sends the same request with the confirmation's
`set_to`. An error opens the window's error dialog; a saved job emits `batches_changed`, goes
on to its check (`start_review`) and opens there, step 2, which checks the files (requirements
Q39; Q38 for an edited job, which the edit moved back to step 1). A `start_review` that fails
opens the job at step 1 and shows its error (Retry sends it again). An answer about a job the
page no longer shows (the user started a new job, or edits another one) only emits
`batches_changed`; a save answered after that does not start the check, so that job stays at
step 1. An edited job's save waits for the job's check the user left (`AfterRelease`), which
still holds the job's lock until it answers; leaving the selection meanwhile (a new job, another
folder or job) drops that save, which was never sent, so the page is free at once.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Protocol

from pydantic import ValidationError

from transcribe_ui.api.classes import ErrorResponse, NeedsConfirmation, Response
from transcribe_ui.batches.classes import CreateBatchRequest, EditBatchRequest, ItemLanguages, StartReviewRequest
from transcribe_ui.batches.responses import (
    BatchDetail,
    BatchStage,
    CreateBatchResponse,
    EditBatchResponse,
    StartReviewResponse,
)
from transcribe_ui.discovery.classes import SelectionOperation
from transcribe_ui.gui.constants import BATCHES_CHANGED_SIGNAL
from transcribe_ui.gui.executor import ExclusiveChannel, Executor
from transcribe_ui.gui.feedback import (
    ConfirmationView,
    ErrorView,
    confirmation_mismatch,
    confirmation_view,
    confirmed_request,
    error_view,
)
from transcribe_ui.gui.selection.constants import CHECK_STEP, FILES_STEP, OPEN_STEP_SIGNAL, SAVE_KEY
from transcribe_ui.gui.selection.tree import Scanned

logger = logging.getLogger(__name__)

# A request that saves a job's selection.
type SaveRequest = CreateBatchRequest | EditBatchRequest
# A request the page sends: a save, or the start of the saved job's check.
type SentRequest = SaveRequest | StartReviewRequest
# Runs the callback once nothing of the check (step 2) runs for the job any more (its batch lock is free).
type AfterRelease = Callable[[str, Callable[[], None]], None]


def at_once(_batch_id: str, then: Callable[[], None]) -> None:
    """Run `then` now: the `AfterRelease` of a window without the check page (and of tests)."""
    then()


class SelectionOutlet(Protocol):
    """What the New job page tells the window: a bus signal, a confirmation to ask, an error to show."""

    def emit(self, signal_name: str, *arguments: object) -> None:
        """Emit the bus signal `signal_name` (`gui/signals.py`) with `arguments`."""

    def confirm(self, view: ConfirmationView, on_confirm: Callable[[], None]) -> None:
        """Ask the confirmation; Confirm calls `on_confirm`."""

    def show_error(self, view: ErrorView, retry: Callable[[], object] | None) -> None:
        """Show an error of an action; `retry` re-sends it (the `app_busy` fix)."""


@dataclass(frozen=True)
class SaveHooks:
    """What the page does after a save of what it shows, after leaving a job's edit, and when the save's state changed."""

    on_saved: Callable[[], None]
    on_leave: Callable[[], None]
    changed: Callable[[], None]


@dataclass(frozen=True)
class EditTarget:
    """The job whose selection the page edits, and its name (requirements T15)."""

    batch_id: str
    stage: BatchStage
    name: str = ""


@dataclass(frozen=True)
class Draft:
    """What a save sends: the scan on screen, the operations, the target languages and the modes."""

    scanned: Scanned
    operations: tuple[SelectionOperation, ...]
    languages: tuple[str, ...]
    item_languages: tuple[ItemLanguages, ...]
    # Every file transcribed carefully, and the selected single files that are.
    careful: bool = False
    careful_paths: tuple[str, ...] = ()


def save_request(draft: Draft, editing: EditTarget | None) -> SaveRequest:
    """Return `create_batch` for a new job, else `edit_batch` of the edited one.

    Raises:
        ValidationError: Without an operation or a language (the page offers no save then).
    """
    shared = {
        "scan": draft.scanned.spec,
        "scan_id": draft.scanned.index.tree.scan_id,
        "operations": draft.operations,
        "languages": draft.languages,
        "item_languages": draft.item_languages,
        "careful": draft.careful,
        "careful_paths": draft.careful_paths,
    }
    if editing is None:
        return CreateBatchRequest.model_validate({"action": "create_batch", **shared})
    return EditBatchRequest.model_validate({"action": "edit_batch", "batch_id": editing.batch_id, **shared})


class SaveCommands:
    """Sends `create_batch` or `edit_batch`, one at a time, through the backend's confirmation."""

    def __init__(
        self,
        executor: Executor,
        outlet: SelectionOutlet,
        hooks: SaveHooks,
        after_release: AfterRelease = at_once,
    ) -> None:
        """Send through `executor`; signals, questions and errors go to `outlet`.

        An `edit_batch` goes out once `after_release` says the job's check let go of it.
        """
        self._channel = ExclusiveChannel(executor)
        self._outlet = outlet
        self._hooks = hooks
        self._after_release = after_release
        # The job being edited; None for a new job.
        self.editing: EditTarget | None = None
        # Counts the times the page left what it showed: a save sent before no longer counts.
        self._generation = 0
        # An `edit_batch` waits for the job's check to let go of the job.
        self._held_back = False

    def leave(self, *, selection_dropped: bool = True) -> None:
        """Stop editing a job: a load of it still on its way is dropped.

        When the page also drops its selection (`selection_dropped`), a save sent before and
        answered later no longer changes the page.
        """
        self.editing = None
        if selection_dropped:
            self._generation += 1
            # A save still waiting for the job's check was never sent: it goes with the selection.
            self._held_back = False
        self._hooks.on_leave()

    def busy(self) -> bool:
        """Return whether a save, or the start of its check, is in flight (or waits for the job's check)."""
        return self._held_back or self._channel.busy(SAVE_KEY)

    def send(self, request: SaveRequest) -> None:
        """Send the save (refused while one is in flight: a double click).

        An edited job's save waits until its check (left running when the user went back) has
        answered: the check holds the job, and the backend would refuse the edit (`batch_busy`).
        """
        if self.busy():
            return
        generation = self._generation
        if isinstance(request, CreateBatchRequest):
            self._send(request, generation)
        else:
            self._held_back = True
            send = partial(self._send, request, generation, held=True)
            self._after_release(request.batch_id, send)
        self._hooks.changed()

    def _send(self, request: SentRequest, generation: int, *, held: bool = False) -> None:
        """Send the save for the page as it was at `generation` (a retry keeps the first send's).

        `held`: the save waited for the job's check; dropped if the page dropped its selection meanwhile.
        """
        if held and generation != self._generation:
            return
        self._held_back = False
        answered = partial(self._answered, request, generation)
        self._channel.send(SAVE_KEY, request, answered)

    def _current(self, request: SentRequest, generation: int) -> bool:
        """Return whether the page still shows what `request` saves (the same edited job, or the same new job)."""
        edited = request.batch_id if isinstance(request, EditBatchRequest) else None
        shown = None if self.editing is None else self.editing.batch_id
        return generation == self._generation and edited == shown

    def _answered(self, request: SentRequest, generation: int, response: Response) -> None:
        """Handle an answer; only the saves ask a confirmation (`start_review` never does)."""
        current = self._current(request, generation)
        outlet = self._outlet
        if isinstance(response, ErrorResponse):
            retry = partial(self._send, request, generation)
            _failed(outlet, (request, response), retry, current=current)
        elif isinstance(response, NeedsConfirmation):
            self._ask(request, (response, generation), current=current)
        elif isinstance(response, CreateBatchResponse | EditBatchResponse):
            self._saved(response.batch, current=current)
        elif isinstance(response, StartReviewResponse):
            _review_started(outlet, response.batch.batch_id, current=current)
        self._hooks.changed()

    def _ask(self, request: SentRequest, asked: tuple[NeedsConfirmation, int], *, current: bool) -> None:
        """Ask a save's confirmation (`asked`: the question and the page's generation) while the page shows it.

        `start_review` never asks one (the backend has no confirmation for it), so nothing is asked then.
        """
        question, generation = asked
        if current and isinstance(request, CreateBatchRequest | EditBatchRequest):
            confirmed = partial(self._confirmed, request, question, generation)
            self._outlet.confirm(confirmation_view(question), confirmed)

    def _confirmed(self, request: SaveRequest, asked: NeedsConfirmation, generation: int) -> None:
        try:
            confirmed = confirmed_request(request, asked)
        except ValidationError:
            logger.exception("The confirmation of %s does not fit the request", request.action)
            self._outlet.show_error(confirmation_mismatch(request), None)
            return
        if isinstance(confirmed, CreateBatchRequest | EditBatchRequest):
            self._send(confirmed, generation)

    def _saved(self, detail: BatchDetail, *, current: bool) -> None:
        """Tell the pages; when the page still shows this job, start a new one and move the job on to its check."""
        batch_id = detail.summary.batch_id
        if current:
            self.editing = None
            self._hooks.on_saved()
        self._outlet.emit(BATCHES_CHANGED_SIGNAL, (batch_id,))
        if current:
            # One at a time with the saves (the key is free once the save answered).
            self._send(StartReviewRequest(action="start_review", batch_id=batch_id), self._generation)


def _review_started(outlet: SelectionOutlet, batch_id: str, *, current: bool) -> None:
    """Tell the pages; open the job's check unless the user left the new job meanwhile."""
    outlet.emit(BATCHES_CHANGED_SIGNAL, (batch_id,))
    if current:
        outlet.emit(OPEN_STEP_SIGNAL, batch_id, CHECK_STEP)


def _failed(
    outlet: SelectionOutlet,
    answered: tuple[SentRequest, ErrorResponse],
    retry: Callable[[], None],
    *,
    current: bool,
) -> None:
    """Show the error (`retry` sends the request again); a saved job whose check did not start opens at step 1.

    The page started a new job after the save, so without this the user would be left on an
    empty New job page; a user who left it meanwhile stays where they are.
    """
    request, response = answered
    if isinstance(request, StartReviewRequest) and current:
        outlet.emit(OPEN_STEP_SIGNAL, request.batch_id, FILES_STEP)
    outlet.show_error(error_view(response), retry)
