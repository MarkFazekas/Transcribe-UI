"""Constants of the batches: ids, phases, job states and error codes (architecture §3.3)."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final, get_args

from transcribe_contracts.classes import PathFlavor
from transcribe_contracts.constants import REPEAT_KIND_SEGMENTS, REPEAT_KIND_WORDS
from transcribe_ui.batches.responses import BatchLabel, BatchStage
from transcribe_ui.cleanup.constants import AUDIO_PHASES, CLEANED, EVERYTHING_PHASES, RETRY_SOURCE_PHASES
from transcribe_ui.media.constants import ERROR_MEDIA_TOOL_FAILED, ERROR_MEDIA_TOOL_TIMEOUT
from transcribe_ui.placement.constants import DOWNLOAD_PHASES
from transcribe_ui.state.models import BatchPhase
from transcribe_ui.upload.constants import JOB_EXTRACTED, UPLOAD_PHASES, UPLOADING_BATCH

# strftime format of a batch id from the local creation time (`batch_YYYYMMDD_HHmmss`).
BATCH_ID_FORMAT: Final = "batch_%Y%m%d_%H%M%S"
# What every batch id starts with (`batch_YYYYMMDD_...`).
BATCH_ID_PREFIX: Final = "batch_"
# Length of the date (`YYYYMMDD`, the local creation date) after `BATCH_ID_PREFIX` in a batch id.
BATCH_ID_DATE_LENGTH: Final = 8
# The path flavors a stored batch payload names (its `path_flavor`).
PATH_FLAVORS: Final = frozenset(get_args(PathFlavor.__value__))
# Between the date and the folder's name of a default batch name (`20261127_Videos`).
NAME_SEPARATOR: Final = "_"
# First collision suffix of a batch id (`_2`, then `_3`, ...).
FIRST_BATCH_ID_SUFFIX: Final = 2
# Separator between a batch id and its collision suffix.
BATCH_ID_SUFFIX_SEPARATOR: Final = "_"

# Phase of a batch (and its items) while its selection is edited.
COMPOSING: Final = "composing"
# Phase of a batch whose manifest is published (its results are awaited).
READY: Final = "ready"
# Phase of a batch (and its items) in the review step.
REVIEWING: Final = "reviewing"
# Every batch phase (unhiding is possible in any of them).
ALL_PHASES: Final[frozenset[str]] = frozenset(get_args(BatchPhase.__value__))
# Batch phases in which the selection can still be edited (`edit_batch`; a `reviewing` batch goes
# back to `composing`, requirements Q38).
EDITABLE_PHASES: Final = frozenset((COMPOSING, REVIEWING))
# Fields of a kept item's stored payload that an edited selection's scan replaces (`edit_batch`; the
# probe and a problem stay).
SCANNED_ITEM_FIELDS: Final = (
    "position",
    "path",
    "relative_path",
    "name",
    "kind",
    "size_bytes",
    "mtime_ns",
    "subtitle_languages",
)
# Batch phases in which a batch can be deleted (nothing is in the cloud yet, requirements "Cloud cleanup").
DELETABLE_PHASES: Final = frozenset(("composing", "reviewing"))
# Batch phases in which items are probed, resolved and excluded (§3.3; `uploading` for items back in review).
REVIEW_PHASES: Final = frozenset(("reviewing", "uploading"))
# Batch phases in which an item can be sent back to review by the upload (its source changed).
UPLOADING_PHASES: Final = frozenset(("uploading",))
# Batch phases in which a batch counts as finished and can be hidden.
FINISHED_PHASES: Final = frozenset(("downloaded", "cleaned"))
# Batch phases from which a batch can be hidden: the finished ones, and `ready` once another
# computer removed the batch from the cloud (`removed_from_cloud`).
HIDE_PHASES: Final = FINISHED_PHASES | {READY}
# Item phases whose choices can still change (probed or waiting for a probe or a choice).
ITEM_REVIEW_PHASES: Final = frozenset(("reviewing", "reviewed"))

# Batch phases `start_review` accepts (in `reviewing` it changes nothing).
START_REVIEW_PHASES: Final = frozenset((COMPOSING, REVIEWING))
# What a cloud cleanup can leave pending (`cleanup_pending` of the batch payload).
CLEANUP_SCOPES: Final = frozenset(("audio", "everything"))

# An allowed action's rule: the batch phases its handler accepts, and the further conditions.
type ActionRule = tuple[frozenset[str], tuple[str, ...]]

# Guard condition of an allowed action: the batch has more than one item (`exclude_items` keeps one).
CONDITION_SEVERAL_ITEMS: Final = "several_items"
# Guard condition of an allowed action: every item is reviewed, unless the upload has started (`run_upload`).
CONDITION_REVIEW_COMPLETE: Final = "review_complete"
# Guard condition of an allowed action: no transcribe job waits for its result (`cleanup_cloud` scope `audio`).
CONDITION_RESULTS_IN: Final = "results_in"
# Guard condition of an allowed action: a transcribe job failed, found no speech or may be better in
# careful mode (`create_retry_batch`).
CONDITION_RETRY_JOBS: Final = "retry_jobs"
# Guard condition of an allowed action: the batch's audio was not cleaned up (`create_retry_batch`).
CONDITION_AUDIO_KEPT: Final = "audio_kept"
# Guard condition of an allowed action: no retry batch of this batch still copies its audio (`cleanup_cloud`).
CONDITION_NO_COPYING_RETRY: Final = "no_copying_retry"
# Guard condition of an allowed action: the batch was composed here, not adopted from another computer.
CONDITION_NOT_ADOPTED: Final = "not_adopted"
# Guard condition of an allowed action: the batch's cloud data was not removed by another computer.
CONDITION_IN_CLOUD: Final = "in_cloud"
# Guard condition of an allowed action: the batch is finished (`downloaded`, `cleaned`, or removed
# from the cloud by another computer).
CONDITION_FINISHED: Final = "finished"
# No-op condition: the review has not started yet (`start_review` in `reviewing` changes nothing).
CONDITION_REVIEW_NOT_STARTED: Final = "review_not_started"
# No-op condition: an item is in review (`review_batch`, `resolve_review` have nothing to do otherwise).
CONDITION_ITEMS_IN_REVIEW: Final = "items_in_review"
# No-op condition: the batch is shown in the default list (`hide_batch`).
CONDITION_VISIBLE: Final = "visible"
# No-op condition: the batch is hidden (`show_batch`).
CONDITION_HIDDEN: Final = "hidden"
# No-op condition: the audio is still in the cloud, or its cleanup is pending (`cleanup_audio`).
CONDITION_AUDIO_LEFT: Final = "audio_left"
# No-op condition: the batch is not `cleaned`, or its cleanup is pending (`cleanup_everything`).
CONDITION_CLOUD_DATA_LEFT: Final = "cloud_data_left"
# No-op condition: the batch is not `cleaned`, or it has extracted subtitles (kept locally) to place.
CONDITION_SUBTITLES_LEFT: Final = "subtitles_left"
# The batch requests a batch allows now, in the order the frontends offer them: by action, the
# batch phases the handler accepts and the further conditions (`batches/actions.py`). The phases
# and the guard conditions restate the handlers' own guards, which stay where they are (a drift
# test links the two); the no-op conditions leave out what the handler would accept but that
# would change nothing, so a frontend builds its buttons from the list alone.
# `cleanup_cloud` and `set_batch_hidden` are listed per scope and per direction.
ACTION_RULES: Final[Mapping[str, ActionRule]] = MappingProxyType(
    {
        "edit_batch": (EDITABLE_PHASES, ()),
        "start_review": (START_REVIEW_PHASES, (CONDITION_REVIEW_NOT_STARTED,)),
        "delete_batch": (DELETABLE_PHASES, ()),
        "review_batch": (REVIEW_PHASES, (CONDITION_ITEMS_IN_REVIEW,)),
        "resolve_review": (REVIEW_PHASES, (CONDITION_ITEMS_IN_REVIEW,)),
        "exclude_items": (REVIEW_PHASES, (CONDITION_SEVERAL_ITEMS,)),
        "run_upload": (UPLOAD_PHASES, (CONDITION_REVIEW_COMPLETE,)),
        "plan_download": (DOWNLOAD_PHASES, (CONDITION_SUBTITLES_LEFT,)),
        "run_download": (DOWNLOAD_PHASES, (CONDITION_SUBTITLES_LEFT,)),
        "export_custom_plan": (DOWNLOAD_PHASES, (CONDITION_SUBTITLES_LEFT,)),
        "import_custom_plan": (DOWNLOAD_PHASES, (CONDITION_SUBTITLES_LEFT,)),
        "create_retry_batch": (
            RETRY_SOURCE_PHASES,
            (CONDITION_NOT_ADOPTED, CONDITION_AUDIO_KEPT, CONDITION_RETRY_JOBS),
        ),
        "cleanup_audio": (
            AUDIO_PHASES,
            (
                CONDITION_NOT_ADOPTED,
                CONDITION_IN_CLOUD,
                CONDITION_NO_COPYING_RETRY,
                CONDITION_RESULTS_IN,
                CONDITION_AUDIO_LEFT,
            ),
        ),
        "cleanup_everything": (
            EVERYTHING_PHASES,
            (CONDITION_IN_CLOUD, CONDITION_NO_COPYING_RETRY, CONDITION_CLOUD_DATA_LEFT),
        ),
        "hide_batch": (HIDE_PHASES, (CONDITION_FINISHED, CONDITION_VISIBLE)),
        "show_batch": (ALL_PHASES, (CONDITION_HIDDEN,)),
    },
)

# Status of a job that has no result yet (later parts add the others).
JOB_PENDING: Final = "pending"
# Status of a transcribe job whose result has a subtitle.
JOB_OK: Final = "ok"
# Every status a job can have: no result yet, extracted locally, or a worker result's status (`JobStatus`).
JOB_STATUSES: Final = frozenset((JOB_PENDING, JOB_EXTRACTED, JOB_OK, "no_speech", "failed"))
# Statuses of a job whose subtitle can be placed.
SUBTITLE_STATUSES: Final = frozenset((JOB_OK, JOB_EXTRACTED))

# The step of the guided flow a batch is at (`BatchSummary.stage`), by its phase (plan m8 §M8.14;
# an `uploading` batch with files back in review is at `STAGE_BACK_IN_REVIEW` instead).
PHASE_STAGES: Final[Mapping[str, BatchStage]] = MappingProxyType(
    {
        COMPOSING: "files",
        REVIEWING: "check",
        UPLOADING_BATCH: "upload",
        "ready": "transcription",
        "transcribed": "download",
        "downloaded": "done",
        CLEANED: "done",
    },
)
# Batch phases in which the results are arriving or in, but not all placed yet.
RESULT_PHASES: Final = frozenset(("ready", "transcribed"))

# Label: a cloud cleanup of the batch was interrupted; repeat it (no worker starts meanwhile).
LABEL_CLEANUP_PENDING: Final[BatchLabel] = "cleanup_pending"
# Label: the upload started and is not finished; `run_upload` resumes it.
LABEL_UPLOAD_UNFINISHED: Final[BatchLabel] = "upload_unfinished"
# Label: the upload is complete, but the current run does not list the batch: it waits for the next
# start of transcription (requirements Q27, the run scope).
LABEL_WAITS_FOR_CURRENT_RUN: Final[BatchLabel] = "waits_for_current_run"
# Label: another computer deleted the batch's manifest and results from the cloud (architecture §3.9).
LABEL_REMOVED_FROM_CLOUD: Final[BatchLabel] = "removed_from_cloud"
# Label: another computer's batch, added here to download its subtitles (`adopt_cloud_batch`).
LABEL_ADOPTED: Final[BatchLabel] = "adopted"
# Label: subtitles can be downloaded that no download placed yet (while `ready` or `transcribed`).
LABEL_SUBTITLES_READY: Final[BatchLabel] = "subtitles_ready"
# Label: a transcription failed or found no speech (a retry can take it).
LABEL_FLAGGED_JOBS: Final[BatchLabel] = "flagged_jobs"
# Label: a finished transcription repeats itself enough that careful mode may help (a retry can take it).
LABEL_CAREFUL_ADVISED: Final[BatchLabel] = "careful_advised"
# Label: the batch's audio was deleted from the cloud (shown until the batch is `cleaned`).
LABEL_AUDIO_DELETED: Final[BatchLabel] = "audio_deleted"
# Label: the batch is hidden from the default list.
LABEL_HIDDEN: Final[BatchLabel] = "hidden"
# Mode of a new job unless the request asks for careful mode (`careful`, `careful_paths`).
DEFAULT_MODE: Final = "normal"
# Mode of a job the request asks to transcribe carefully, and of every retry job.
CAREFUL_MODE: Final = "careful"

# When careful mode may help a finished transcription (`batches/advice.py`). The worker reports every
# repeat of 3 or more in a row; these thresholds judge them.
# One word repeated this many times in a row: well above emphatic speech, which reached 6
# ("No, no, no, no, no, no").
ADVICE_MIN_WORD_REPEATS: Final = 8
# A phrase of 2 to 6 words repeated this many times in a row (a phrase said 4 times can be speech).
ADVICE_MIN_PHRASE_REPEATS: Final = 5
# Segments with the same text this many times in a row (3 are already collapsed in the subtitle).
ADVICE_MIN_SEGMENT_REPEATS: Final = 4
# A 500-character window of the text compressing better than this (Whisper's own loop limit).
ADVICE_MAX_COMPRESSION_RATIO: Final = 2.4
# Every repeat kind this app judges (an open set in the contract; other kinds are never notable).
REPEAT_KINDS: Final = frozenset((REPEAT_KIND_WORDS, REPEAT_KIND_SEGMENTS))

# Progress stage of `review_batch` while it probes the files.
PROBE_STAGE: Final = "probe"
# Progress stage of `exclude_items` while it deletes the uploaded objects of the excluded items.
DELETE_OBJECTS_STAGE: Final = "delete_objects"
# Request field that confirms `delete_batch` and `exclude_items`.
CONFIRM_FIELD: Final = "confirm"
# Confirmation code: the batch is deleted from the local job list.
CONFIRMATION_DELETE_BATCH: Final = "delete_batch"
# Confirmation code: items are removed from the batch.
CONFIRMATION_EXCLUDE_ITEMS: Final = "exclude_items"
# Confirmation code: selected files already have a subtitle in a target language.
CONFIRMATION_EXISTING_LANGUAGES: Final = "existing_languages"
# Separator of the relative paths in confirmation details (the same on every OS).
RELATIVE_SEPARATOR: Final = "/"

# Error code: the request is not possible in the batch's current phase; nothing was changed.
ERROR_WRONG_PHASE: Final = "wrong_phase"
# Error code: the selection of `create_batch` or `edit_batch` selects no media file.
ERROR_NOTHING_SELECTED: Final = "nothing_selected"
# Request field of single files' own languages (`create_batch`, `edit_batch`; named by `path_not_selected`).
ITEM_LANGUAGES_FIELD: Final = "item_languages"
# Request field of single files transcribed carefully (`create_batch`, `edit_batch`; named by `path_not_selected`).
CAREFUL_PATHS_FIELD: Final = "careful_paths"
# Error code: an `item_languages` or `careful_paths` entry names a file the selection does not select.
ERROR_PATH_NOT_SELECTED: Final = "path_not_selected"
# Error code: an item id of the request is not an item of the batch.
ERROR_ITEM_NOT_FOUND: Final = "item_not_found"
# Error code: `exclude_items` would leave the batch without items.
ERROR_LAST_ITEM: Final = "last_item"
# Error code: a choice of `resolve_review` cannot be applied; nothing was changed.
ERROR_CHOICE_INVALID: Final = "choice_invalid"
# Details key naming the batch an error is about.
BATCH_ID_DETAIL: Final = "batch_id"
# Error code: the request is not possible for another computer's job (retry, the audio cleanup; architecture §3.9).
ERROR_ADOPTED_BATCH: Final = "adopted_batch"
# Error code: this database already has a batch of the id another computer's job uses (`adopt_cloud_batch`).
ERROR_BATCH_EXISTS: Final = "batch_exists"
# Error code: a path of the manifest below its scan root holds a part that is no single name (`adopt_cloud_batch`).
ERROR_MANIFEST_PATH_INVALID: Final = "manifest_path_invalid"
# Confirmation code: another computer's job is added to this computer's jobs (`adopt_cloud_batch`).
CONFIRMATION_ADOPT: Final = "adopt_cloud_batch"
# Phase an adopted batch is recorded in: its manifest is published (`refresh_status` reads its results).
ADOPTED_PHASE: Final = "ready"


# Choice reason: the item has no probe result (or a problem) yet; send `review_batch` first.
REASON_NOT_PROBED: Final = "item_not_probed"
# Choice reason: the file has no audio track to transcribe.
REASON_NO_AUDIO: Final = "no_audio"
# Choice reason: a video file needs an audio track to transcribe.
REASON_TRACK_MISSING: Final = "track_missing"
# Choice reason: an audio file is uploaded as it is, so it takes no track.
REASON_TRACK_NOT_ALLOWED: Final = "track_not_allowed"
# Choice reason: the file has no audio track with this index.
REASON_TRACK_OUT_OF_RANGE: Final = "track_out_of_range"
# Choice reason: an extraction needs a subtitle stream.
REASON_STREAM_MISSING: Final = "stream_missing"
# Choice reason: the file has no subtitle stream with this index.
REASON_STREAM_OUT_OF_RANGE: Final = "stream_out_of_range"
# Choice reason: picture-based subtitles (PGS, VobSub, ...) cannot be extracted as text, only transcribed.
REASON_STREAM_NOT_TEXT: Final = "stream_not_text"
# Choice reason: the item is not in review (already uploaded).
REASON_NOT_IN_REVIEW: Final = "item_not_in_review"
# Choice reason: in an `uploading` batch, the item's upload has started (it has audio or extraction rows).
REASON_UPLOAD_STARTED: Final = "upload_started"
# Choice reason: the item has no job in this language.
REASON_NO_SUCH_JOB: Final = "no_such_job"
# Choice reason: the batch has no item with this id.
REASON_NO_SUCH_ITEM: Final = "no_such_item"
# Message of `choice_invalid` per reason.
CHOICE_MESSAGES: Final[Mapping[str, str]] = MappingProxyType(
    {
        REASON_NOT_PROBED: "The file was not probed successfully yet; send review_batch first.",
        REASON_NO_AUDIO: "The file has no audio track to transcribe.",
        REASON_TRACK_MISSING: "Choose the audio track to transcribe.",
        REASON_TRACK_NOT_ALLOWED: "An audio file is uploaded as it is; it takes no track choice.",
        REASON_TRACK_OUT_OF_RANGE: "The file has no audio track with this index.",
        REASON_STREAM_MISSING: "Choose the subtitle stream to extract.",
        REASON_STREAM_OUT_OF_RANGE: "The file has no subtitle stream with this index.",
        REASON_STREAM_NOT_TEXT: "Picture-based subtitles cannot be extracted as text; they can only be transcribed.",
        REASON_NOT_IN_REVIEW: "The file is not in review any more; its choices cannot change.",
        REASON_UPLOAD_STARTED: "The file's upload has started; its choices cannot change unless it is excluded.",
        REASON_NO_SUCH_JOB: "The file has no job in this language.",
        REASON_NO_SUCH_ITEM: "The batch has no item with this id.",
    },
)

# Item problem: the source file is gone or cannot be read.
PROBLEM_SOURCE_MISSING: Final = "source_missing"
# Media error codes that make a probe an item problem instead of failing the whole review.
PROBE_FAILURE_CODES: Final = frozenset((ERROR_MEDIA_TOOL_FAILED, ERROR_MEDIA_TOOL_TIMEOUT))
# Item problem: ffprobe failed or timed out on the file.
PROBLEM_PROBE_FAILED: Final = "probe_failed"
# Item problem: the file kept changing while it was probed (size or mtime), so the probe is not trusted.
PROBLEM_SOURCE_CHANGING: Final = "source_changing"
# Message of `source_changing`.
SOURCE_CHANGING_MESSAGE: Final = "The file changed while it was probed; review the batch again once it is complete."
# How often a file that changed during its probe is probed before it is reported as `source_changing`.
PROBE_ATTEMPTS: Final = 2
# Message of `source_missing`.
SOURCE_MISSING_MESSAGE: Final = "The file is gone or cannot be read; restore it, or exclude it from the batch."
# Key of a run payload listing the batches the run covers (its lease lists them).
COVERED_BATCHES_KEY: Final = "covered_batch_ids"
# Stage of a batch another computer removed from the cloud: nothing more happens to it here.
STAGE_WHEN_REMOVED: Final[BatchStage] = "done"
# Stage of an `uploading` batch whose upload sent files back to review: they are checked again first.
STAGE_BACK_IN_REVIEW: Final[BatchStage] = "check"
