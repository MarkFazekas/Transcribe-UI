"""What step 3 shows of a job's upload: the file it is at, that file's phase, and the outcome (requirements T7).

Qt-free. From the upload tracker's status (`gui/review/uploads.py`): line 1 the file being
uploaded and how many are done (a bar by files); line 2 its phase, "Extracting audio…" and the
other unmeasured phases with a busy bar, the bytes sent with a bar; then the outcome once the
upload answered, or why it stopped.
"""

from dataclasses import dataclass
from pathlib import PurePath

from transcribe_ui.api.classes import ProgressEvent
from transcribe_ui.gui.feedback import ErrorView
from transcribe_ui.gui.review.uploads import UploadStatus
from transcribe_ui.gui.selection.display import size_text
from transcribe_ui.gui.texts import activity_state_text
from transcribe_ui.gui.upload.constants import PERCENT
from transcribe_ui.i18n.catalog import ntr, tr
from transcribe_ui.i18n.formats import format_number
from transcribe_ui.upload.constants import (
    CONVERT_AUDIO_STAGE,
    COPY_AUDIO_STAGE,
    EXTRACT_SUBTITLE_STAGE,
    ITEMS_IN_REVIEW_OUTCOME,
    UPLOAD_BYTES_STAGE,
)


@dataclass(frozen=True)
class UploadLines:
    """Step 3's texts and bars."""

    state: str
    # The upload runs: the two progress lines keep their space.
    running: bool
    file_line: str
    # Files done and their total (None: no bar yet).
    files_done: int
    files_total: int | None
    phase_line: str
    # The phase's share done in percent; None: a busy bar; hidden while `phase_line` is "".
    phase_percent: int | None
    can_stop: bool
    error: ErrorView | None


def _file_line(status: UploadStatus) -> tuple[str, int, int | None]:
    started = status.started
    if started is None or started.total is None or started.path is None:
        return tr("Preparing the upload…"), 0, None
    numbers = {
        "number": format_number(started.completed + 1),
        "total": format_number(started.total),
        "name": PurePath(started.path).name,
    }
    return tr("File {number} of {total}: {name}").format_map(numbers), started.completed, started.total


def _phase_line(phase: ProgressEvent | None) -> tuple[str, int | None]:
    if phase is None:
        return "", None
    if phase.stage == UPLOAD_BYTES_STAGE and phase.total:
        sent = {"sent": size_text(phase.completed), "size": size_text(phase.total)}
        percent = phase.completed * PERCENT // phase.total
        return tr("Uploading: {sent} of {size}").format_map(sent), percent
    texts = {
        CONVERT_AUDIO_STAGE: tr("Extracting audio…"),
        EXTRACT_SUBTITLE_STAGE: tr("Extracting subtitles…"),
        COPY_AUDIO_STAGE: tr("Copying in the cloud…"),
    }
    return texts.get(phase.stage, ""), None


def _outcome(status: UploadStatus) -> str:
    finished = status.finished
    entry = status.entry
    if entry.state != "finished" or finished is None:
        if entry.error is None:
            return activity_state_text(entry.state)
        return entry.error.message
    if finished.outcome == ITEMS_IN_REVIEW_OUTCOME:
        count = len(finished.items_in_review)
        text = ntr(
            "{count} file went back to the check (it changed, or needs a choice).",
            "{count} files went back to the check (they changed, or need a choice).",
            count,
        )
        return text.format(count=format_number(count))
    texts = {
        "ready": tr("Upload complete: the job is ready for transcription."),
        "transcribed": tr("Done: the embedded subtitles are extracted and ready to download."),
    }
    return texts.get(finished.outcome, activity_state_text(entry.state))


def upload_lines(status: UploadStatus | None, *, complete: bool = False) -> UploadLines:
    """Return what step 3 shows of the job's upload (None: no upload ran in this session).

    `complete`: the job's summary is past the upload (ready, transcribed, downloaded, ...).
    """
    if status is None:
        idle = tr("The upload is not running; resume it any time. It continues where it stopped.")
        return UploadLines(
            tr("The upload is complete.") if complete else idle,
            running=False,
            file_line="",
            files_done=0,
            files_total=None,
            phase_line="",
            phase_percent=None,
            can_stop=False,
            error=None,
        )
    entry = status.entry
    running = entry.state == "running"
    file_line, done, total = "", 0, None
    if running:
        file_line, done, total = _file_line(status)
    phase_line, percent = _phase_line(status.phase) if running else ("", None)
    return UploadLines(
        state=activity_state_text(entry.state) if running else _outcome(status),
        running=running,
        file_line=file_line,
        files_done=done,
        files_total=total,
        phase_line=phase_line,
        phase_percent=percent,
        can_stop=entry.can_cancel,
        error=entry.error,
    )
