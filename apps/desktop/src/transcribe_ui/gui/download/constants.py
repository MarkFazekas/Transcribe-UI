"""Constants of the download dialog (architecture §3.1 "GUI" "Download")."""

from typing import Final, Literal

from transcribe_ui.placement.classes import PlacementOutcome

# What the strategy chooser of the dialog offers: the four placement strategies and the custom plan.
type StrategyChoice = Literal["next_to_media", "mirror", "flat", "flat_with_folders", "custom"]
# How `flat_with_folders` picks the folders joined into the names: the closest ones, or chosen levels.
type FolderMode = Literal["count", "levels"]

# The strategy that places each subtitle next to its media file (needs no output folder).
NEXT_TO_MEDIA: Final[StrategyChoice] = "next_to_media"
# The strategy that keeps the original folders below the output folder (the default for another computer's job).
MIRROR: Final[StrategyChoice] = "mirror"
# The strategy that joins folder names into the names (folder count or levels).
FLAT_WITH_FOLDERS: Final[StrategyChoice] = "flat_with_folders"
# The choice of an exported, edited and imported custom plan.
CUSTOM: Final[StrategyChoice] = "custom"
# The strategy chooser's entries, in order.
STRATEGY_CHOICES: Final[tuple[StrategyChoice, ...]] = (NEXT_TO_MEDIA, MIRROR, "flat", FLAT_WITH_FOLDERS, CUSTOM)
# Folder mode of the closest folders (`folder_count`).
FOLDER_COUNT_MODE: Final[FolderMode] = "count"
# Folder mode of explicitly chosen levels (`folder_levels`).
FOLDER_LEVELS_MODE: Final[FolderMode] = "levels"
# How long the plan waits for the next folder count step or level tick, in milliseconds.
PLAN_DELAY_MS: Final = 250
# Largest folder count the dialog offers (a count past a file's depth keeps all of its folders).
MAX_FOLDER_COUNT: Final = 99

# The step of the step header the download dialog is (the `download` stage).
DOWNLOAD_STEP: Final = "download"

# Margins of the layout of the dialog (left, top, right, bottom), in pixels.
DIALOG_MARGINS: Final = (11, 11, 11, 11)

# Channel key of the settings load that pre-fills the dialog.
SETTINGS_KEY: Final = "settings"
# Channel key of the batch load (the step header's stage).
BATCH_KEY: Final = "batch"
# Channel key of the first opening's batch load, whose labels the first choices follow (another computer's job).
FIRST_BATCH_KEY: Final = "first_batch"
# Channel key of the plan load: `plan_download`, or the `check_only` import of a custom plan.
PLAN_KEY: Final = "plan"
# Channel key of the custom plan export.
EXPORT_KEY: Final = "export"
# First part of the activity key of a batch's download (`run_download` or the custom plan's import).
ACTIVITY_KEY: Final = "download"
# Action signal the download dialog handles (`batch_id`).
OPEN_DOWNLOAD_SIGNAL: Final = "open_download"
# Channel key of the list of the cloud's jobs (other computers' jobs).
CLOUD_JOBS_KEY: Final = "cloud_jobs"
# File name suggested for an exported custom plan (`{batch_id}`: the job's id).
PLAN_FILE_NAME: Final = "subtitle-plan-{batch_id}.json"
# Separator of the reasons in one cell.
CELL_SEPARATOR: Final = " "
# Separator of the parts of a summary line and of a level's folder names.
LIST_SEPARATOR: Final = ", "
# Outcomes the summary line counts as skipped.
SKIPPED_OUTCOMES: Final[tuple[PlacementOutcome, ...]] = (
    "skip_existing",
    "skip_folder_missing",
    "skip_empty",
    "skip_failed",
)
# Column of the download plan that takes the width the others leave (the subtitle's folder).
PLAN_FOLDER_COLUMN: Final = 3
# Columns of the download plan elided in the middle: the file, the subtitle file and the folder.
PLAN_MIDDLE_COLUMNS: Final = frozenset((0, 2, 3))
# Column of the failures table that takes the width the others leave (what went wrong).
FAILURE_PROBLEM_COLUMN: Final = 0
# Columns of the failures table elided in the middle: the subtitle file.
FAILURE_MIDDLE_COLUMNS: Final = frozenset((1,))
# Column of the other computers' jobs table that takes the width the others leave (the job's status).
OTHERS_STATUS_COLUMN: Final = 3
