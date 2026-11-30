"""What one refresh did with one run (`runs/refreshing.py`, `runs/multi_queue.py`), and its worker report read."""

from dataclasses import dataclass

from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.runs.cloud import LazyStore
from transcribe_ui.runs.worker import WorkerReport, read_worker

# A worker report as read (None: none, or not read) and the R2 error that kept it from being read.
type Report = tuple[WorkerReport | None, DomainError | None]


@dataclass(frozen=True)
class Refreshed:
    """One run after its refresh: the worker's report, a deadline stop that does not show yet, an R2 failure."""

    run_id: str
    worker: WorkerReport | None
    stop_error: str | None = None
    # The error to raise once every run was handled: R2 (or its credentials) kept the worker report
    # from being read, or the deadline stop's Runpod call failed.
    failure: DomainError | None = None
    # Whether R2 was read for the worker report (False: not followed that far, or R2 failed).
    read: bool = False


def read_report(store: LazyStore, run_id: str) -> Report:
    """Return the run's worker report, or the R2 (or R2 credentials) error that kept it from being read.

    Raises:
        CancelledError: The request was cancelled.
    """
    try:
        return read_worker(store.get(), run_id), None
    except CancelledError:
        raise
    except DomainError as error:
        return None, error
