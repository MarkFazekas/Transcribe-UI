"""What the frontends show of a multi-queue run and of a run's kept files (plans/secure-gpus.md §5a).

The GPUs its queued pods still wait for, one line per release with its state, and the files kept
in the user log dir: the worker log and the GPU reports (each shown only while the file exists).
"""

from datetime import datetime
from pathlib import Path

from transcribe_ui.runs.payloads import ReleasedRecord, RunPayload, gpu_display_name
from transcribe_ui.runs.queue_records import waiting
from transcribe_ui.runs.responses import HandoffState, RunHandoff
from transcribe_ui.runs.worker_logs import worker_log_path

# A run's kept worker log (None: none kept) and its kept GPU reports.
type KeptFiles = tuple[str | None, tuple[str, ...]]


def queued_gpu_names(payload: RunPayload) -> tuple[str, ...]:
    """Return the display names of the GPUs the run's queued pods still wait for, in the plan's order (no repeats)."""
    names = [gpu_display_name(entry.gpu_type_id) for entry in waiting(payload.queued_pods)]
    known = [name for name in names if name is not None]
    return tuple(dict.fromkeys(known))


def handoffs(payload: RunPayload, *, final: bool) -> tuple[RunHandoff, ...]:
    """Return each release of the run in claim order with its state.

    `moved`: a later claimant took the run (the next release's, else the run's claimant);
    `waiting`: none did yet and the run is open (its queued pods may still deploy); `ended`: the
    run is final and nothing took over.
    """
    claimants = [(entry.claimed_at, _released_gpu(entry)) for entry in payload.released]
    current = _current_claimant(payload)
    if current is not None:
        claimants.append(current)
    unmoved: HandoffState = "ended" if final else "waiting"
    shown = []
    for entry in payload.released:
        later = [name for moment, name in claimants if moment > entry.claimed_at]
        moved = RunHandoff(gpu_name=_released_gpu(entry), reason=entry.reason, state=unmoved)
        if later:
            moved = moved.model_copy(update={"state": "moved", "moved_to": later[0]})
        shown.append(moved)
    return tuple(shown)


def _released_gpu(entry: ReleasedRecord) -> str | None:
    return gpu_display_name(entry.gpu_type_id, entry.gpu_name)


def _current_claimant(payload: RunPayload) -> tuple[datetime, str | None] | None:
    """Return when the run's claimant claimed and its GPU's display name; None without a claimant."""
    claimed_at = payload.claimed_at
    if claimed_at is None:
        return None
    claimed_type = payload.pod_gpu_type_id(payload.claimed_pod_id) or payload.gpu_type_id
    return claimed_at, gpu_display_name(claimed_type, payload.claimed_gpu)


def kept_files(log_dir: Path, run_id: str, payload: RunPayload) -> KeptFiles:
    """Return the run's kept worker log and GPU reports, once its objects were collected, while each file exists."""
    if not payload.objects_collected:
        return None, ()
    log = worker_log_path(log_dir, run_id)
    reports = [path for path in payload.gpu_reports if Path(path).is_file()]
    kept_log = str(log) if log.is_file() else None
    return kept_log, tuple(reports)
