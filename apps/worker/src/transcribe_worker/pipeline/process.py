"""One job: transcribe in the job's mode, check the transcript, build the subtitle.

The quality checks only report (with the result): careful mode runs only for a job whose
mode the user chose to be `careful`, never as an automatic re-run (architecture §5.3).
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Protocol, get_args

from transcribe_contracts.classes import EngineInfo, JobResult, JobStatus, TranscriptChecks, TranscriptionMode
from transcribe_worker.engine.classes import PhaseTimes, Transcript
from transcribe_worker.engine.host import EngineError, EngineStartError, describe
from transcribe_worker.pipeline.constants import CAREFUL_TIMEOUT_FACTOR, JOB_TIMEOUT_PER_AUDIO_S, UNKNOWN_FIGURE
from transcribe_worker.pipeline.plan import PlannedJob
from transcribe_worker.subtitles import srt as srt_format
from transcribe_worker.subtitles.cues import build_cues
from transcribe_worker.subtitles.quality import check, clean

logger = logging.getLogger(__name__)


class Engine(Protocol):
    """The engine as the pipeline uses it (see `engine.host.EngineProcess`)."""

    def settings(self, *, careful: bool) -> EngineInfo:
        """Return the settings of a mode."""

    def transcribe(self, audio: Path, language: str, *, careful: bool, timeout_s: float) -> Transcript:
        """Transcribe one decoded file.

        Raises:
            EngineError: The job failed, the engine crashed, or the timeout passed.
        """


@dataclass
class OutsidePhases:
    """Seconds one job spent around the engine (log only); build and upload are filled in as they happen."""

    wait_s: float
    build_s: float = 0
    upload_s: float = 0

    @contextmanager
    def uploading(self, monotonic: Callable[[], float]) -> Iterator[None]:
        """Time the upload in the block; its seconds are kept also when it raises."""
        started = monotonic()
        try:
            yield
        finally:
            self.upload_s = monotonic() - started


@dataclass
class ModeTotals:
    """The engine steps of one mode that returned (log only): what pricing needs per mode."""

    jobs: int = 0
    audio_s: float = 0
    # Engine seconds: aligner, load, asr and align summed.
    busy_s: float = 0
    # Highest GPU memory in use during one of these steps (MiB); None when never read.
    peak_memory_mib: float | None = None

    def add(self, phases: PhaseTimes, audio_s: float) -> None:
        """Count one returned engine step of `audio_s` seconds of audio."""
        self.jobs += 1
        self.audio_s += audio_s
        self.busy_s += phases.busy_s
        peak = phases.peak_memory_mib
        if peak is not None:
            self.peak_memory_mib = max(peak, self.peak_memory_mib or 0)


def _mode_totals() -> dict[TranscriptionMode, ModeTotals]:
    return {mode: ModeTotals() for mode in get_args(TranscriptionMode.__value__)}


@dataclass
class PhaseTotals:
    """Where a run's time went, summed over its jobs (log only; the runner logs it at the end).

    The engine phases cover the jobs whose engine step returned; wait, build and upload every
    job taken from the prefetcher (a job left for the next run counts its wait only).
    """

    jobs: int = 0
    engine_jobs: int = 0
    aligner_s: float = 0
    load_s: float = 0
    asr_s: float = 0
    align_s: float = 0
    aligned_segments: int = 0
    wait_s: float = 0
    build_s: float = 0
    upload_s: float = 0
    # The returned engine steps per mode (audio, engine time, peak GPU memory).
    modes: dict[TranscriptionMode, ModeTotals] = field(default_factory=_mode_totals)

    def add_engine(self, key: str, phases: PhaseTimes, mode: TranscriptionMode, audio_s: float) -> None:
        """Log and add the engine phases of one job: aligner load, audio load, VAD+decode, alignment, GPU memory."""
        peak = UNKNOWN_FIGURE if phases.peak_memory_mib is None else f"{phases.peak_memory_mib:.0f} MiB"
        logger.info(
            "job %s engine phases: aligner %.1f s, load %.1f s, asr %.1f s, align %.1f s (%d segments); "
            "%s mode, %.0f s of audio, peak GPU memory %s",
            key,
            phases.aligner_s,
            phases.load_s,
            phases.asr_s,
            phases.align_s,
            phases.aligned_segments,
            mode,
            audio_s,
            peak,
        )
        self.modes[mode].add(phases, audio_s)
        self.engine_jobs += 1
        self.aligner_s += phases.aligner_s
        self.load_s += phases.load_s
        self.asr_s += phases.asr_s
        self.align_s += phases.align_s
        self.aligned_segments += phases.aligned_segments

    @contextmanager
    def around(self, key: str, wait_s: float) -> Iterator[OutsidePhases]:
        """Yield the phases around the engine of one job, logged and added when the block ends (also on an error)."""
        phases = OutsidePhases(wait_s)
        try:
            yield phases
        finally:
            self.add_around(key, phases)

    def add_around(self, key: str, phases: OutsidePhases) -> None:
        """Log and add the phases around the engine of one job: prefetch wait, subtitle build, upload."""
        logger.info(
            "job %s other phases: wait %.1f s, build %.1f s, upload %.1f s",
            key,
            phases.wait_s,
            phases.build_s,
            phases.upload_s,
        )
        self.jobs += 1
        self.wait_s += phases.wait_s
        self.build_s += phases.build_s
        self.upload_s += phases.upload_s

    def log(self) -> None:
        """Log the sums (nothing when no job ran)."""
        if self.jobs:
            logger.info(
                "phases of %d jobs in total (engine step returned for %d): wait %.1f s, aligner %.1f s, "
                "load %.1f s, asr %.1f s, align %.1f s (%d segments), build %.1f s, upload %.1f s",
                self.jobs,
                self.engine_jobs,
                self.wait_s,
                self.aligner_s,
                self.load_s,
                self.asr_s,
                self.align_s,
                self.aligned_segments,
                self.build_s,
                self.upload_s,
            )


@dataclass(frozen=True)
class JobContext:
    """What every job of a run shares."""

    run_id: str
    engine: Engine
    now: Callable[[], datetime]
    # Monotonic seconds, for phase times (the wall clock `now` can jump).
    monotonic: Callable[[], float]
    min_timeout_s: float
    totals: PhaseTotals


@dataclass(frozen=True)
class JobOutput:
    """A finished job: its result (the "done" marker) and its subtitle (empty unless ok)."""

    job_result: JobResult
    srt: bytes
    # Seconds spent building the subtitle and checks (log only; 0 when the job failed before that).
    build_s: float = 0


@dataclass
class _Building:
    """When the subtitle build began (monotonic seconds), so a build that fails still reports its time."""

    started: float | None = None

    def spent(self, monotonic: Callable[[], float]) -> float:
        """Return the seconds since the build began (0 when it never began)."""
        return 0 if self.started is None else monotonic() - self.started


@dataclass(frozen=True)
class _Success:
    checks: TranscriptChecks | None
    aligned: bool
    cue_count: int
    build_s: float


def transcribe_job(context: JobContext, planned: PlannedJob, wav: Path | None, problem: str | None) -> JobOutput:
    """Process one job; any failure becomes a "failed" result instead of an exception.

    Only an engine that cannot be started is raised (EngineStartError): no job could run, so
    the run stops without recording results.

    Args:
        context: Run id, engine and clock.
        planned: The job.
        wav: Decoded audio, or None if preparing it failed.
        problem: Why preparing the audio failed (set exactly when `wav` is None).
    """
    started_at = context.now()
    building = _Building()
    job = planned.job
    logger.info(
        "job %s: language %r (forced, no detection), %s mode, %.0f s of audio",
        planned.json_key,
        job.language,
        job.mode,
        planned.audio.duration_s,
    )
    try:
        success, srt = _transcribe_to_srt(context, planned, wav, problem, building)
    except EngineStartError:
        raise
    except Exception as error:
        logger.warning("job %s failed", planned.json_key, exc_info=True)
        output = _output(context, planned, started_at, _error_text(error))
        output = replace(output, build_s=building.spent(context.monotonic))
    else:
        output = _output(context, planned, started_at, success, srt)
        output = replace(output, build_s=success.build_s)
    _log_done(output.job_result, planned.json_key)
    return output


def _transcribe_to_srt(
    context: JobContext,
    planned: PlannedJob,
    wav: Path | None,
    problem: str | None,
    building: _Building,
) -> tuple[_Success, bytes]:
    if wav is None:
        raise EngineError(problem or "audio could not be prepared")
    transcript = _run(context, planned, wav)
    phases = transcript.phases
    if phases is not None:
        audio_s = planned.audio.duration_s
        context.totals.add_engine(planned.json_key, phases, planned.job.mode, audio_s)
    building.started = context.monotonic()
    cues = build_cues(clean(transcript))
    srt = srt_format.to_srt(cues)
    checks = _checks(transcript, planned.json_key)
    cue_count = len(cues)
    build_s = context.monotonic() - building.started
    return _Success(checks, transcript.aligned, cue_count, build_s), srt.encode()


def _checks(transcript: Transcript, key: str) -> TranscriptChecks | None:
    """Return the transcript's checks; a failing check only loses them (logged), never the transcription."""
    try:
        return check(transcript)
    except Exception:
        logger.warning("the checks of %s failed; the result has none", key, exc_info=True)
        return None


def _run(context: JobContext, planned: PlannedJob, wav: Path) -> Transcript:
    careful = planned.job.mode == "careful"
    timeout_s = max(context.min_timeout_s, planned.audio.duration_s * JOB_TIMEOUT_PER_AUDIO_S)
    if careful:
        timeout_s *= CAREFUL_TIMEOUT_FACTOR
    language = planned.job.language
    return context.engine.transcribe(wav, language, careful=careful, timeout_s=timeout_s)


def _output(
    context: JobContext,
    planned: PlannedJob,
    started_at: datetime,
    outcome: str | _Success,
    srt: bytes = b"",
) -> JobOutput:
    """Return the job's output; `outcome` is the success, or the error text of a failure."""
    if isinstance(outcome, str):
        status: JobStatus = "failed"
        aligned, cue_count, error, checks = False, 0, outcome, None
    else:
        status = "ok" if outcome.cue_count else "no_speech"
        aligned, cue_count, error = outcome.aligned, outcome.cue_count, None
        checks = outcome.checks
    job_result = JobResult(
        batch_id=planned.batch_id,
        item_id=planned.manifest_item.item_id,
        language=planned.job.language,
        mode=planned.job.mode,
        run_id=context.run_id,
        status=status,
        error=error,
        aligned=aligned,
        cue_count=cue_count,
        audio_duration_s=planned.audio.duration_s,
        started_at=started_at,
        finished_at=context.now(),
        engine=context.engine.settings(careful=planned.job.mode == "careful"),
        checks=checks,
    )
    return JobOutput(job_result=job_result, srt=srt)


def _log_done(job_result: JobResult, key: str) -> None:
    """Log one line per finished job: status, mode, audio length, wall time and what repeats most."""
    audio_s = job_result.audio_duration_s
    wall_s = (job_result.finished_at - job_result.started_at).total_seconds()
    speed = f" ({audio_s / wall_s:.1f}x real time)" if wall_s > 0 else ""
    checks = job_result.checks
    repeats = () if checks is None else checks.repeats
    counted = None if checks is None else checks.total
    total = len(repeats) if counted is None else counted
    most = ""
    if repeats:
        top = repeats[0]
        most = f", most: {top.text!r} {top.count}x in a row"
    logger.info(
        "job %s done: %s, %s mode, %.0f s of audio in %.0f s%s, %d repeats found%s",
        key,
        job_result.status,
        job_result.mode,
        audio_s,
        wall_s,
        speed,
        total,
        most,
    )


def _error_text(error: Exception) -> str:
    """Return an engine error's own message, any other error as 'Type: message'."""
    return str(error) if isinstance(error, EngineError) else describe(error)
