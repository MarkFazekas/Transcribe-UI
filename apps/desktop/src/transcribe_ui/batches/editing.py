"""The handler of `edit_batch`: a new selection for a batch whose upload has not started (§3.3, requirements Q38)."""

from typing import TYPE_CHECKING

from transcribe_ui.api.classes import NeedsConfirmation
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.batches.classes import EditBatchRequest
from transcribe_ui.batches.composition import Composition, compose
from transcribe_ui.batches.confirmations import existing_languages_needed
from transcribe_ui.batches.constants import COMPOSING, EDITABLE_PHASES, REVIEWING
from transcribe_ui.batches.item_rows import batch_payload
from transcribe_ui.batches.kept_items import replace_items
from transcribe_ui.batches.phases import load_batch, require_phase
from transcribe_ui.batches.records import load_detail
from transcribe_ui.batches.responses import BatchDetail, EditBatchResponse
from transcribe_ui.state.database import compare_and_set_phase

if TYPE_CHECKING:
    from transcribe_ui.state.models import BatchPhase


def _store(request: EditBatchRequest, context: RequestContext, composition: Composition) -> BatchDetail:
    """Store the edited selection in one transaction, the batch moving (back) to `composing` by compare-and-set.

    Raises:
        WrongPhaseError: If the batch left `composing` and `reviewing` (defence in depth; nothing is changed).
    """
    ports = context.ports
    batch_id = request.batch_id
    with ports.state.session() as session:
        row = load_batch(session, batch_id)
        require_phase(row, EDITABLE_PHASES)
        observed: BatchPhase = REVIEWING if row.phase == REVIEWING else COMPOSING
        selection = {"payload": batch_payload(composition, request)}
        now = ports.clock.now()
        compare_and_set_phase(session, batch_id, observed, COMPOSING, now=now, also_set=selection)
        replace_items(session, batch_id, composition, (ports.ids, ports.path_rules))
        return load_detail(session, load_batch(session, batch_id), now=now)


def edit_batch(request: EditBatchRequest, context: RequestContext) -> EditBatchResponse | NeedsConfirmation:
    """Replace the selection of a batch in `composing` or `reviewing`; the batch is (back) in `composing`.

    The items of files still selected keep their ids, probes and choices (`batches/kept_items.py`),
    so the next review keeps what the user decided. The batch lock, held from the first phase
    check to the write, is what protects the edit: every request that moves the batch on (the
    review, the upload) holds the same lock, so they get `batch_busy` instead of racing it, and
    the writer lock keeps other processes out. The scan runs outside any transaction; the write
    transaction checks the phase again (`wrong_phase`, nothing changed) and moves it by
    compare-and-set only as defence in depth: its conflict branch cannot fire under the lock.
    """
    state = context.ports.state
    batch_id = request.batch_id
    with state.locks.batch(batch_id):
        with state.session() as session:
            require_phase(load_batch(session, batch_id), EDITABLE_PHASES)
        composition = compose(request, context, request.action)
        needed = existing_languages_needed(composition, request)
        if needed is not None:
            return needed
        detail = _store(request, context, composition)
    return EditBatchResponse(batch=detail, warnings=composition.warnings)
