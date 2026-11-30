"""One job: transcribe in the job's mode, check the transcript, build the subtitle.

The quality checks only report (with the result): careful mode runs only for a job whose
mode the user chose to be `careful`, never as an automatic re-run (architecture §5.3).
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

from transcribe_contracts.classes import EngineInfo, JobResult, JobStatus, TranscriptChecks
from transcribe_worker.engine.classes import PhaseTimes, Transcript
from transcribe_worker.engine.host import EngineError, EngineStartError, describe
from transcribe_worker.pipeline.constants import CAREFUL_TIMEOUT_FACTOR, JOB_TIMEOUT_PER_AUDIO_S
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
class PhaseTotals:
    """The phase times and aligned segments summed over the jobs of a run."""

    jobs: int = 0
    load_s: float = 0
    asr_s: float = 0
    align_s: float = 0
    write_s: float = 0
    aligned_segments: int = 0

    def add(self, phases: PhaseTimes, write_s: float) -> None:
        """Add one job."""
        self.jobs += 1
        self.load_s += phases.load_s
        self.asr_s += phases.asr_s
        self.align_s += phases.align_s
        self.write_s += write_s
        self.aligned_segments += phases.aligned_segments

    def log(self) -> None:
        """Log the sums (nothing when no job reported phases)."""
        if self.jobs:
            logger.info(
                "phases of %d jobs in total: load %.1f s, asr %.1f s, align %.1f s (%d segments), write %.1f s",
                self.jobs,
                self.load_s,
                self.asr_s,
                self.align_s,
                self.aligned_segments,
                self.write_s,
            )


def log_phases(key: str, phases: PhaseTimes, write_s: float) -> None:
    """Log the phases of one job: audio load, VAD and decoding (asr), alignment, subtitle build."""
    logger.info(
        "job %s phases: load %.1f s, asr %.1f s, align %.1f s (%d segments), write %.1f s",
        key,
        phases.load_s,
        phases.asr_s,
        phases.align_s,
        phases.aligned_segments,
        write_s,
    )


@dataclass(frozen=True)
class JobContext:
    """What every job of a run shares."""

    run_id: str
    engine: Engine
    now: Callable[[], datetime]
    min_timeout_s: float
    # Sums of the phase times of the run's jobs (the runner logs them at the end).
    totals: PhaseTotals = field(default_factory=PhaseTotals)


@dataclass(frozen=True)
class JobOutput:
    """A finished job: its result (the "done" marker) and its subtitle (empty unless ok)."""

    job_result: JobResult
    srt: bytes


@dataclass(frozen=True)
class _Success:
    checks: TranscriptChecks | None
    aligned: bool
    cue_count: int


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
    job = planned.job
    logger.info(
        "job %s: language %r (forced, no detection), %s mode, %.0f s of audio",
        planned.json_key,
        job.language,
        job.mode,
        planned.audio.duration_s,
    )
    try:
        success, srt = _transcribe_to_srt(context, planned, wav, problem)
    except EngineStartError:
        raise
    except Exception as error:
        logger.warning("job %s failed", planned.json_key, exc_info=True)
        output = _output(context, planned, started_at, _error_text(error))
    else:
        output = _output(context, planned, started_at, success, srt)
    _log_done(output.job_result, planned.json_key)
    return output


def _transcribe_to_srt(
    context: JobContext,
    planned: PlannedJob,
    wav: Path | None,
    problem: str | None,
) -> tuple[_Success, bytes]:
    if wav is None:
        raise EngineError(problem or "audio could not be prepared")
    transcript = _run(context, planned, wav)
    transcribed_at = context.now()
    cues = build_cues(clean(transcript))
    srt = srt_format.to_srt(cues)
    checks = _checks(transcript, planned.json_key)
    cue_count = len(cues)
    write_s = (context.now() - transcribed_at).total_seconds()
    if transcript.phases is not None:
        log_phases(planned.json_key, transcript.phases, write_s)
        context.totals.add(transcript.phases, write_s)
    return _Success(checks, transcript.aligned, cue_count), srt.encode()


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
