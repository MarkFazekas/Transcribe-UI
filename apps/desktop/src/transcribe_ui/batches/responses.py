"""Response models of the batches and the review step (architecture §3.3)."""

from typing import Literal

from pydantic import AwareDatetime, Field, NonNegativeFloat, NonNegativeInt, PositiveInt

from transcribe_contracts.classes import BatchId, MediaKind, TranscriptionMode, Ulid
from transcribe_ui.api.base import FrozenModel, LocalPath, OkResponse, PathFlavor
from transcribe_ui.batches.classes import ItemLanguages, TargetLanguages
from transcribe_ui.batches.payloads import CleanupScope, ItemPhase, ItemProblem, JobKind, ResultErrorCode
from transcribe_ui.discovery.classes import ScanSpec, ScanWarning, SelectionOperation
from transcribe_ui.media.classes import AudioTrack, SubtitleStream
from transcribe_ui.state.models import BatchPhase

# A batch request a batch allows now (`BatchSummary.actions`): the request's action, with
# `cleanup_cloud` split by scope (`cleanup_audio`, `cleanup_everything`) and `set_batch_hidden` by
# direction (`hide_batch`, `show_batch`).
type BatchAction = Literal[
    "edit_batch",
    "start_review",
    "delete_batch",
    "review_batch",
    "resolve_review",
    "exclude_items",
    "run_upload",
    "plan_download",
    "run_download",
    "export_custom_plan",
    "import_custom_plan",
    "create_retry_batch",
    "cleanup_audio",
    "cleanup_everything",
    "hide_batch",
    "show_batch",
]

# The step of the guided flow a batch is at (plan m8 §M8.14), from its phase and flags: select
# files, check them, extract their audio and upload it, transcribe in the cloud, download, or done.
type BatchStage = Literal["files", "check", "upload", "transcription", "download", "done"]
# A note on a batch for the frontends (`BatchSummary.labels`; each has a catalog entry), in the
# order they are shown.
type BatchLabel = Literal[
    "cleanup_pending",
    "upload_unfinished",
    "waits_for_current_run",
    "removed_from_cloud",
    "subtitles_ready",
    "flagged_jobs",
    "careful_advised",
    "audio_deleted",
    "adopted",
    "hidden",
]


class JobRepeat(FrozenModel):
    """A repeat in a transcript that reaches the advice thresholds (`batches/advice.py`)."""

    # A word or phrase inside one segment (`words`), or segments with the same text (`segments`).
    kind: Literal["words", "segments"]
    # The repeated word, phrase or segment text, as the worker reported it (case-folded, no punctuation).
    text: str
    words: PositiveInt
    # Times it repeats in a row.
    count: PositiveInt
    # Where it starts, in seconds from the start of the audio.
    start_s: NonNegativeFloat


class JobView(FrozenModel):
    """One target language of an item."""

    language: str
    kind: JobKind
    mode: TranscriptionMode
    track_index: NonNegativeInt | None
    stream_index: NonNegativeInt | None
    status: str
    # Whether the choice is complete and fits the probed file.
    resolved: bool
    # Why a transcribe job failed (`status` `failed`): its result's error, `unreadable result` or
    # `missing result`; None otherwise.
    result_error: str | None
    # The code of `unreadable result` and `missing result` (the frontends show its catalog text);
    # None for the worker's own errors (shown as they are) and for jobs that did not fail.
    result_error_code: ResultErrorCode | None
    # It failed or found no speech: a retry batch can take it (while the batch lists
    # `create_retry_batch`).
    flagged: bool
    # What makes careful mode advisable for its transcript (M8.9, `batches/advice.py`): the repeats
    # that reach the thresholds, the most repetitions first, and the text's highest compression
    # ratio when it is over the limit (the text repeats itself), else None. Empty and None when
    # nothing does, or when its worker reported nothing (no result yet, a failure, an older worker).
    repeats: tuple[JobRepeat, ...]
    compression_ratio: NonNegativeFloat | None
    # A finished `ok` transcription in normal mode with such a repeat or ratio: a careful retry
    # batch can take it (while the batch lists `create_retry_batch`).
    careful_advised: bool


class BatchItem(FrozenModel):
    """A source file of a batch."""

    item_id: Ulid
    path: LocalPath
    name: str
    kind: MediaKind
    size_bytes: NonNegativeInt
    phase: ItemPhase
    subtitle_languages: tuple[str, ...]
    problem: ItemProblem | None
    jobs: tuple[JobView, ...]


class BatchSummary(FrozenModel):
    """A batch as the batch list shows it."""

    batch_id: BatchId
    # The batch's name, shown instead of its id: the user's (`rename_batch`), else the default,
    # `YYYYMMDD_<folder>` (its creation date and its scan folder's name).
    name: str
    phase: BatchPhase
    created_at: AwareDatetime
    updated_at: AwareDatetime
    items: NonNegativeInt  # noqa: WPS110 -- the count of items, named like the list of `BatchDetail`
    jobs: NonNegativeInt
    # Every target language of the batch, sorted.
    languages: tuple[str, ...]
    hidden: bool
    audio_deleted: bool
    # Uploaded from another computer and added here (`adopt_cloud_batch`): its originals are
    # there, so `next_to_media` is refused for it and `mirror` keeps its original folders.
    adopted: bool
    # A cloud cleanup of this scope was interrupted: repeat it (no worker starts meanwhile).
    cleanup_pending: CleanupScope | None
    # Only `extract` jobs: the batch needs no upload and no cloud run.
    extract_only: bool
    # The step of the guided flow the batch is at, from its phase and flags.
    stage: BatchStage
    # Notes on the batch (an interrupted cleanup or upload, subtitles ready, ...), as codes in
    # the order to show them.
    labels: tuple[BatchLabel, ...]
    # The batch requests whose local conditions (phase, flags, item and job states) hold now, in
    # the order to offer them. A listed request can still be refused for a reason outside the
    # batch (a run is active, the batch is busy, the cloud cannot be reached, the request's own
    # fields).
    actions: tuple[BatchAction, ...]


class BatchSelection(FrozenModel):
    """The selection a batch was composed from: send it back as an `edit_batch` to reopen it."""

    scan: ScanSpec
    operations: tuple[SelectionOperation, ...] = Field(min_length=1)
    languages: TargetLanguages
    item_languages: tuple[ItemLanguages, ...]
    careful: bool = False
    careful_paths: tuple[LocalPath, ...] = ()


class BatchDetail(FrozenModel):
    """A batch with its items and jobs."""

    summary: BatchSummary
    scan_root: LocalPath
    path_flavor: PathFlavor
    # The selection the batch was composed from, to reopen it ("Edit selection"); None for a retry
    # batch and for a batch created before the app kept it.
    composition: BatchSelection | None
    items: tuple[BatchItem, ...]  # noqa: WPS110 -- the batch's items
    # How many of its finished transcriptions careful mode may help (their `careful_advised`).
    careful_advised_jobs: NonNegativeInt


class ReviewSuggestion(FrozenModel):
    """What the pre-selection chooses for a job of a probed file, so a frontend can offer it again."""

    language: str
    # The audio track a transcription uses: tagged with the language, else the default-flagged
    # one, else the first; None for an audio file (uploaded as it is) and a file without audio.
    track_index: NonNegativeInt | None
    # The first text subtitle stream tagged with the language, which an extraction uses; None when
    # the file has none.
    stream_index: NonNegativeInt | None


class ReviewFile(FrozenModel):
    """A file in review: what was probed and the choice of each of its jobs."""

    item_id: Ulid
    path: LocalPath
    name: str
    kind: MediaKind
    phase: ItemPhase
    problem: ItemProblem | None
    audio_tracks: tuple[AudioTrack, ...]
    subtitle_streams: tuple[SubtitleStream, ...]
    jobs: tuple[JobView, ...]
    # The pre-selection's choice for each of `jobs`, in the same order (empty until probed).
    suggestions: tuple[ReviewSuggestion, ...]


class BatchReview(FrozenModel):
    """The review views of a batch, narrowed by the request's filters."""

    batch_id: BatchId
    phase: BatchPhase
    # Items whose choices can still change (all of them before the upload).
    items_in_review: NonNegativeInt
    # Those not resolved yet: not probed, with a problem or with an unresolved job.
    items_unresolved: NonNegativeInt
    # Every item in review is resolved (the upload can start).
    complete: bool
    # Files with embedded subtitles: transcribe or extract, per language.
    subtitle_view: tuple[ReviewFile, ...]
    # Video files with more than one audio track: which track, per language.
    track_view: tuple[ReviewFile, ...]
    # Files that still need something: a probe, a choice, or to be excluded.
    unresolved: tuple[ReviewFile, ...]


class CreateBatchResponse(OkResponse):
    """The new batch, in `composing`."""

    action: Literal["create_batch"] = "create_batch"
    batch: BatchDetail
    warnings: tuple[ScanWarning, ...]


class EditBatchResponse(OkResponse):
    """The batch with its new items."""

    action: Literal["edit_batch"] = "edit_batch"
    batch: BatchDetail
    warnings: tuple[ScanWarning, ...]


class DeleteBatchResponse(OkResponse):
    """The batch is gone."""

    action: Literal["delete_batch"] = "delete_batch"
    batch_id: BatchId


class StartReviewResponse(OkResponse):
    """The batch, now in `reviewing`."""

    action: Literal["start_review"] = "start_review"
    batch: BatchSummary


class ReviewBatchResponse(OkResponse):
    """The review views after probing."""

    action: Literal["review_batch"] = "review_batch"
    review: BatchReview


class ResolveReviewResponse(OkResponse):
    """The review views (unfiltered) after the choices."""

    action: Literal["resolve_review"] = "resolve_review"
    review: BatchReview


class ExcludeItemsResponse(OkResponse):
    """The batch without the excluded items."""

    action: Literal["exclude_items"] = "exclude_items"
    batch: BatchDetail
    # Audio objects found under the excluded items' prefixes and deleted.
    deleted_objects: NonNegativeInt
    # A leftover manifest could not be withdrawn yet (R2 failed after the exclusion was saved);
    # the next exclusion, re-review, `run_upload` or manifest step of the batch finishes it.
    withdrawal_pending: bool = False


class ListBatchesResponse(OkResponse):
    """The batches, newest first."""

    action: Literal["list_batches"] = "list_batches"
    batches: tuple[BatchSummary, ...]


class GetBatchResponse(OkResponse):
    """One batch with its items and jobs."""

    action: Literal["get_batch"] = "get_batch"
    batch: BatchDetail


class RenameBatchResponse(OkResponse):
    """The batch with its new name."""

    action: Literal["rename_batch"] = "rename_batch"
    batch: BatchSummary


class SetBatchHiddenResponse(OkResponse):
    """The batch with its new `hidden` flag."""

    action: Literal["set_batch_hidden"] = "set_batch_hidden"
    batch: BatchSummary
