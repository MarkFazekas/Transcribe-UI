"""Reading batches from the database and turning their rows into response models."""

import logging
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

from pydantic import AwareDatetime, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from transcribe_ui.batches import choices, names
from transcribe_ui.batches.actions import (
    NO_JOBS,
    ItemCounts,
    JobKey,
    JobPlace,
    allowed_actions,
    batch_facts,
    batch_labels,
    batch_stage,
    copying_sources,
    job_flags,
    placed_job_ids,
    retried_of,
    stored_cleanup_pending,
)
from transcribe_ui.batches.constants import ITEM_REVIEW_PHASES
from transcribe_ui.batches.payloads import BatchPayload, ItemPayload, ItemPhase, JobKind, JobPayload, StoredComposition
from transcribe_ui.batches.responses import BatchDetail, BatchItem, BatchSelection, BatchSummary, JobView
from transcribe_ui.batches.run_scope import RunScope, run_scope
from transcribe_ui.state.models import (
    AudioObjectRow,
    BatchPhase,
    BatchRow,
    ExtractedSubtitleRow,
    ItemRow,
    JobRow,
    PlacementRow,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class StoredJob:
    """A job row with its payload read."""

    row: JobRow
    kind: JobKind
    payload: JobPayload


@dataclass(frozen=True)
class StoredItem:
    """An item row with its payload and jobs read."""

    row: ItemRow
    payload: ItemPayload
    jobs: tuple[StoredJob, ...]

    @property
    def item_id(self) -> str:
        """Return the item's id."""
        return self.row.item_id

    @property
    def phase(self) -> ItemPhase:
        """Return the item's phase."""
        return cast("ItemPhase", self.row.phase)

    def job(self, language: str) -> StoredJob | None:
        """Return the item's job in the language, or None."""
        found = [job for job in self.jobs if job.row.language == language]
        return found[0] if found else None

    def resolved(self) -> bool:
        """Return whether the item is probed without a problem and every job's choice fits it."""
        payload = self.payload
        jobs = self.jobs
        problems = [choices.choice_problem(payload, job.kind, job.payload) for job in jobs]
        return all(problem is None for problem in problems)

    def in_review(self) -> bool:
        """Return whether the item's choices can still change."""
        return self.phase in ITEM_REVIEW_PHASES

    def languages(self) -> frozenset[str]:
        """Return the languages of the item's jobs."""
        return frozenset(job.row.language for job in self.jobs)

    def has_subtitles(self) -> bool:
        """Return whether the probe found embedded subtitles (the first review view)."""
        probe = self.payload.probe
        return probe is not None and bool(probe.subtitle_streams)

    def has_track_choice(self) -> bool:
        """Return whether the item is a video with more than one audio track (the second review view)."""
        probe = self.payload.probe
        tracks = () if probe is None else probe.audio_tracks
        return self.payload.kind == "video" and len(tracks) > 1


def stored_job(row: JobRow) -> StoredJob:
    """Return the job row with its payload read."""
    kind = cast("JobKind", row.kind)
    return StoredJob(row, kind, JobPayload.model_validate(row.payload))


def _stored_item(row: ItemRow, jobs: list[StoredJob]) -> StoredItem:
    return StoredItem(row, ItemPayload.model_validate(row.payload), tuple(jobs))


def stored_item(session: Session, item_id: str) -> StoredItem:
    """Return one item with its jobs (jobs by language); the caller knows that it exists."""
    row = session.get(ItemRow, item_id)
    assert row is not None, "the item is locked by its batch lock"
    of_item = JobRow.item_id == item_id
    jobs_query = select(JobRow).where(of_item).order_by(JobRow.language)
    jobs = [stored_job(job_row) for job_row in session.scalars(jobs_query)]
    return _stored_item(row, jobs)


def items_with_uploads(session: Session, batch_id: str) -> frozenset[str]:
    """Return the ids of the batch's items that have `audio_objects` or `extracted_subtitles` rows."""
    audio = select(AudioObjectRow.item_id).where(AudioObjectRow.batch_id == batch_id)
    extracted = (
        select(JobRow.item_id)
        .join(ExtractedSubtitleRow, ExtractedSubtitleRow.job_id == JobRow.job_id)
        .where(JobRow.batch_id == batch_id)
    )
    return frozenset(session.scalars(audio.union(extracted)))


def stored_items(session: Session, batch_id: str) -> list[StoredItem]:
    """Return the batch's items with their jobs, in selection order (jobs by language)."""
    jobs_by_item: defaultdict[str, list[StoredJob]] = defaultdict(list)
    of_batch = JobRow.batch_id == batch_id
    jobs_query = select(JobRow).where(of_batch).order_by(JobRow.language)
    for job_row in session.scalars(jobs_query):
        jobs_by_item[job_row.item_id].append(stored_job(job_row))
    items_query = select(ItemRow).where(ItemRow.batch_id == batch_id)
    item_rows = session.scalars(items_query)
    found = [_stored_item(item_row, jobs_by_item[item_row.item_id]) for item_row in item_rows]
    return sorted(found, key=lambda stored: stored.payload.position)


def job_view(member: ItemPayload, job: StoredJob, *, retried: bool = False) -> JobView:
    """Return a job as responses show it (`retried`: a retry batch not cleaned up retries it)."""
    payload = job.payload
    status = job.row.status
    flags = job_flags(job.kind, status, payload, retried=retried)
    return JobView(
        language=job.row.language,
        kind=job.kind,
        mode=payload.mode,
        track_index=payload.track_index,
        stream_index=payload.stream_index,
        status=status,
        resolved=choices.choice_problem(member, job.kind, payload) is None,
        result_error=payload.result_error,
        result_error_code=payload.result_error_code,
        flagged=flags.flagged,
        repeats=flags.advice.repeats,
        compression_ratio=flags.advice.compression_ratio,
        careful_advised=flags.careful_advised,
    )


def batch_item(member: StoredItem, retried: frozenset[JobPlace] = NO_JOBS) -> BatchItem:
    """Return an item as responses show it (`retried`: the batch's jobs a retry batch not cleaned up retries)."""
    payload = member.payload
    views = [_job_view_of(member, job, retried) for job in member.jobs]
    return BatchItem(
        item_id=member.item_id,
        path=payload.path,
        name=payload.name,
        kind=payload.kind,
        size_bytes=payload.size_bytes,
        phase=member.phase,
        subtitle_languages=payload.subtitle_languages,
        problem=payload.problem,
        jobs=tuple(views),
    )


def batch_summary(
    row: BatchRow,
    item_counts: ItemCounts,
    jobs: Sequence[JobKey],
    *,
    copying: bool,
    scope: RunScope,
) -> BatchSummary:
    """Return a batch as the batch list shows it.

    From its item counts, its jobs' keys (language, kind, status, whether careful mode may help it:
    `advised`, and whether a download recorded the job's placement outcome: `placed`, which
    `subtitles_ready` reads) and whether a retry
    batch still copies its audio (`actions.copying_sources`), and the known run scope
    (`batches/run_scope.py`, for `waits_for_current_run`).
    """
    languages = sorted({job.language for job in jobs})
    facts = batch_facts(row, item_counts, jobs, copying=copying, scope=scope)
    return BatchSummary(
        batch_id=row.batch_id,
        name=names.batch_name(row, BatchPayload.model_validate(row.payload)),
        phase=cast("BatchPhase", row.phase),
        created_at=row.created_at,
        updated_at=row.updated_at,
        items=item_counts.total,
        jobs=len(jobs),
        languages=tuple(languages),
        hidden=row.hidden,
        audio_deleted=row.audio_deleted,
        adopted=facts.adopted,
        cleanup_pending=stored_cleanup_pending(row),
        extract_only=_extract_only(jobs),
        stage=batch_stage(facts),
        labels=batch_labels(facts),
        actions=allowed_actions(facts),
    )


def _job_view_of(member: StoredItem, job: StoredJob, retried: frozenset[JobPlace]) -> JobView:
    place = (member.item_id, job.row.language)
    return job_view(member.payload, job, retried=place in retried)


def _extract_only(jobs: Sequence[JobKey]) -> bool:
    kinds = {job.kind for job in jobs}
    return kinds == {"extract"}


def summary_of(
    session: Session,
    row: BatchRow,
    members: Sequence[StoredItem],
    *,
    now: AwareDatetime,
    retried: frozenset[JobPlace] | None = None,
) -> BatchSummary:
    """Return the summary of a batch whose items are read (in the session that read them), its run scope as of `now`.

    `retried`: the batch's jobs a live retry batch retries, when the caller has read them already.
    """
    stored = [job.row for member in members for job in member.jobs]
    placed = placed_job_ids(session, PlacementRow.batch_id == row.batch_id)
    if retried is None:
        retried = retried_of(session, row.batch_id)
    jobs = [JobKey.of_row(job_row, placed, retried) for job_row in stored]
    item_counts = ItemCounts.of_phases([member.phase for member in members])
    copying = row.batch_id in copying_sources(session)
    return batch_summary(row, item_counts, jobs, copying=copying, scope=run_scope(session, now))


def batch_detail(session: Session, row: BatchRow, members: Sequence[StoredItem], *, now: AwareDatetime) -> BatchDetail:
    """Return a batch with its items and jobs (its run scope as of `now`)."""
    payload = BatchPayload.model_validate(row.payload)
    retried = retried_of(session, row.batch_id)
    shown = tuple(batch_item(member, retried) for member in members)
    advised = [job for member in shown for job in member.jobs if job.careful_advised]
    return BatchDetail(
        summary=summary_of(session, row, members, now=now, retried=retried),
        scan_root=payload.scan_root,
        path_flavor=payload.path_flavor,
        composition=_selection(row.batch_id, payload.composition),
        items=shown,
        careful_advised_jobs=len(advised),
    )


def _selection(batch_id: str, stored: StoredComposition | None) -> BatchSelection | None:
    """Return the stored composition as the request models read it, or None when it no longer fits them."""
    if stored is None:
        return None
    try:
        return BatchSelection.model_validate(stored.model_dump())
    except ValidationError:
        logger.warning("Batch %s: its stored selection no longer fits the request models; it is not shown", batch_id)
        return None


def load_detail(session: Session, row: BatchRow, *, now: AwareDatetime) -> BatchDetail:
    """Read the batch's items and return the batch with them (its run scope as of `now`)."""
    return batch_detail(session, row, stored_items(session, row.batch_id), now=now)
