"""The primary of a job's current step: its one next-step action (plan m8 §M8.14; requirements T2, T5).

Qt-free; part of the job flow (`gui/steps/flow.py`, which has the state table). From the job's
summary and what the window knows: Continue to review, Start upload (Resume upload once the
upload started), Resume upload on step 3 unless this window uploads the job, Start
transcription... (disabled while the job waits for the current run), Open the run while a live
run covers the job, Download while subtitles can be downloaded.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from transcribe_ui.batches.responses import BatchSummary
from transcribe_ui.gui.steps.constants import (
    DOWNLOAD_ACTION,
    START_REVIEW_ACTION,
    UPLOAD_ACTION,
    UPLOADING_PHASE,
    WAITS_LABEL,
    PrimaryKey,
    StepKey,
)
from transcribe_ui.i18n.catalog import tr

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True)
class Primary:
    """The one next-step button of a step page: what it does, its text, and why it waits when disabled."""

    key: PrimaryKey
    label: str
    enabled: bool = True
    hint: str = ""


@dataclass(frozen=True)
class WindowState:
    """What the window knows of a job besides its summary."""

    # A cloud run is live (not final), so a `ready` job not waiting for it is covered by it.
    run_active: bool = False
    # This window uploads the job right now.
    upload_running: bool = False


def _check_primary(summary: BatchSummary) -> Primary:
    """Return step 2's primary: start the upload, or resume one that sent files back to review."""
    allowed = UPLOAD_ACTION in summary.actions
    hint = "" if allowed else tr("The upload can start once every file is checked and has its choices.")
    if summary.phase == UPLOADING_PHASE:
        return Primary("resume_upload", tr("Resume upload"), enabled=allowed, hint=hint)
    return Primary("start_upload", tr("Start upload"), enabled=allowed, hint=hint)


def _transcription_primary(summary: BatchSummary, window: WindowState) -> Primary:
    if WAITS_LABEL in summary.labels:
        hint = tr("The current cloud run does not include this job; start its transcription once that run ends.")
        return Primary("start_transcription", tr("Start transcription..."), enabled=False, hint=hint)
    if window.run_active:
        return Primary("open_run", tr("Open the run"))
    return Primary("start_transcription", tr("Start transcription..."))


def _upload_primary(summary: BatchSummary, window: WindowState) -> Primary | None:
    """Return step 3's primary: resume the upload, none while this window uploads the job."""
    if window.upload_running:
        return None
    return Primary("resume_upload", tr("Resume upload"), enabled=UPLOAD_ACTION in summary.actions)


def download_primary(summary: BatchSummary) -> Primary | None:
    """Return the download page's primary: Download while the job allows a download (None: it does not)."""
    return Primary("download", tr("Download")) if DOWNLOAD_ACTION in summary.actions else None


def current_primary(summary: BatchSummary | None, window: WindowState, current: StepKey | None) -> Primary | None:
    """Return the primary of the job's current step `current` (None: the step has none now)."""
    if summary is None:
        return None
    by_stage: dict[str, Callable[[], Primary | None]] = {
        "files": lambda: Primary(
            "continue_review",
            tr("Continue to review"),
            enabled=START_REVIEW_ACTION in summary.actions,
        ),
        "check": lambda: _check_primary(summary),
        "upload": lambda: _upload_primary(summary, window),
        "transcription": lambda: _transcription_primary(summary, window),
        "download": lambda: download_primary(summary),
    }
    chosen = None if current is None else by_stage.get(current)
    return None if chosen is None else chosen()
