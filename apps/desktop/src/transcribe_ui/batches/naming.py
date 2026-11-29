"""Renaming a batch (`rename_batch`, architecture §3.3 "Names"); the default name's rule is in `names.py`."""

from transcribe_ui.api.ports import RequestContext
from transcribe_ui.batches.classes import RenameBatchRequest
from transcribe_ui.batches.constants import ALL_PHASES
from transcribe_ui.batches.name_responses import RenameBatchResponse
from transcribe_ui.batches.phases import load_batch, touch_batch
from transcribe_ui.batches.records import stored_items, summary_of


def rename_batch(request: RenameBatchRequest, context: RequestContext) -> RenameBatchResponse:
    """Give a batch a name in any phase (an empty name: its default name back).

    The name has a column of its own and the change is one conditional `UPDATE`, so it takes no
    batch lock: a batch whose upload or download is running can be renamed meanwhile.
    """
    batch_id = request.batch_id
    now = context.ports.clock.now()
    with context.ports.state.session() as session:
        # An empty name stores none: the default name is shown again.
        stored = request.name or None
        touch_batch(session, batch_id, ALL_PHASES, now=now, also_set={"name": stored})
        row = load_batch(session, batch_id)
        summary = summary_of(session, row, stored_items(session, batch_id), now=now)
    return RenameBatchResponse(batch=summary)
