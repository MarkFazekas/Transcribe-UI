"""What a batch allows and shows now: `BatchSummary.actions`, `stage` and `labels` (architecture §3.3).

One table (`constants.ACTION_RULES`) names, per action, the phases its handler accepts, the
further guard conditions (item and job states, flags, a retry batch still copying the audio) and
the no-op conditions (leaving out what the handler would accept but that would change nothing,
such as showing a batch that is not hidden). The handlers keep their own guards; the table
restates them for the frontends, which build their buttons from the list alone, and a drift test
sends every action against seeded batches so the two cannot diverge silently. Conditions outside
the batch (a run is active, a lock is busy, the cloud cannot be reached, the request's own
fields) are not in the table: a listed action can still be refused.

The stage (the step of the guided flow, plan m6 §1 "Layout") and the labels (notes such as an
interrupted cleanup) come from the same facts, so no frontend derives them from the phase.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple, Protocol, cast

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from transcribe_ui.batches import constants as rules
from transcribe_ui.batches import names
from transcribe_ui.batches.advice import Advice, careful_advised, job_advice, read_retry_origin, stored_advised
from transcribe_ui.batches.payloads import CleanupScope, JobPayload
from transcribe_ui.batches.responses import BatchAction, BatchLabel, BatchStage
from transcribe_ui.batches.run_scope import RunScope
from transcribe_ui.cleanup.constants import CLEANED, FLAGGED_STATUSES, RETRY_ORIGIN_PATH, RETRY_SOURCE_PATH
from transcribe_ui.placement.constants import RECORDED_OUTCOMES
from transcribe_ui.state.models import BatchRow, ItemRow, PlacementRow
from transcribe_ui.upload.constants import ITEM_IN_REVIEW, ITEM_REVIEWED, ITEM_UPLOADED, REVIEWED_BATCH, UPLOADING_BATCH

# A job of a batch: its item id and language.
type JobPlace = tuple[str, str]
# No job: the default set of retried jobs.
NO_JOBS: frozenset[JobPlace] = frozenset()


class JobFields(Protocol):
    """What a job's key is read from: its row, or a query of its columns."""

    @property
    def job_id(self) -> int:
        """Return the job's id."""

    @property
    def language(self) -> str:
        """Return the job's language."""

    @property
    def kind(self) -> str:
        """Return the job's kind."""

    @property
    def status(self) -> str:
        """Return the job's status."""

    @property
    def payload(self) -> object:
        """Return the job's stored payload (JSON)."""

    @property
    def item_id(self) -> str:
        """Return the id of the job's item."""


class JobKey(NamedTuple):
    """A job of a batch as the summary reads it."""

    language: str
    kind: str
    status: str
    # A download recorded the job's placement outcome (placed, or skipped and why).
    placed: bool = False
    # Careful mode may help its finished transcription (`batches/advice.py`).
    advised: bool = False

    @classmethod
    def of_row(cls, job: "JobFields", placed: frozenset[int], retried: frozenset[JobPlace] = NO_JOBS) -> "JobKey":
        """Return a job's key (a row, or its columns).

        `placed` holds the ids of the jobs with a placement outcome, `retried` the jobs (item id,
        language) a retry batch not cleaned up retries, which are never advised again.
        """
        recorded = job.job_id in placed
        place = (job.item_id, job.language)
        again = place in retried
        advised = not again and stored_advised(job.kind, job.status, job.payload)
        return cls(job.language, job.kind, job.status, placed=recorded, advised=advised)


@dataclass(frozen=True)
class ItemCounts:
    """How many items a batch has, how many are not `reviewed`, how many are in review, and how many unresolved."""

    total: int = 0
    not_reviewed: int = 0
    in_review: int = 0
    # Items in the phase `reviewing` (a choice missing, or sent back by the upload).
    unresolved: int = 0

    @classmethod
    def of_phases(cls, phases: Sequence[str]) -> "ItemCounts":
        """Return the counts of a batch whose items' phases are read."""
        not_reviewed = sum(1 for phase in phases if phase != ITEM_REVIEWED)
        in_review = sum(1 for phase in phases if phase in rules.ITEM_REVIEW_PHASES)
        unresolved = sum(1 for phase in phases if phase == ITEM_IN_REVIEW)
        return cls(len(phases), not_reviewed, in_review, unresolved)


@dataclass(frozen=True)
class JobCounts:
    """How many transcribe jobs wait for a result or are flagged, how many jobs extract, how many have a subtitle."""

    pending_results: int
    flagged: int
    extract: int
    # Finished transcriptions careful mode may help (a retry can take them too).
    advised: int = 0
    # Jobs whose subtitle can be placed and has no placement outcome yet: a transcription's
    # result, or an extracted subtitle.
    subtitles: int = 0

    @classmethod
    def of_jobs(cls, jobs: Sequence[JobKey]) -> "JobCounts":
        """Return the counts of a batch's jobs."""
        transcribing = [job.status for job in jobs if job.kind == "transcribe"]
        unplaced = [job for job in jobs if not job.placed]
        return cls(
            pending_results=transcribing.count(rules.JOB_PENDING),
            flagged=sum(1 for job in jobs if flagged_job(job.kind, job.status)),
            extract=sum(1 for job in jobs if job.kind == "extract"),
            advised=sum(1 for job in jobs if job.advised),
            subtitles=sum(1 for job in unplaced if job.status in rules.SUBTITLE_STATUSES),
        )


@dataclass(frozen=True)
class BatchFacts:
    """What the table's conditions read of a batch."""

    phase: str
    audio_deleted: bool
    hidden: bool
    # Another computer's batch, recorded from its manifest (`adopt_cloud_batch`).
    adopted: bool
    cleanup_pending: CleanupScope | None
    item_counts: ItemCounts
    job_counts: JobCounts
    # A retry batch of this batch is `uploading` with an item not copied yet.
    copying_retry: bool
    # Another computer deleted the batch's manifest and results from the cloud.
    removed_from_cloud: bool = False
    # A live run is known that does not list the batch (`batches/run_scope.py`).
    outside_current_run: bool = False


@dataclass(frozen=True)
class JobFlags:
    """Whether a retry batch can take a job, and why: it failed or found no speech, or careful mode may help."""

    flagged: bool
    advice: Advice
    careful_advised: bool

    @property
    def takes_retry(self) -> bool:
        """Return whether a retry batch can take the job."""
        return self.flagged or self.careful_advised


def job_flags(kind: str, status: str, payload: JobPayload, *, retried: bool = False) -> JobFlags:
    """Return a job's flags from its kind, status and payload (its mode and the worker's checks).

    A job a retry batch not cleaned up already retries (`retried`) is not advised again.
    """
    advice = job_advice(payload.result_checks)
    advised = not retried and careful_advised(kind, status, payload.mode, advice)
    return JobFlags(flagged=flagged_job(kind, status), advice=advice, careful_advised=advised)


def flagged_job(kind: str, status: str) -> bool:
    """Return whether a job failed or found no speech, so a retry batch can take it (`JobView.flagged`).

    A retry batch also takes a job careful mode may help (`advice.careful_advised`).
    """
    return kind == "transcribe" and status in FLAGGED_STATUSES


def retried_jobs(session: Session) -> dict[str, frozenset[JobPlace]]:
    """Return, per source batch, the jobs (item id, language) a retry batch that is not cleaned up retries."""
    origin_of = func.json_extract(BatchRow.payload, RETRY_ORIGIN_PATH)
    live = (origin_of.is_not(None), BatchRow.phase != CLEANED)
    found: dict[str, set[JobPlace]] = {}
    for raw in session.scalars(select(origin_of).where(*live)):
        origin = read_retry_origin(raw)
        if origin is None:
            continue
        retried = found.setdefault(origin.source_batch_id, set())
        retried.update((job.item_id, job.language) for job in origin.jobs)
    return {batch_id: frozenset(jobs) for batch_id, jobs in found.items()}


def retried_of(session: Session, batch_id: str) -> frozenset[JobPlace]:
    """Return the jobs of one batch a retry batch that is not cleaned up retries."""
    return retried_jobs(session).get(batch_id, frozenset())


def placed_job_ids(session: Session, *batches: ColumnElement[bool]) -> frozenset[int]:
    """Return the jobs with a recorded placement outcome, of the batches the conditions on `PlacementRow` pick."""
    recorded = PlacementRow.outcome.in_(RECORDED_OUTCOMES)
    query = select(PlacementRow.job_id).where(recorded, *batches)
    return frozenset(session.scalars(query))


def stored_cleanup_pending(row: BatchRow) -> CleanupScope | None:
    """Return the batch payload's pending cleanup scope, read without validating the whole payload."""
    payload = row.payload
    found = payload.get("cleanup_pending") if isinstance(payload, dict) else None
    return cast("CleanupScope", found) if found in rules.CLEANUP_SCOPES else None


def stored_name(row: BatchRow) -> str:
    """Return the name a batch is shown with: the user's, else its default, read without validating the payload.

    A payload without a scan folder of the known shape gives the date alone.
    """
    if row.name:
        return row.name
    payload = row.payload
    scan_root = payload.get("scan_root") if isinstance(payload, dict) else None
    flavor = payload.get("path_flavor") if isinstance(payload, dict) else None
    folder = ""
    known_flavor = isinstance(flavor, str) and flavor in rules.PATH_FLAVORS
    if isinstance(scan_root, str) and known_flavor:
        folder = names.folder_name(scan_root, str(flavor))
    return names.default_name(row.batch_id, folder)


def stored_adopted(row: BatchRow) -> bool:
    """Return whether the batch was adopted from another computer, read without validating the whole payload."""
    payload = row.payload
    return isinstance(payload, dict) and payload.get("adopted") is not None


def batch_facts(
    row: BatchRow,
    item_counts: ItemCounts,
    jobs: Sequence[JobKey],
    *,
    copying: bool,
    scope: RunScope,
) -> BatchFacts:
    """Return the facts of a batch from its row, its item counts, its jobs and the known run scope."""
    return BatchFacts(
        phase=row.phase,
        audio_deleted=row.audio_deleted,
        hidden=row.hidden,
        adopted=stored_adopted(row),
        cleanup_pending=stored_cleanup_pending(row),
        item_counts=item_counts,
        job_counts=JobCounts.of_jobs(jobs),
        copying_retry=copying,
        removed_from_cloud=row.removed_from_cloud,
        outside_current_run=scope.waits(row.batch_id),
    )


def allowed_actions(facts: BatchFacts) -> tuple[BatchAction, ...]:
    """Return the actions whose phase and conditions hold for the batch, in the table's order."""
    allowed: list[BatchAction] = []
    for action, (phases, conditions) in rules.ACTION_RULES.items():
        if facts.phase not in phases:
            continue
        held = [_holds(condition, facts) for condition in conditions]
        if all(held):
            allowed.append(cast("BatchAction", action))
    return tuple(allowed)


def batch_stage(facts: BatchFacts) -> BatchStage:
    """Return the step of the guided flow the batch is at, by its phase.

    A batch removed from the cloud is done; an upload that sent files back to review is at the check.
    """
    if facts.removed_from_cloud:
        return rules.STAGE_WHEN_REMOVED
    if facts.phase == UPLOADING_BATCH and facts.item_counts.unresolved:
        return rules.STAGE_BACK_IN_REVIEW
    return rules.PHASE_STAGES[facts.phase]


def batch_labels(facts: BatchFacts) -> tuple[BatchLabel, ...]:
    """Return the labels that apply to the batch, in the order to show them."""
    jobs = facts.job_counts
    removed = facts.removed_from_cloud
    results_in = facts.phase in rules.RESULT_PHASES and not removed
    applies: dict[BatchLabel, bool] = {
        rules.LABEL_CLEANUP_PENDING: facts.cleanup_pending is not None,
        rules.LABEL_UPLOAD_UNFINISHED: facts.phase == UPLOADING_BATCH,
        rules.LABEL_WAITS_FOR_CURRENT_RUN: facts.phase == rules.READY and facts.outside_current_run and not removed,
        rules.LABEL_REMOVED_FROM_CLOUD: removed,
        rules.LABEL_SUBTITLES_READY: results_in and jobs.subtitles > 0,
        rules.LABEL_FLAGGED_JOBS: jobs.flagged > 0,
        rules.LABEL_CAREFUL_ADVISED: jobs.advised > 0,
        rules.LABEL_AUDIO_DELETED: facts.audio_deleted and facts.phase != CLEANED,
        rules.LABEL_ADOPTED: facts.adopted,
        rules.LABEL_HIDDEN: facts.hidden,
    }
    return tuple(label for label, holds in applies.items() if holds)


def _holds(condition: str, facts: BatchFacts) -> bool:
    """Return whether a condition of the table holds (an unknown one is a programming error: `KeyError`)."""
    counted = facts.item_counts
    jobs = facts.job_counts
    pending = facts.cleanup_pending
    cleaned = facts.phase == CLEANED
    gone = cleaned or facts.removed_from_cloud
    checks = {
        rules.CONDITION_SEVERAL_ITEMS: counted.total > 1,
        rules.CONDITION_REVIEW_COMPLETE: facts.phase != REVIEWED_BATCH or counted.not_reviewed == 0,
        rules.CONDITION_RESULTS_IN: jobs.pending_results == 0,
        rules.CONDITION_RETRY_JOBS: jobs.flagged + jobs.advised > 0,
        rules.CONDITION_AUDIO_KEPT: not facts.audio_deleted,
        rules.CONDITION_NO_COPYING_RETRY: not facts.copying_retry,
        rules.CONDITION_REVIEW_NOT_STARTED: facts.phase == rules.COMPOSING,
        rules.CONDITION_NOT_ADOPTED: not facts.adopted,
        rules.CONDITION_IN_CLOUD: not facts.removed_from_cloud,
        rules.CONDITION_FINISHED: facts.phase in rules.FINISHED_PHASES or facts.removed_from_cloud,
        rules.CONDITION_ITEMS_IN_REVIEW: counted.in_review > 0,
        rules.CONDITION_VISIBLE: not facts.hidden,
        rules.CONDITION_HIDDEN: facts.hidden,
        rules.CONDITION_AUDIO_LEFT: not facts.audio_deleted or pending == "audio",
        rules.CONDITION_CLOUD_DATA_LEFT: not cleaned or pending == "everything",
        rules.CONDITION_SUBTITLES_LEFT: not gone or jobs.extract > 0,
    }
    return checks[condition]


def copying_sources(session: Session) -> frozenset[str]:
    """Return the batches a retry batch still copies audio from: it is `uploading` with an item not copied yet."""
    source_of = func.json_extract(BatchRow.payload, RETRY_SOURCE_PATH)
    waiting = select(ItemRow.batch_id).where(ItemRow.phase != ITEM_UPLOADED)
    retry_batch = source_of.is_not(None)
    copying = (BatchRow.phase == UPLOADING_BATCH, retry_batch, BatchRow.batch_id.in_(waiting))
    return frozenset(session.scalars(select(source_of).where(*copying)))
