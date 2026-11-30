"""The run's work once it owns its claim: finish complete batches, restore backups, transcribe the rest.

`runner.run_worker` claims the run, then calls `process_plan` and ends the run (`ending`).
"""

import logging
from dataclasses import dataclass, field

from transcribe_contracts.claims import RunClaim
from transcribe_worker.pipeline.audio import AudioCache, log_disk_usage
from transcribe_worker.pipeline.backup import Backup
from transcribe_worker.pipeline.competitors import CompetitorCancel, competitor_cancel
from transcribe_worker.pipeline.config import WorkerConfig
from transcribe_worker.pipeline.constants import PREFETCH_DEPTH
from transcribe_worker.pipeline.plan import PlannedJob, RunPlan
from transcribe_worker.pipeline.ports import WorkerPorts
from transcribe_worker.pipeline.prefetch import Prefetcher, PreparedAudio
from transcribe_worker.pipeline.pricing import Timeline
from transcribe_worker.pipeline.process import JobContext, OutsidePhases, PhaseTotals, transcribe_job
from transcribe_worker.pipeline.results import finish_batch, restore_from_backup, store_output
from transcribe_worker.pipeline.status import StatusReporter

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RunContext:
    """One claimed run: its configuration, dependencies, status, and what it gathers while it works."""

    config: WorkerConfig
    ports: WorkerPorts
    backup: Backup
    status: StatusReporter
    # The run's points (engine ready, first job, last job end, end) for the pricing summary.
    timeline: Timeline
    # This pod's claim of the run.
    claim: RunClaim
    # Jobs left without a result because of a problem outside the file; they fail the run.
    deferred: list[str] = field(default_factory=list)
    # Phase times summed over the jobs, logged when the run ends.
    totals: PhaseTotals = field(default_factory=PhaseTotals)
    # The owner's cancel of the run's other queued pods, once started (a multi-queue run only).
    competitors: list[CompetitorCancel] = field(default_factory=list)

    def finish_batch(self, batch_id: str) -> None:
        """Write the batch's summary, or defer it when that fails."""
        ports = self.ports
        if not finish_batch(ports.store, batch_id, self.config.run_id, ports.now):
            self.deferred.append(batch_id)

    def job_context(self) -> JobContext:
        """Return what one job needs from the run."""
        ports = self.ports
        return JobContext(
            run_id=self.config.run_id,
            engine=ports.engine,
            now=ports.now,
            monotonic=ports.monotonic,
            min_timeout_s=self.config.job_timeout_min_s,
            totals=self.totals,
        )

    def prefetcher(self, jobs: list[PlannedJob]) -> Prefetcher:
        """Return the prefetcher of the jobs to transcribe."""
        work_dir = self.config.work_dir
        cache = AudioCache(self.ports.store, work_dir / "audio", self.config.audio_cache_bytes)
        return Prefetcher(jobs, cache, work_dir / "wav", self.ports.decode, PREFETCH_DEPTH)


def process_plan(run: RunContext, plan: RunPlan) -> None:
    """Finish complete batches, restore backups, then transcribe (the engine starts last)."""
    run.status.transcribing(len(plan.jobs))
    remaining = plan.pending_per_batch()
    for batch_id, count in remaining.items():
        if not count:
            run.finish_batch(batch_id)
    restored_jobs = [planned for planned in plan.jobs if planned.source == "backup"]
    for restored in restored_jobs:
        run.status.job_started(restored.ref)
        stored = restore_from_backup(run.ports.store, run.backup, restored)
        _record(run, remaining, restored, stored=stored)
    to_transcribe = [planned for planned in plan.jobs if planned.source == "transcribe"]
    if to_transcribe:
        _transcribe_all(run, remaining, to_transcribe)
    _check_nothing_left(run)


def _transcribe_all(run: RunContext, remaining: dict[str, int], to_transcribe: list[PlannedJob]) -> None:
    with run.prefetcher(to_transcribe) as prefetcher:
        _start_engine(run)  # after the prefetcher, so downloads overlap the model load
        following = [*to_transcribe[1:], None]
        for planned, upcoming in zip(to_transcribe, following, strict=True):
            run.timeline.mark_job_start(run.ports.monotonic())
            run.status.job_started(planned.ref)
            stored = _transcribe(run, planned, prefetcher)
            _record(run, remaining, planned, stored=stored)
            if upcoming is None or upcoming.batch_id != planned.batch_id:
                # The end of a batch's language pass: the audio cache is at its fullest here.
                moment = f"after batch {planned.batch_id} ({planned.job.language})"
                log_disk_usage(moment, run.config.work_dir)
        run.timeline.mark_last_job_end(run.ports.monotonic())


def _start_engine(run: RunContext) -> None:
    """Start the engine, note when it is ready, publish `engine_ready`, and start the owner's cancel."""
    run.ports.engine.start()
    run.timeline.mark_engine_ready(run.ports.monotonic())
    run.status.mark_engine_ready()
    if not run.config.handoff:
        return
    cancel = competitor_cancel(run.config, run.status.engine_ready_published)
    if cancel is not None:
        cancel.start()
        run.competitors.append(cancel)


def _check_nothing_left(run: RunContext) -> None:
    """Fail the run when jobs were left without a result in R2 (retried by the next run)."""
    if run.deferred:
        msg = f"{len(run.deferred)} jobs or batch summaries left for the next run (storage, disk or ffmpeg problems)"
        raise RuntimeError(msg)


def _record(run: RunContext, remaining: dict[str, int], planned: PlannedJob, *, stored: bool) -> None:
    """Count a processed job; finish its batch when its last result is in R2."""
    run.status.job_finished()
    if not stored:
        run.deferred.append(planned.json_key)
        return
    remaining[planned.batch_id] -= 1
    if not remaining[planned.batch_id]:
        run.finish_batch(planned.batch_id)


def _transcribe(run: RunContext, planned: PlannedJob, prefetcher: Prefetcher) -> bool:
    """Transcribe and store one job; False when its result is not in R2 (retried next run)."""
    monotonic = run.ports.monotonic
    asked_at = monotonic()
    taken = prefetcher.take()
    # The phases are recorded however the job ends, also when the upload raises.
    with run.totals.around(planned.json_key, monotonic() - asked_at) as phases:
        return _take_and_store(run, planned, taken, phases)


def _take_and_store(run: RunContext, planned: PlannedJob, taken: PreparedAudio, phases: OutsidePhases) -> bool:
    """Transcribe the taken job and store its output, noting the build and upload times in `phases`."""
    with taken as prepared:
        if prepared.planned != planned:
            msg = f"prefetch order broken: got {prepared.planned.json_key}, expected {planned.json_key}"
            raise RuntimeError(msg)
        if prepared.retry_later:
            logger.warning("%s left for the next run: %s", planned.json_key, prepared.problem)
            return False
        output = transcribe_job(run.job_context(), planned, prepared.wav, prepared.problem)
    phases.build_s = output.build_s
    with phases.uploading(run.ports.monotonic):
        return store_output(run.ports.store, run.backup, planned, output)
