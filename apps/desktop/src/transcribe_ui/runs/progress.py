"""A run as the frontends show it: stage, worker report, deadline, elapsed time, cost so far, progress.

Built from the stored run only (`refresh_status` stores the worker report, the deadline stop's
error and the refresh time; `runs/refreshing.py`), so `refresh_status` and `list_runs` show a run
the same way. The current job's batch is named as the batch is shown now (`BatchSummary.name`),
read when the run is shown, so a rename shows at once. Elapsed time counts from the pod's
creation (`createdAt`, else its first sighting) until the run ended, else until its last refresh, never until the moment of the request; the cost
so far is that time at the pod's price per hour (`cost`; `runs/elapsed.py`). The response carries
the pod's creation and the price, so a frontend can count a run that is not final on to its own
clock with the same rule. Both are estimates for the display; Runpod's own bill is what counts. The progress fields are shown as the last refresh stored them
(`runs/remaining.py`).

A final run shows nothing live: no pod status, no current job, and a worker that had not reported
its end shows `stopped`; instead it lists its covered batches whose subtitles can be downloaded
now (`batches/listing.py` `downloadable_batches`; `list_runs` only for its newest final run), the next
step after a run.
"""

from collections.abc import Mapping, Sequence

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from transcribe_ui.batches.listing import batch_names, downloadable_batches
from transcribe_ui.batches.responses import BatchSummary
from transcribe_ui.runs.constants import (
    FINAL_RUN_STATUSES,
    UNREADABLE_STATE,
    WORKER_STARTING,
    WORKER_STOPPED,
    WORKER_TRANSCRIBING,
    WORKING_STATES,
)
from transcribe_ui.runs.elapsed import cost_usd, elapsed_s
from transcribe_ui.runs.ending import desktop_deadline
from transcribe_ui.runs.handoff_progress import handoffs, kept_files, queued_gpu_names
from transcribe_ui.runs.payloads import RunPayload, StoredWorkerReport
from transcribe_ui.runs.records import load_run, payload_of, run_info
from transcribe_ui.runs.responses import RunDownload, RunInfo, RunProgress, RunStage, WorkerProgress
from transcribe_ui.state.models import RunRow
from transcribe_ui.state.store import LocalState

# A run as stored: what the frontends see of it, and its payload.
type StoredRun = tuple[RunInfo, RunPayload]
# Per final run (its id): its jobs whose subtitles can be downloaded now.
type Offered = dict[str, tuple[RunDownload, ...]]
# Batch id -> the name it is shown with, of the batches of the runs' current jobs this database knows.
type BatchNames = Mapping[str, str]


def runs_progress(state: LocalState, run_ids: Sequence[str]) -> tuple[RunProgress, ...]:
    """Return each run as stored now, in the given order."""
    with state.session() as session:
        stored = [_stored(load_run(session, run_id)) for run_id in run_ids]
        offered = _offered(session, _final_runs(stored))
        names = _current_batch_names(session, stored)
    return _shown_runs(state, stored, offered, names)


def latest_runs(state: LocalState, limit: int) -> tuple[RunProgress, ...]:
    """Return the latest runs as stored, newest first (at most `limit`)."""
    newest_first = (RunRow.created_at.desc(), RunRow.run_id.desc())
    query = select(RunRow).order_by(*newest_first).limit(limit)
    with state.session() as session:
        stored = [_stored(row) for row in session.scalars(query)]
        # Only the newest final run: the Cloud page shows no other's downloads, the history none.
        offered = _offered(session, _final_runs(stored)[:1])
        names = _current_batch_names(session, stored)
    return _shown_runs(state, stored, offered, names)


def _final_runs(stored: Sequence[StoredRun]) -> list[RunInfo]:
    return [run for run, _payload in stored if _final(run)]


def _shown_runs(
    state: LocalState,
    stored: Sequence[StoredRun],
    offered: Offered,
    names: BatchNames,
) -> tuple[RunProgress, ...]:
    """Return the runs as the frontends show them, each with the downloads `offered` for it."""
    shown = []
    for stored_run in stored:
        downloads = offered.get(stored_run[0].run_id, ())
        shown.append(_progress(state, stored_run, downloads, names))
    return tuple(shown)


def _current_batch_names(session: Session, stored: Sequence[StoredRun]) -> dict[str, str]:
    """Return the names of the known batches of the current jobs of the runs that are not final (one query)."""
    reports = [payload.worker for run, payload in stored if not _final(run)]
    currents = [report.current for report in reports if report is not None]
    return batch_names(session, {current.batch_id for current in currents if current is not None})


def _offered(session: Session, final_runs: Sequence[RunInfo]) -> Offered:
    """Return, per final run, its covered batches whose subtitles can be downloaded now, in the run's order."""
    covered: set[str] = set()
    for final_run in final_runs:
        covered.update(final_run.covered_batch_ids)
    summaries = downloadable_batches(session, covered)
    return {run.run_id: _downloads(run, summaries) for run in final_runs}


def _final(run: RunInfo) -> bool:
    return run.status in FINAL_RUN_STATUSES


def _downloads(run: RunInfo, summaries: Mapping[str, BatchSummary]) -> tuple[RunDownload, ...]:
    """Return the run's covered batches among `summaries`, in the run's order."""
    shown = [summaries[batch] for batch in run.covered_batch_ids if batch in summaries]
    return tuple(_download(summary) for summary in shown)


def _download(summary: BatchSummary) -> RunDownload:
    return RunDownload(
        batch_id=summary.batch_id,
        name=summary.name,
        created_at=summary.created_at,
        files=summary.items,
        languages=summary.languages,
    )


def _stored(row: RunRow) -> StoredRun:
    return run_info(row), payload_of(row)


def _progress(
    state: LocalState,
    stored: StoredRun,
    downloads: tuple[RunDownload, ...],
    names: BatchNames,
) -> RunProgress:
    """Return the run as the frontends show it (the log is looked for on disk, outside any transaction).

    `downloads`: the run's jobs whose subtitles can be downloaded now (only a final run has any);
    `names`: the names of the current jobs' batches.
    """
    run, payload = stored
    final = _final(run)
    until = payload.ended_at or payload.refreshed_at
    elapsed = elapsed_s(payload.pod_created_at, until)
    price = payload.price_per_hour_usd
    worker_log, reports = kept_files(state.paths.log_dir, run.run_id, payload)
    return RunProgress(
        run=run,
        stage=_stage(run, payload.worker),
        pod_status=None if final else payload.pod_status,
        worker=_shown(payload.worker, names, final=final),
        first_running_at=payload.first_running_at,
        deadline=desktop_deadline(payload),
        pod_created_at=payload.pod_created_at,
        elapsed_s=elapsed,
        price_per_hour_usd=price,
        cost_so_far_usd=cost_usd(elapsed, price),
        gpu_name=payload.gpu_name(),
        refreshed_at=payload.refreshed_at,
        elapsed_until=None if elapsed is None else until,
        ended_at=payload.ended_at,
        end_reason=payload.end_reason,
        stop_error=payload.stop_error,
        worker_log=worker_log,
        progress_fraction=payload.progress_fraction,
        remaining_estimate_s=payload.remaining_estimate_s,
        remaining_measured=payload.remaining_measured,
        estimated_finish_at=payload.estimated_finish_at,
        downloadable_batches=downloads,
        queued_gpu_names=() if final else queued_gpu_names(payload),
        handoffs=handoffs(payload, final=final),
        gpu_reports=reports,
    )


def _shown(stored: StoredWorkerReport | None, names: BatchNames, *, final: bool) -> WorkerProgress | None:
    """Return the stored report as the frontends show it; one that no longer fits shows as unreadable.

    The current job's batch is named from `names` (none for a batch this database does not know).
    Of a final run: no current job, and a worker still at work in its last report shows `stopped`.
    """
    if stored is None:
        return None
    try:
        report = WorkerProgress.model_validate(stored.model_dump())
    except ValidationError:
        return WorkerProgress(state=UNREADABLE_STATE)
    if not final:
        current = report.current
        if current is None:
            return report
        named = current.model_copy(update={"batch_name": names.get(current.batch_id)})
        return report.model_copy(update={"current": named})
    state = WORKER_STOPPED if report.state in WORKING_STATES else report.state
    return report.model_copy(update={"current": None, "state": state})


def _stage(run: RunInfo, worker: StoredWorkerReport | None) -> RunStage:
    status = run.status
    if status == "queued":
        return "waiting"
    if status != "running":
        return status
    reported = None if worker is None else worker.state
    if reported in {None, WORKER_STARTING}:
        return "starting"
    if reported == WORKER_TRANSCRIBING:
        return "transcribing"
    return "stopping"  # the worker is done (or its report unreadable) while its pod still exists
