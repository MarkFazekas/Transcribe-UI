"""What the frontends show of a multi-queue run and of a run's kept files (plans/secure-gpus.md §5a).

The GPUs its queued pods still wait for, the GPUs that failed before any pod claimed the run, and
the files kept in the user log dir: the worker log and the GPU reports (each shown only while
the file exists).
"""

from pathlib import Path

from transcribe_ui.runs.payloads import RunPayload, gpu_display_name
from transcribe_ui.runs.queue_records import waiting
from transcribe_ui.runs.responses import FailedGpu
from transcribe_ui.runs.worker_logs import worker_log_path

# A run's kept worker log (None: none kept) and its kept GPU reports.
type KeptFiles = tuple[str | None, tuple[str, ...]]


def queued_gpu_names(payload: RunPayload) -> tuple[str, ...]:
    """Return the display names of the GPUs the run's queued pods still wait for, in the plan's order (no repeats)."""
    names = [gpu_display_name(entry.gpu_type_id) for entry in waiting(payload.queued_pods)]
    known = [name for name in names if name is not None]
    return tuple(dict.fromkeys(known))


def failed_gpus(payload: RunPayload) -> tuple[FailedGpu, ...]:
    """Return the GPUs that failed before any pod claimed the run, in order, with why."""
    shown = []
    for entry in payload.failed_pods:
        gpu = gpu_display_name(entry.gpu_type_id, entry.diagnostic.gpu_name)
        shown.append(FailedGpu(gpu_name=gpu, reason=entry.reason))
    return tuple(shown)


def kept_files(log_dir: Path, run_id: str, payload: RunPayload) -> KeptFiles:
    """Return the run's kept worker log and GPU reports, once its objects were collected, while each file exists."""
    if not payload.objects_collected:
        return None, ()
    log = worker_log_path(log_dir, run_id)
    reports = [path for path in payload.gpu_reports if Path(path).is_file()]
    kept_log = str(log) if log.is_file() else None
    return kept_log, tuple(reports)
