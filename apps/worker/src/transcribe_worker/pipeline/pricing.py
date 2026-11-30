"""The run's timeline and its one-line pricing summary (log only; architecture §5.3 "GPU and pricing log").

The timeline points (engine ready, first job start, last job end, end) are logged as they
happen, in seconds from the entry's start. The summary (`pricing summary: key=value ...`;
logfmt: a value with a space or a quote is quoted, an unknown one is `unknown`) holds what a GPU
type's real speed and cost need; the desktop logs its own `pricing summary:` line with the same
`run_id` (the price, the pod's times), so a grep joins the two. The figures reuse the phase sums
(`PhaseTotals`); none of it goes into a result.
"""

import json
import logging
from dataclasses import dataclass

from transcribe_contracts.classes import TranscriptionMode
from transcribe_worker.engine.classes import GpuFacts
from transcribe_worker.entry.constants import ENV_POD_ID
from transcribe_worker.pipeline.constants import (
    ENV_DATA_CENTER,
    PRICING_PREFIX,
    PRICING_QUOTED_CHARS,
    PRICING_UNKNOWN,
)
from transcribe_worker.pipeline.pod import HostFacts
from transcribe_worker.pipeline.process import ModeTotals, PhaseTotals

logger = logging.getLogger(__name__)

type Figure = str | int | float | None


@dataclass
class Timeline:
    """The run's points in monotonic seconds (None until reached), each logged when reached.

    They count from the entry's start when its age is known, otherwise from the worker's start.
    """

    host: HostFacts
    engine_ready: float | None = None
    first_job: float | None = None
    last_job_end: float | None = None
    end: float | None = None

    @property
    def origin(self) -> str:
        """Return where the times count from: 'entry' or 'worker'."""
        return "worker" if self.host.entry_age_s is None else "entry"

    def offset_s(self, moment: float | None) -> float | None:
        """Return a moment as seconds from the origin (None stays None)."""
        if moment is None:
            return None
        return moment - self.host.started + (self.host.entry_age_s or 0)

    def mark_engine_ready(self, moment: float) -> None:
        """Note the first time the engine is ready (models loaded)."""
        if self.engine_ready is None:
            self.engine_ready = moment
            self._log("engine ready", moment)

    def mark_job_start(self, moment: float) -> None:
        """Note a job's start; only the first counts."""
        if self.first_job is None:
            self.first_job = moment
            self._log("first job start", moment)

    def mark_last_job_end(self, moment: float) -> None:
        """Note the end of the last job."""
        self.last_job_end = moment
        self._log("last job end", moment)

    def mark_end(self, moment: float) -> None:
        """Note the end of the run."""
        self.end = moment
        self._log("worker end", moment)

    def _log(self, point: str, moment: float) -> None:
        logger.info("timeline: %s at %.1f s from the %s start", point, self.offset_s(moment), self.origin)


@dataclass(frozen=True)
class RunFigures:
    """Everything the pricing summary is built from."""

    run_id: str
    totals: PhaseTotals
    gpu: GpuFacts | None
    timeline: Timeline


def log_pricing(figures: RunFigures) -> None:
    """Log the pricing summary; a failure is logged, never raised (it runs while the run ends)."""
    try:
        line = pricing_line(figures)
    except Exception:
        logger.exception("could not build the pricing summary")
        return
    logger.info("%s", line)


def pricing_line(figures: RunFigures) -> str:
    """Return the run's pricing summary line (see the module docstring)."""
    pairs = _gpu_figures(figures) + _run_figures(figures.totals)
    pairs.extend(_timeline_figures(figures.timeline))
    modes = figures.totals.modes.items()
    pairs.extend(_peak(*mode) for mode in modes)
    for mode, mode_totals in modes:
        pairs.extend(_mode_figures(mode, mode_totals))
    texts = [_pair(key, figure) for key, figure in pairs]
    return " ".join((PRICING_PREFIX, *texts))


def _peak(mode: TranscriptionMode, totals: ModeTotals) -> tuple[str, Figure]:
    return f"gpu_mem_peak_mib_{mode}", _whole(totals.peak_memory_mib)


def _pair(key: str, figure: Figure) -> str:
    return f"{key}={_format(figure)}"


def _gpu_figures(figures: RunFigures) -> list[tuple[str, Figure]]:
    gpu = figures.gpu or GpuFacts()
    host = figures.timeline.host
    return [
        ("run_id", figures.run_id),
        ("pod_id", host.setting(ENV_POD_ID)),
        ("gpu", gpu.name or gpu.runtime.get("torch_device")),
        ("cc", gpu.compute_capability),
        ("vram_total_mib", _whole(gpu.memory_total_mib)),
        ("driver", gpu.driver),
        ("driver_cuda", gpu.cuda_driver),
        ("torch_cuda", gpu.runtime.get("torch_cuda")),
        ("dc", host.setting(ENV_DATA_CENTER)),
        ("self_test_s", _tenths(gpu.self_test_s)),
    ]


def _run_figures(totals: PhaseTotals) -> list[tuple[str, Figure]]:
    audio_s = sum(mode.audio_s for mode in totals.modes.values())
    busy_s = sum(mode.busy_s for mode in totals.modes.values())
    gpu_s = totals.asr_s + totals.align_s
    engine_s = totals.aligner_s + totals.load_s + gpu_s
    all_s = engine_s + totals.wait_s + totals.build_s + totals.upload_s
    return [
        ("jobs", totals.jobs),
        ("engine_jobs", totals.engine_jobs),
        ("careful_jobs", totals.modes["careful"].jobs),
        ("audio_s", _tenths(audio_s)),
        ("busy_s", _tenths(busy_s)),
        ("pace", _ratio(audio_s, busy_s)),
        ("gpu_share", _ratio(gpu_s, all_s)),
        ("wait_s", _tenths(totals.wait_s)),
    ]


def _timeline_figures(timeline: Timeline) -> list[tuple[str, Figure]]:
    return [
        ("timeline_from", timeline.origin),
        ("worker_start_s", _tenths(timeline.host.entry_age_s)),
        ("engine_ready_s", _tenths(timeline.offset_s(timeline.engine_ready))),
        ("first_job_s", _tenths(timeline.offset_s(timeline.first_job))),
        ("last_job_end_s", _tenths(timeline.offset_s(timeline.last_job_end))),
        ("end_s", _tenths(timeline.offset_s(timeline.end))),
    ]


def _mode_figures(mode: TranscriptionMode, totals: ModeTotals) -> list[tuple[str, Figure]]:
    return [
        (f"{mode}_audio_s", _tenths(totals.audio_s)),
        (f"{mode}_busy_s", _tenths(totals.busy_s)),
        (f"{mode}_pace", _ratio(totals.audio_s, totals.busy_s)),
    ]


def _tenths(seconds: float | None) -> str | None:
    return None if seconds is None else f"{seconds:.1f}"


def _whole(mib: float | None) -> str | None:
    return None if mib is None else f"{mib:.0f}"


def _ratio(part: float, whole: float) -> str | None:
    """Return `part / whole` with two decimals, or None when `whole` is zero."""
    return f"{part / whole:.2f}" if whole > 0 else None


def _format(figure: Figure) -> str:
    """Return a logfmt value: unknown as `unknown`, a text with a space, quote, `=` or control character quoted."""
    if figure is None:
        return PRICING_UNKNOWN
    text = str(figure)
    quoted = any(_needs_quotes(char) for char in text)
    plain = text.isprintable() and not quoted
    return text if text and plain else json.dumps(text)


def _needs_quotes(char: str) -> bool:
    return char.isspace() or char in PRICING_QUOTED_CHARS
