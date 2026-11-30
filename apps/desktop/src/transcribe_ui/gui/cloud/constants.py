"""Constants of the Cloud page, the start dialog and the status bar (architecture §3.1 "GUI")."""

from typing import Final, Literal

from transcribe_ui.runpod.constants import ERROR_CLOUD_UNREACHABLE
from transcribe_ui.state.constants import ERROR_RUNS_BUSY, ERROR_STATE_BUSY

# Where a status bar link leads: the Cloud page's current run or its cloud machines.
type StatusTarget = Literal["cloud", "machines"]
# A section of the Cloud page (requirements Q43): the current run (the page's own entry), the
# earlier runs, other computers' jobs and the cloud machines (each an entry below Cloud).
type CloudSection = Literal["run", "history", "others", "machines"]
# Where the start dialog is: closed, planning, showing a plan, starting the machine, or done.
type StartPhase = Literal["closed", "planning", "ready", "launching", "launched"]
# The phases of the start dialog in which a change (test mode, a GPU's box) plans again.
PLANNING_PHASES: Final[frozenset[StartPhase]] = frozenset(("planning", "ready"))
# A request of the start dialog that can fail: the plan or the launch.
type StartStep = Literal["plan", "launch"]

# Seconds between two checks of a run that is not final (requirements "Runpod control": every 5 minutes).
REFRESH_INTERVAL_S: Final = 300
# The same in milliseconds, for the timer.
REFRESH_INTERVAL_MS: Final = REFRESH_INTERVAL_S * 1000
# Milliseconds between two repaints of the remaining-time countdown and of the elapsed time and cost.
COUNTDOWN_TICK_MS: Final = 1000
# Fields of the current run repainted on each tick: the remaining time, the elapsed time, the cost so far.
CLOCK_FIELDS: Final = ("remaining", "elapsed", "cost")
# Runs the history shows (`list_runs`' default).
RUN_HISTORY_LIMIT: Final = 20
# The step of the wait for a machine in the start dialog, in seconds: whole hours (architect, 2026-11-30).
WAIT_STEP_S: Final = 3600
# Error codes of a check that are shown as "retrying" (the next check tries again), never as an error dialog.
RETRYING_CODES: Final = frozenset((ERROR_RUNS_BUSY, ERROR_STATE_BUSY, ERROR_CLOUD_UNREACHABLE))
# Details key of the launch confirmation that holds the current plan.
PLAN_DETAIL: Final = "plan"
# Channel key of the run list's loads.
LIST_KEY: Final = "runs"
# Channel key of the launch plan's loads.
PLAN_KEY: Final = "plan"
# Channel key of the launch.
LAUNCH_KEY: Final = "launch"
# Channel key of the cloud machines check.
RECONCILE_KEY: Final = "reconcile"
# Channel key of the start-up check of the credentials.
CREDENTIALS_KEY: Final = "credentials"
# Bus signal: runs changed.
RUNS_CHANGED_SIGNAL: Final = "runs_changed"
# Bus signal: delete an unknown batch's cloud data (`batch_id`).
DELETE_UNKNOWN_SIGNAL: Final = "delete_unknown_batch"
# Bus signal: open a section of the Cloud page (its `CloudSection`).
OPEN_CLOUD_SIGNAL: Final = "open_cloud"
# The Cloud page's sections in the order of the navigation; the first is the page's own entry.
CLOUD_SECTIONS: Final[tuple[CloudSection, ...]] = ("run", "history", "others", "machines")
# The section of the current run: the Cloud page's own entry.
RUN_SECTION: Final[CloudSection] = "run"
# The section of the cloud machines (the attention banner and the status bar link lead to it).
MACHINES_SECTION: Final[CloudSection] = "machines"
# The section of other computers' jobs (the download area adds it).
OTHERS_SECTION: Final[CloudSection] = "others"
# Separator of the status bar's items.
STATUS_SEPARATOR: Final = " · "
# Scale of the progress bar (the fraction times this).
PROGRESS_SCALE: Final = 1000
# Decimals of a cost in USD.
COST_DECIMALS: Final = 2
# Column of the cloud machines table that takes the width the others leave (the machine's name).
MACHINE_STRETCH_COLUMN: Final = 1
# Column of the cloud machines table with a machine's stop button.
MACHINE_ACTION_COLUMN: Final = 5
# Column of the run history that takes the width the others leave (the outcome).
HISTORY_STRETCH_COLUMN: Final = 3
# Column of the run history with a run's buttons (its worker log, its GPU report).
HISTORY_ACTION_COLUMN: Final = 7
# Column of the jobs table of the start dialog that takes the width the others leave (the job).
PLAN_STRETCH_COLUMN: Final = 0
# Column of the jobs table of the start dialog with "Delete from cloud".
PLAN_ACTION_COLUMN: Final = 5
# Separates the languages of a job in the download menu.
LANGUAGE_LIST_SEPARATOR: Final = ", "
