"""The run's one-line pricing summary (plans/secure-gpus.md §8, architecture §3.7 "Pricing log").

Logged once per run, when its first worker log (`worker-<run_id>.log`) is kept
(`runs/collect.py`): `pricing summary:` with the GPU the pod got, the plan's price and the pod's,
the pod's times, the cost, the run's results and its pace over the wall-clock time. The worker
logs its own `pricing summary:` line with the same `run_id` (its engine's pace per mode), so a
grep over the log folder joins a run's two sides. A run without a pod logs none.
"""

import logging
from collections.abc import Sequence
from pathlib import Path

from transcribe_ui.runs.constants import PRICING_PREFIX
from transcribe_ui.runs.elapsed import cost_usd, elapsed_s
from transcribe_ui.runs.followed_jobs import WorkedJob, followed_jobs
from transcribe_ui.runs.manifests import total_duration
from transcribe_ui.runs.payloads import LaunchAttempt, RunPayload
from transcribe_ui.runs.pricing import Pairs, log_line
from transcribe_ui.runs.records import read_payload
from transcribe_ui.state.store import LocalState

logger = logging.getLogger(__name__)


def log_pricing_summary(state: LocalState, run_id: str, worker_log: Path) -> None:
    """Log the run's pricing summary (none for a run without a pod); `worker_log`: the log kept for it."""
    payload = read_payload(state, run_id)
    if payload.pod_id is None:
        return
    with state.session() as session:
        jobs = followed_jobs(session, payload.covered_batch_ids, payload.known_batch_ids, run_id)
    transcribed = [job for job in jobs.worked if job.paced]
    logger.info("%s", pricing_line(run_id, payload, transcribed, worker_log))


def pricing_line(run_id: str, payload: RunPayload, transcribed: Sequence[WorkedJob], worker_log: Path) -> str:
    """Return the run's pricing summary line.

    `transcribed`: the run's jobs with an `ok` or `no_speech` result that this database knows (a
    failed job may have taken no time). The times are the payload's: the pod's creation, the first
    refresh that read it `RUNNING` (so the start-up is approximate; the worker's `engine_ready_s`
    gives the exact part after its container started) and the run's end. The cost is the
    cost-so-far rule's (`runs/elapsed.py`); the wall pace is the audio over the time from the
    first `RUNNING` read to the end, start-up and gaps included.
    """
    pod_s = elapsed_s(payload.pod_created_at, payload.ended_at)
    running_s = elapsed_s(payload.first_running_at, payload.ended_at)
    audio_s = total_duration(job.audio_s for job in transcribed)
    pairs: Pairs = [
        ("run_id", run_id),
        ("gpu", payload.gpu_type_id),
        ("dc", payload.data_center_id),
        ("cuda", payload.cuda_version),
        *_plan_figures(payload),
        ("pod_price", payload.pod_price_per_hour_usd),
        ("startup_approx_s", _tenths(elapsed_s(payload.pod_created_at, payload.first_running_at))),
        ("pod_s", _tenths(pod_s)),
        ("cost_usd", cost_usd(pod_s, payload.price_per_hour_usd)),
        ("jobs", len(transcribed)),
        ("audio_s", _tenths(audio_s)),
        ("wall_pace", _ratio(audio_s, running_s)),
        ("speed_factor", _speed_factor(payload)),
        ("worker_log", str(worker_log)),
    ]
    return log_line(PRICING_PREFIX, pairs)


def _plan_figures(payload: RunPayload) -> Pairs:
    """Return the price the plan used for the pod's GPU and its source (the estimate's for a run without launch steps)."""
    attempt = _used_attempt(payload)
    if attempt is None:
        estimate = payload.estimate
        return [("plan_price", estimate.price_per_hour_usd), ("price_source", estimate.price_source)]
    return [("plan_price", attempt.price_per_hour_usd), ("price_source", attempt.price_source)]


def _speed_factor(payload: RunPayload) -> float | None:
    attempt = _used_attempt(payload)
    return None if attempt is None else attempt.speed_factor


def _used_attempt(payload: RunPayload) -> LaunchAttempt | None:
    """Return the launch step whose GPU the pod reports, else the last (None for a run launched before they were kept)."""
    attempts = payload.launch_attempts
    matching = [attempt for attempt in attempts if attempt.gpu_type_id == payload.gpu_type_id]
    found = matching or attempts
    return found[-1] if found else None


def _tenths(seconds: float | None) -> str | None:
    return None if seconds is None else f"{seconds:.1f}"


def _ratio(part: float, whole: float | None) -> str | None:
    """Return `part / whole` with two decimals, or None when `whole` is unknown or zero."""
    return f"{part / whole:.2f}" if whole else None
