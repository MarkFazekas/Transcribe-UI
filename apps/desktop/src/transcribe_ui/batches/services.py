"""Handlers of the batch requests that compose a batch: create, delete, start the review (§3.3; edit: `editing.py`).

Every request that changes a batch holds its batch lock (never waited for: `batch_busy`) and
changes it by compare-and-set (`batches/phases.py`). `create_batch` needs no lock: nobody can
know the new id before its transaction commits, and the id is picked inside that transaction.
"""

from typing import cast

from sqlalchemy import CursorResult, delete

from transcribe_ui.api.classes import NeedsConfirmation
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.batches.classes import (
    CreateBatchRequest,
    DeleteBatchRequest,
    StartReviewRequest,
)
from transcribe_ui.batches.composition import compose
from transcribe_ui.batches.confirmations import delete_confirmation, existing_languages_needed
from transcribe_ui.batches.constants import (
    COMPOSING,
    DELETABLE_PHASES,
    REVIEWING,
    START_REVIEW_PHASES,
)
from transcribe_ui.batches.ids import base_batch_id, free_batch_id
from transcribe_ui.batches.item_rows import add_items, batch_payload
from transcribe_ui.batches.phases import load_batch, require_phase, set_item_phases
from transcribe_ui.batches.records import load_detail, stored_items, summary_of
from transcribe_ui.batches.responses import (
    CreateBatchResponse,
    DeleteBatchResponse,
    StartReviewResponse,
)
from transcribe_ui.state.database import compare_and_set_phase
from transcribe_ui.state.models import BatchRow


def create_batch(request: CreateBatchRequest, context: RequestContext) -> CreateBatchResponse | NeedsConfirmation:
    """Store a new batch in `composing` with the selected files; jobs for existing languages need a confirmation."""
    composition = compose(request, context, request.action)
    needed = existing_languages_needed(composition, request)
    if needed is not None:
        return needed
    ports = context.ports
    now = ports.clock.now()
    base = base_batch_id(now, ports.local_zone)
    with ports.state.session() as session:
        batch_id = free_batch_id(session, base)
        row = BatchRow(
            batch_id=batch_id,
            phase=COMPOSING,
            audio_deleted=False,
            hidden=False,
            # The default name (None) unless the request names the batch.
            name=request.name or None,
            created_at=now,
            updated_at=now,
            payload=batch_payload(composition, request),
        )
        session.add(row)
        session.flush()
        add_items(session, batch_id, composition.members, ports.ids)
        detail = load_detail(session, row, now=now)
    return CreateBatchResponse(batch=detail, warnings=composition.warnings)


def delete_batch(request: DeleteBatchRequest, context: RequestContext) -> DeleteBatchResponse | NeedsConfirmation:
    """Delete a batch in `composing` or `reviewing` with its items and jobs (nothing is in the cloud yet).

    Without `confirm` the answer asks first, and nothing is changed.
    """
    state = context.ports.state
    batch_id = request.batch_id
    with state.locks.batch(batch_id), state.session() as session:
        row = load_batch(session, batch_id)
        require_phase(row, DELETABLE_PHASES)
        observed = row.phase
        if not request.confirm:
            return delete_confirmation(request, observed, len(stored_items(session, batch_id)))
        session.expunge(row)
        matches = (BatchRow.batch_id == batch_id, BatchRow.phase == observed)
        statement = delete(BatchRow).where(*matches)
        outcome = cast("CursorResult[tuple[()]]", session.execute(statement))
        # The transaction holds the database's write lock since it began, so the row cannot have changed.
        assert outcome.rowcount == 1, "the batch changed inside its own write transaction"
    return DeleteBatchResponse(batch_id=batch_id)


def start_review(request: StartReviewRequest, context: RequestContext) -> StartReviewResponse:
    """Move a batch from `composing` to `reviewing` (a batch already in `reviewing` stays there)."""
    state = context.ports.state
    batch_id = request.batch_id
    with state.locks.batch(batch_id), state.session() as session:
        row = load_batch(session, batch_id)
        require_phase(row, START_REVIEW_PHASES)
        if row.phase == COMPOSING:
            compare_and_set_phase(session, batch_id, COMPOSING, REVIEWING, now=context.ports.clock.now())
            set_item_phases(session, batch_id, COMPOSING, REVIEWING)
        row = load_batch(session, batch_id)
        now = context.ports.clock.now()
        summary = summary_of(session, row, stored_items(session, batch_id), now=now)
    return StartReviewResponse(batch=summary)
