"""Handlers of the batch requests that read or hide batches: list, get, hide (§3.3)."""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from typing import cast

from sqlalchemy import ColumnElement, Select, case, func, select
from sqlalchemy.orm import Session

from transcribe_ui.api.ports import RequestContext
from transcribe_ui.batches.actions import (
    NO_JOBS,
    ItemCounts,
    JobKey,
    copying_sources,
    placed_job_ids,
    retried_jobs,
    stored_name,
)
from transcribe_ui.batches.classes import GetBatchRequest, ListBatchesRequest, SetBatchHiddenRequest
from transcribe_ui.batches.constants import (
    ALL_PHASES,
    FINISHED_PHASES,
    ITEM_REVIEW_PHASES,
    LABEL_SUBTITLES_READY,
    RESULT_PHASES,
)
from transcribe_ui.batches.phases import load_batch, require_phase, touch_batch
from transcribe_ui.batches.records import batch_summary, load_detail, stored_items, summary_of
from transcribe_ui.batches.responses import (
    BatchSummary,
    GetBatchResponse,
    ListBatchesResponse,
    SetBatchHiddenResponse,
)
from transcribe_ui.batches.run_scope import RunScope, run_scope
from transcribe_ui.state.models import BatchRow, ItemRow, JobRow, PlacementRow
from transcribe_ui.upload.constants import ITEM_IN_REVIEW, ITEM_REVIEWED

# The conditions that pick the listed batches (none: every batch).
type Listing = Sequence[ColumnElement[bool]]
# Per listed batch: its id, item count, items not `reviewed`, items in review and items unresolved.
type CountsQuery = Select[str, int, int, int, int]


def _counts_query(listed: Listing) -> CountsQuery:
    """Return the grouped query of the listed batches' item counts: all, not `reviewed`, in review, unresolved."""
    phase = ItemRow.phase
    waiting = case((phase != ITEM_REVIEWED, 1), else_=0)
    reviewing = case((phase.in_(ITEM_REVIEW_PHASES), 1), else_=0)
    unresolved = case((phase == ITEM_IN_REVIEW, 1), else_=0)
    sums = [func.sum(counted) for counted in (waiting, reviewing, unresolved)]
    columns = select(ItemRow.batch_id, func.count(), *sums)
    joined = columns.join(BatchRow).where(*listed)
    return cast("CountsQuery", joined.group_by(ItemRow.batch_id))


def _item_counts(session: Session, listed: Listing) -> dict[str, ItemCounts]:
    """Return the item counts of the listed batches, one grouped query."""
    counts = {}
    query = _counts_query(listed)
    for batch_id, total, not_reviewed, in_review, unresolved in session.execute(query):
        counts[batch_id] = ItemCounts(total, not_reviewed, in_review, unresolved)
    return counts


def _placed(session: Session, listed: Listing) -> frozenset[int]:
    """Return the listed jobs with a placement outcome; only batches with results can have placed subtitles."""
    phases = BatchRow.phase.in_(RESULT_PHASES)
    with_results = select(BatchRow.batch_id).where(*listed, phases)
    return placed_job_ids(session, PlacementRow.batch_id.in_(with_results))


def _job_keys(session: Session, listed: Listing) -> defaultdict[str, list[JobKey]]:
    jobs: defaultdict[str, list[JobKey]] = defaultdict(list)
    placed = _placed(session, listed)
    retried = retried_jobs(session)
    keyed = (JobRow.item_id, JobRow.language, JobRow.kind, JobRow.status, JobRow.payload)
    columns = select(JobRow.batch_id, JobRow.job_id, *keyed)
    for job in session.execute(columns.join(BatchRow).where(*listed)):
        batch_retried = retried.get(job.batch_id, NO_JOBS)
        jobs[job.batch_id].append(JobKey.of_row(job, placed, batch_retried))
    return jobs


def list_batches(request: ListBatchesRequest, context: RequestContext) -> ListBatchesResponse:
    """Return the batches, newest first; hidden ones only when asked."""
    newest_first = (BatchRow.created_at.desc(), BatchRow.batch_id.desc())
    listed = [] if request.include_hidden else [BatchRow.hidden.is_(False)]
    query = select(BatchRow).where(*listed).order_by(*newest_first)
    with context.ports.state.session() as session:
        rows = list(session.scalars(query))
        counts = _item_counts(session, listed)
        jobs = _job_keys(session, listed)
        copying = copying_sources(session)
        scope = run_scope(session, context.ports.clock.now())
    summaries = [_summary(row, counts, jobs, (copying, scope)) for row in rows]
    return ListBatchesResponse(batches=tuple(summaries))


def _summary(
    row: BatchRow,
    counts: Mapping[str, ItemCounts],
    jobs: Mapping[str, list[JobKey]],
    shared: tuple[frozenset[str], RunScope],
) -> BatchSummary:
    """Return one listed batch's summary; `shared` is what every summary reads: the copying sources and the run scope."""
    batch_id = row.batch_id
    copying, scope = shared
    item_counts = counts.get(batch_id, ItemCounts())
    batch_jobs = jobs.get(batch_id, [])
    return batch_summary(row, item_counts, batch_jobs, copying=batch_id in copying, scope=scope)


def downloadable_batches(session: Session, batch_ids: Collection[str]) -> dict[str, BatchSummary]:
    """Return the summaries of the batches among `batch_ids` whose subtitles can be downloaded now.

    A batch qualifies when its summary allows `plan_download` and shows `subtitles_ready`
    (results in that no download placed yet), by the same rules as the batch list; the run
    scope plays no part in either, so none is read. Unknown ids are left out.
    """
    if not batch_ids:
        return {}
    listed = [BatchRow.batch_id.in_(batch_ids)]
    query = select(BatchRow).where(*listed)
    rows = list(session.scalars(query))
    counts = _item_counts(session, listed)
    jobs = _job_keys(session, listed)
    shared = (copying_sources(session), RunScope())
    summaries = [_summary(row, counts, jobs, shared) for row in rows]
    return {summary.batch_id: summary for summary in summaries if _downloadable(summary)}


def batch_names(session: Session, batch_ids: Collection[str]) -> dict[str, str]:
    """Return batch id -> the name it is shown with (`BatchSummary.name`), of those batches this database has (one query)."""
    if not batch_ids:
        return {}
    query = select(BatchRow).where(BatchRow.batch_id.in_(batch_ids))
    rows = session.scalars(query)
    return {row.batch_id: stored_name(row) for row in rows}


def _downloadable(summary: BatchSummary) -> bool:
    return "plan_download" in summary.actions and LABEL_SUBTITLES_READY in summary.labels


def get_batch(request: GetBatchRequest, context: RequestContext) -> GetBatchResponse:
    """Return one batch with its items and jobs."""
    with context.ports.state.session() as session:
        now = context.ports.clock.now()
        detail = load_detail(session, load_batch(session, request.batch_id), now=now)
    return GetBatchResponse(batch=detail)


def _hide_phases(row: BatchRow) -> frozenset[str]:
    """Return the phases a batch can be hidden in: finished, or any once another computer removed it from the cloud."""
    return FINISHED_PHASES | {row.phase} if row.removed_from_cloud else FINISHED_PHASES


def set_batch_hidden(request: SetBatchHiddenRequest, context: RequestContext) -> SetBatchHiddenResponse:
    """Hide a finished (`downloaded` or `cleaned`) batch from the default list, or show any batch again."""
    state = context.ports.state
    batch_id = request.batch_id
    now = context.ports.clock.now()
    with state.locks.batch(batch_id), state.session() as session:
        row = load_batch(session, batch_id)
        allowed = _hide_phases(row) if request.hidden else ALL_PHASES
        require_phase(row, allowed)
        touch_batch(session, batch_id, allowed, now=now, also_set={"hidden": request.hidden})
        row = load_batch(session, batch_id)
        summary = summary_of(session, row, stored_items(session, batch_id), now=now)
    return SetBatchHiddenResponse(batch=summary)
