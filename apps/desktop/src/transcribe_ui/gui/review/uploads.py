"""The jobs' uploads in the activity panel (architecture §3.1 "GUI" "Review and upload").

Qt-free. Start upload on the check (step 2) and Resume upload on step 3 (and the `run_upload` signal)
start `run_upload` here; it runs in the activity panel (one per job), whose Cancel and
Resume work as for every long request: a cancelled upload is shown as stopped, and Resume sends
the same request again, which continues from the steps already recorded (§3.3 "Upload").

The tracker follows its entries in the panel: the file being uploaded (`upload_file`), the phase
it is in (extracting a subtitle, converting or copying its audio, sending its bytes) and the files
done, each tagged with the call it came from, so a Resume shows only its own progress. Its listeners hear only about the job that changed. A finished upload emits
`batches_changed`; files it sent back to review (their source changed) are named in the status bar.
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from transcribe_ui.api.classes import ProgressEvent, Response
from transcribe_ui.gui.activity import Activity, ActivityEntry
from transcribe_ui.gui.constants import BATCHES_CHANGED_SIGNAL
from transcribe_ui.gui.executor import CallHandle
from transcribe_ui.gui.job_names import JobLabel, same_id
from transcribe_ui.gui.review.commands import ReviewOutlet
from transcribe_ui.gui.review.constants import PHASE_KEY, PHASE_STAGES
from transcribe_ui.i18n.catalog import ntr, tr
from transcribe_ui.upload.classes import RunUploadRequest
from transcribe_ui.upload.constants import UPLOAD_FILE_STAGE, UPLOAD_ITEM_STAGE
from transcribe_ui.upload.responses import RunUploadResponse

# Told the id of the job whose upload changed.
type UploadListener = Callable[[str], None]


@dataclass(frozen=True)
class UploadStatus:
    """A job's upload as its step 3 shows it."""

    entry: ActivityEntry
    # The latest progress of the entry's current call: after a file, the file being uploaded, and
    # its phase (the latest of its phase events, `upload_bytes` included).
    files: ProgressEvent | None
    started: ProgressEvent | None
    phase: ProgressEvent | None
    # The answer of the upload that finished last (None while one runs, or after a failure).
    finished: RunUploadResponse | None


@dataclass(frozen=True)
class _Seen:
    state: str
    event: ProgressEvent | None
    call: CallHandle | None


# The latest progress events per job and stage (`PHASE_KEY` for a file's phase), with the call each came from.
type KeptEvents = dict[tuple[str, str], tuple[CallHandle | None, ProgressEvent]]


def _note(events: KeptEvents, upload: tuple[str, ActivityEntry], event: ProgressEvent) -> None:
    """Keep the event: a file's start or end ends the phase of the file before; a phase event is the phase."""
    batch_id, entry = upload
    kept = (entry.call, event)
    if event.stage in PHASE_STAGES:
        events[batch_id, PHASE_KEY] = kept
        return
    events[batch_id, event.stage] = kept
    if event.stage in {UPLOAD_ITEM_STAGE, UPLOAD_FILE_STAGE}:
        events.pop((batch_id, PHASE_KEY), None)


def _latest(events: KeptEvents, upload: tuple[str, ActivityEntry], stage: str) -> ProgressEvent | None:
    """Return the latest event of `stage` of the upload's current call while it runs (None: none)."""
    batch_id, entry = upload
    kept = events.get((batch_id, stage))
    if kept is None or entry.state != "running":
        return None
    call, event = kept
    return event if call is entry.call else None


class UploadTracker:
    """Starts the jobs' uploads in the activity panel and follows their progress."""

    def __init__(self, activity: Activity, outlet: ReviewOutlet, label: JobLabel = same_id) -> None:
        """Start uploads in `activity`; `batches_changed` and status messages go to `outlet`; jobs are named by `label`."""
        self._activity = activity
        self._outlet = outlet
        self._label = label
        self._entries: dict[str, ActivityEntry] = {}
        self._seen: dict[str, _Seen] = {}
        self._events: KeptEvents = {}
        self._finished: dict[str, RunUploadResponse] = {}
        self._listeners: list[UploadListener] = []
        activity.subscribe(self._activity_changed)

    def subscribe(self, listener: UploadListener) -> None:
        """Call `listener` with a job's id each time its upload changes."""
        self._listeners.append(listener)

    def start(self, batch_id: str) -> bool:
        """Start (or resume) a job's upload; False when it already runs (the status bar says so)."""
        request = RunUploadRequest(action="run_upload", batch_id=batch_id)
        job = self._label(batch_id)
        title = tr("Upload of job {job}").format(job=job)
        entry = self._activity.start(request, title, partial(self._done, batch_id))
        if entry is None:
            self._outlet.show_status(tr("The upload of job {job} is already running.").format(job=job))
            return False
        self._entries[batch_id] = entry
        self._finished.pop(batch_id, None)
        self._activity_changed()
        return True

    def busy(self, batch_id: str) -> bool:
        """Return whether a job's upload is queued or running."""
        entry = self._entries.get(batch_id)
        return entry is not None and entry.can_cancel

    def cancel(self, batch_id: str) -> None:
        """Cancel a job's upload (it stops between two steps; Resume continues)."""
        entry = self._entries.get(batch_id)
        if entry is not None:
            self._activity.cancel(entry)

    def status(self, batch_id: str) -> UploadStatus | None:
        """Return a job's upload as the review page shows it, or None when it has none in this session."""
        entry = self._entries.get(batch_id)
        if entry is None:
            return None
        return UploadStatus(
            entry=entry,
            files=_latest(self._events, (batch_id, entry), UPLOAD_ITEM_STAGE),
            started=_latest(self._events, (batch_id, entry), UPLOAD_FILE_STAGE),
            phase=_latest(self._events, (batch_id, entry), PHASE_KEY),
            finished=self._finished.get(batch_id),
        )

    def finished(self, batch_id: str) -> RunUploadResponse | None:
        """Return the answer of the job's upload that finished last in this session (None: none, or one runs)."""
        return self._finished.get(batch_id)

    def _activity_changed(self) -> None:
        """Note what changed in the tracked entries (each progress event comes with one change)."""
        changed = []
        for batch_id, entry in self._entries.items():
            seen = _Seen(entry.state, entry.last_event, entry.call)
            if seen == self._seen.get(batch_id):
                continue
            self._seen[batch_id] = seen
            event = entry.last_event
            if event is not None:
                _note(self._events, (batch_id, entry), event)
            changed.append(batch_id)
        for batch_id in changed:
            self._notify(batch_id)

    def _done(self, batch_id: str, response: Response) -> None:
        if isinstance(response, RunUploadResponse):
            self._finished[batch_id] = response
            count = len(response.items_in_review)
            if count:
                text = ntr(
                    "Job {job}: {count} file is back in review.",
                    "Job {job}: {count} files are back in review.",
                    count,
                )
                job = self._label(batch_id)
                self._outlet.show_status(text.format(job=job, count=count))
        # Also after a stop or a failure: the steps recorded so far changed the job.
        self._outlet.emit(BATCHES_CHANGED_SIGNAL, (batch_id,))
        self._notify(batch_id)

    def _notify(self, batch_id: str) -> None:
        for listener in list(self._listeners):
            listener(batch_id)
