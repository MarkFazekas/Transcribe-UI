"""Constants of the job's steps: the step header and the job flow (plan m8 §M8.14; at the window's bottom since M8.12)."""

from typing import Final, Literal

from transcribe_ui.batches.responses import BatchStage

# Where a step stands for a job: before the job's stage, the job's stage, or after it.
type StepState = Literal["done", "current", "upcoming"]
# A step of the guided flow, by its `BatchStage` code (the stage `done` is past all of them).
type StepKey = Literal["files", "check", "upload", "transcription", "download"]
# The one next-step action of a step page (`gui/steps/flow.py`): continue to the check, start or
# resume the upload, start the transcription (the start dialog), open the run that covers the
# job, download the subtitles, or only move on to the next step.
type PrimaryKey = Literal[
    "continue_review",
    "start_upload",
    "resume_upload",
    "start_transcription",
    "open_run",
    "download",
    "next",
]

# The steps of the guided flow in order (the stage `done` is past all of them).
STEPS: Final[tuple[StepKey, ...]] = ("files", "check", "upload", "transcription", "download")
# The first step: a job not created yet is there.
FIRST_STEP: Final[StepKey] = "files"
# The check: entering it checks the files again (the review page's `review_batch`).
CHECK_STEP: Final[StepKey] = "check"
# The step of the audio extraction and the upload.
UPLOAD_STEP: Final[StepKey] = "upload"
# The step of the cloud transcription.
TRANSCRIPTION_STEP: Final[StepKey] = "transcription"
# The step of the download: a finished job lands there.
DOWNLOAD_STEP: Final[StepKey] = "download"
# The stage past every step: a finished job.
DONE_STAGE: Final[BatchStage] = "done"
# Batch phase of an upload that started (the primary of step 2 then resumes it).
UPLOADING_PHASE: Final = "uploading"
# Batch phases of a finished job: the sidebar lists the others (requirements Q37).
FINISHED_PHASES: Final = frozenset(("downloaded", "cleaned"))
# Allowed action (`BatchSummary.actions`) of the upload.
UPLOAD_ACTION: Final = "run_upload"
# Allowed action of moving a composing job on to its check.
START_REVIEW_ACTION: Final = "start_review"
# Allowed action of the download (the plan of the download dialog).
DOWNLOAD_ACTION: Final = "plan_download"
# Label of a job uploaded from another computer: its check and upload happened there.
ADOPTED_LABEL: Final = "adopted"
# Label of a job whose subtitles can be downloaded (also while the run still transcribes).
SUBTITLES_READY_LABEL: Final = "subtitles_ready"
# Label of an uploaded job the current run does not cover: it waits for that run to end.
WAITS_LABEL: Final = "waits_for_current_run"
# Label of an upload that started and is not finished.
UPLOAD_UNFINISHED_LABEL: Final = "upload_unfinished"
# Shown before the title of a step that is done.
DONE_MARK: Final = "✓"
# The least a step's title shows while its share of the width is too narrow (wider: the full title).
TITLE_LEAST_TEXT: Final = "✓ 1. …"
# Height of a step's track (the bar above its title), in pixels.
TRACK_HEIGHT: Final = 4
# Corner radius of a track, in pixels.
TRACK_RADIUS: Final = 2.0
# Contrast the track of a done or current step keeps against the window (WCAG 2.2 1.4.11, non-text).
TRACK_CONTRAST: Final = 3.0
# Step by which that track's accent is mixed towards the window's text until it has `TRACK_CONTRAST`.
TRACK_STEP: Final = 0.05
# Share of the window's text mixed into the window's colour for the track of an upcoming step.
UPCOMING_SHARE: Final = 0.25
# Space between a track and its title, in pixels.
TRACK_GAP: Final = 4
