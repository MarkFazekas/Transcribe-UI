"""Constants of the review and upload step (architecture §3.1 "GUI" "Review and upload")."""

from typing import Final, Literal

from transcribe_ui.upload.constants import (
    CONVERT_AUDIO_STAGE,
    COPY_AUDIO_STAGE,
    EXTRACT_SUBTITLE_STAGE,
    UPLOAD_BYTES_STAGE,
)

# Where the review views of the page's job are: a check waiting for a thread of the long pool,
# being checked (`review_batch` running), stopped by the user, waiting for the job's upload to
# stop, or shown.
type ReviewState = Literal["queued", "checking", "stopped", "waiting_upload", "shown"]
# Which part of the review a table shows: embedded subtitles, audio tracks, or the files that
# need attention.
type ReviewTab = Literal["subtitles", "tracks", "attention"]

# The primaries of the check that start the upload: they wait until the check is done.
UPLOAD_PRIMARIES: Final = frozenset(("start_upload", "resume_upload"))
# Key of Apply choices on the check's action row.
APPLY_KEY: Final = "apply"
# Key of Discard changes on the check's action row.
DISCARD_KEY: Final = "discard"
# Key of Remove ticked files from the job on the check's action row.
REMOVE_KEY: Final = "remove"
# Channel key of the page's `get_batch` loads (the latest wins).
DETAIL_KEY: Final = "review_detail"
# The review tables in the order of their tabs.
TABS: Final[tuple[ReviewTab, ...]] = ("subtitles", "tracks", "attention")
# Allowed action (`BatchSummary.actions`) of the upload.
UPLOAD_ACTION: Final = "run_upload"
# Allowed action of choosing in the review (`resolve_review`).
RESOLVE_ACTION: Final = "resolve_review"
# Allowed action of removing files from the job.
EXCLUDE_ACTION: Final = "exclude_items"
# Allowed action of checking the files in review.
REVIEW_ACTION: Final = "review_batch"
# The stages of a file's phases, the bytes sent included: the latest one is the file's phase.
PHASE_STAGES: Final = frozenset((CONVERT_AUDIO_STAGE, EXTRACT_SUBTITLE_STAGE, COPY_AUDIO_STAGE, UPLOAD_BYTES_STAGE))
# Key the tracker keeps a file's latest phase event under (not a stage).
PHASE_KEY: Final = "phase"
# Subtitle stream kind that can be extracted as text (the others are transcribed only).
TEXT_SUBTITLE: Final = "text"
# Media kind uploaded as it is, without a track choice.
AUDIO_KIND: Final = "audio"
# Path flavour whose paths are Windows paths.
WINDOWS_FLAVOR: Final = "windows"
# Separator of names and languages in one text.
LIST_SEPARATOR: Final = ", "
# Percent of a whole (the progress bar's range).
PERCENT: Final = 100

# Column of the review tables' Remove tick box.
TICK_COLUMN: Final = 0
# Column of the file's name.
FILE_COLUMN: Final = 1
# Column of the file's folder below the job's folder.
FOLDER_COLUMN: Final = 2
# Column of the transcription's language.
LANGUAGE_COLUMN: Final = 3
# Column of the choice (a combo box; empty for a file that needs attention).
CHOICE_COLUMN: Final = 4
# Column of the row's status: changed and not applied, a choice missing, or the file's problem.
STATUS_COLUMN: Final = 5
# Column of what the file holds (its subtitle streams or audio tracks).
DETAILS_COLUMN: Final = 6
# Columns of a review table elided in the middle: the file's name and its folder.
MIDDLE_COLUMNS: Final = frozenset((FILE_COLUMN, FOLDER_COLUMN))
