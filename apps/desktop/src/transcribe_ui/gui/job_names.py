"""A job as the window names it: its display name, its id only where no name is known (requirements T15).

Qt-free. `job_label` is the one formatter: the job's name (the user's, else its default
`YYYYMMDD_<folder>`), or its id for a job whose name this computer does not know (another
computer's job, which the backend sends without a name); `job_tooltip` adds the id. Texts that
only have a job's id (the activity panel's titles, the cleanup's texts, the status bar's notes)
ask `JobNames`, a lookup the window keeps from every answer that carries a job's summary
(`list_batches`, `get_batch`, a rename, ...), so a renamed job shows its new name from the next
answer on. Texts made before a rename keep the name they were made with (an activity entry's
title stays as it was started), and a deleted job's name is not forgotten (it is never asked
again, and the lookup holds one short string per job).
"""

from collections.abc import Callable, Iterable

from transcribe_ui.api.classes import Request, Response
from transcribe_ui.batches.cloud_responses import AdoptCloudBatchResponse
from transcribe_ui.batches.responses import (
    BatchSummary,
    CreateBatchResponse,
    EditBatchResponse,
    ExcludeItemsResponse,
    GetBatchResponse,
    ListBatchesResponse,
    RenameBatchResponse,
    SetBatchHiddenResponse,
    StartReviewResponse,
)
from transcribe_ui.cleanup.classes import CleanupCloudResponse, CreateRetryBatchResponse
from transcribe_ui.placement.classes import (
    ExportCustomPlanResponse,
    ImportCustomPlanResponse,
    PlanDownloadResponse,
    RunDownloadResponse,
)
from transcribe_ui.upload.responses import RunUploadResponse

# Names a job by its id (`JobNames.label` in the window).
type JobLabel = Callable[[str], str]


def same_id(batch_id: str) -> str:
    """Return the job's id as its name (where no lookup is given: tests of a part alone)."""
    return batch_id


def job_label(name: str | None, batch_id: str) -> str:
    """Return how the window names a job: its name, else (another computer's job) its id."""
    return name or batch_id


def job_tooltip(name: str | None, batch_id: str) -> str:
    """Return a job's tooltip: its name with its id, or the id alone when it has no other name."""
    if not name or name == batch_id:
        return batch_id
    return f"{name} ({batch_id})"


def _batch_answer(response: Response) -> BatchSummary | None:
    """Return the summary of the batch the answer of a batch request carries (None: it carries none)."""
    if isinstance(response, CreateBatchResponse | EditBatchResponse | ExcludeItemsResponse | GetBatchResponse):
        return response.batch.summary
    if isinstance(response, StartReviewResponse | RenameBatchResponse | SetBatchHiddenResponse):
        return response.batch
    if isinstance(response, CleanupCloudResponse):
        return response.batch
    return None


def _cloud_answer(response: Response) -> BatchSummary | None:
    """Return the summary of the batch the answer of an upload, download, retry or adoption carries."""
    if isinstance(response, RunUploadResponse | CreateRetryBatchResponse | AdoptCloudBatchResponse):
        return response.batch
    if isinstance(response, PlanDownloadResponse | RunDownloadResponse):
        return response.batch
    if isinstance(response, ExportCustomPlanResponse | ImportCustomPlanResponse):
        return response.batch
    return None


def _summaries(response: Response) -> Iterable[BatchSummary]:
    """Return the job summaries an answer carries (none for most answers)."""
    if isinstance(response, ListBatchesResponse):
        return response.batches
    found = _batch_answer(response) or _cloud_answer(response)
    return () if found is None else (found,)


class JobNames:
    """The names of this computer's jobs the window has seen, by id."""

    def __init__(self) -> None:
        """Start knowing no name."""
        self._names: dict[str, str] = {}

    def note(self, _request: Request, response: Response) -> None:
        """Learn the names an answer carries (an executor's observer: it sees every answer)."""
        for summary in _summaries(response):
            self._names[summary.batch_id] = summary.name

    def label(self, batch_id: str) -> str:
        """Return the job's name if known, else its id (`job_label`)."""
        return job_label(self._names.get(batch_id), batch_id)
