"""Constants of the jobs list and the job page (architecture §3.1 "GUI")."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final, Literal

from transcribe_ui.gui.steps.constants import StepKey

# A button of the job page; the allowed actions (`BatchSummary.actions`) decide which ones show.
type JobButtonKey = Literal[
    "edit_selection",
    "continue_review",
    "delete",
    "review",
    "upload",
    "download",
    "retry",
    "cleanup_audio",
    "cleanup_everything",
    "hide",
    "show",
]

# A set of the job page's buttons.
type ButtonSet = frozenset[JobButtonKey]
# A set of columns of a table, by index.
type ColumnSet = frozenset[int]

# The button of the review step, which serves `review_batch` and `resolve_review`.
REVIEW_BUTTON: Final[JobButtonKey] = "review"
# The button of the download dialog, which serves every download action.
DOWNLOAD_BUTTON: Final[JobButtonKey] = "download"
# The button of each allowed action, in the order of the actions. Several actions can share one
# button (the review and the downloads); `exclude_items` has none here (the review page offers it).
ACTION_BUTTONS: Final[Mapping[str, JobButtonKey]] = MappingProxyType(
    {
        "edit_batch": "edit_selection",
        "start_review": "continue_review",
        "delete_batch": "delete",
        "review_batch": REVIEW_BUTTON,
        "resolve_review": REVIEW_BUTTON,
        "run_upload": "upload",
        "plan_download": DOWNLOAD_BUTTON,
        "run_download": DOWNLOAD_BUTTON,
        "export_custom_plan": DOWNLOAD_BUTTON,
        "import_custom_plan": DOWNLOAD_BUTTON,
        "create_retry_batch": "retry",
        "cleanup_audio": "cleanup_audio",
        "cleanup_everything": "cleanup_everything",
        "hide_batch": "hide",
        "show_batch": "show",
    },
)
# Buttons that only emit their bus signal (`gui/signals.py`) with the batch id, and that signal's name.
SIGNAL_BUTTONS: Final[Mapping[JobButtonKey, str]] = MappingProxyType(
    {
        "edit_selection": "edit_selection",
        REVIEW_BUTTON: "open_review",
        "upload": "run_upload",
        DOWNLOAD_BUTTON: "open_download",
    },
)
# Cleanup buttons and the scope their `clean_up` signal carries.
CLEANUP_BUTTONS: Final[Mapping[JobButtonKey, str]] = MappingProxyType(
    {"cleanup_audio": "audio", "cleanup_everything": "everything"},
)
# The job's maintenance buttons, which follow the results: on the transcription (a job whose results
# are not all in, or whose step 5 cannot open yet) and on the download.
RESULT_BUTTONS: Final[ButtonSet] = frozenset((DOWNLOAD_BUTTON, "retry", *CLEANUP_BUTTONS, "hide", "show"))
# The job's buttons each step of the job page shows besides the flow's Back and primary (plan m8
# §M8.14): the files Edit selection and Delete; the transcription and the download the results'.
STEP_BUTTONS: Final[Mapping[str, ButtonSet]] = MappingProxyType(
    {
        "files": frozenset(("edit_selection", "delete", "show")),
        "transcription": RESULT_BUTTONS,
        "download": RESULT_BUTTONS,
    },
)
# Buttons kept apart from the others on the action row (they delete something).
DESTRUCTIVE_BUTTONS: Final[frozenset[str]] = frozenset(("delete", *CLEANUP_BUTTONS))
# Buttons the jobs list offers for the selected job.
LIST_BUTTONS: Final[frozenset[JobButtonKey]] = frozenset(("hide", "show"))
# Signal that retries jobs (`batch_id`, the ticked jobs as a tuple of `RetryJob`).
RETRY_SIGNAL: Final = "retry_jobs"
# Signal that cleans up a batch's cloud data (`batch_id`, the scope).
CLEAN_UP_SIGNAL: Final = "clean_up"
# Signal that opens a batch's review step (`batch_id`).
OPEN_REVIEW_SIGNAL: Final = "open_review"
# Signal that opens a job page (`batch_id`).
OPEN_JOB_SIGNAL: Final = "open_job"
# Signal that opens a step of a job (`batch_id`, the step; "" for its current step).
OPEN_STEP_SIGNAL: Final = "open_step"
# The step the job page moves on to after an upload, by the outcome of the upload (requirements Q41).
ADVANCE_AFTER_UPLOAD: Final[Mapping[str, StepKey]] = MappingProxyType(
    {"ready": "transcription", "transcribed": "download", "items_in_review": "check"},
)
# Signal that opens the jobs list.
OPEN_JOBS_SIGNAL: Final = "open_jobs"
# Channel key of the jobs list's loads (a new load replaces the previous one).
LIST_KEY: Final = "jobs_list"
# Channel key of the job page's loads.
PAGE_KEY: Final = "job_page"
# Separator of the languages and the labels in one cell.
CELL_SEPARATOR: Final = ", "
# Column of the job page's table that holds the Retry tick box.
RETRY_COLUMN: Final = 0
# Column of the job page's table with the file's name (elided in the middle).
FILE_COLUMN: Final = 1
# Column of the job page's table with the file's path: elided in the middle, it takes the width the others leave.
PATH_COLUMN: Final = 8
# Column of the job page's table with the transcription's status.
STATUS_COLUMN: Final = 4
# Column of the job page's table with the reason of a failure.
REASON_COLUMN: Final = 5
# Column of the job page's table with the file's status.
FILE_STATUS_COLUMN: Final = 6
# Column of the job page's table with the file's problem.
PROBLEM_COLUMN: Final = 7
# The job page's columns each step hides: the files show no results, the transcription no Retry.
HIDDEN_COLUMNS: Final[Mapping[str, ColumnSet]] = MappingProxyType(
    {
        "files": frozenset((RETRY_COLUMN, STATUS_COLUMN, REASON_COLUMN)),
        "transcription": frozenset((RETRY_COLUMN, FILE_STATUS_COLUMN, PROBLEM_COLUMN)),
    },
)
# Column of the jobs list with the job's notes: it takes the width the others leave.
NOTES_COLUMN: Final = 8
# Seconds in a minute (a media moment as `m:ss`).
SECONDS_PER_MINUTE: Final = 60
# Minutes in an hour (a media moment as `h:mm:ss`).
MINUTES_PER_HOUR: Final = 60
# Decimals of a compression ratio shown in the careful advice.
RATIO_DECIMALS: Final = 1
