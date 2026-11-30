"""The run's one-line pricing summary (plans/secure-gpus.md §8, architecture §3.7 "Pricing log").

Logged once per run that had a pod (`pricing_logged`), when it is collected (`runs/collect.py`,
after its worker log was kept, if it wrote one): `pricing summary:` with the GPU the pod got, the
plan's price and the pod's, the pod's times, the cost, the run's results and its pace over the
wall-clock time. The worker logs its own `pricing summary:` line with the same `run_id` (its
engine's pace per mode), so a grep over the log folder joins a run's two sides. A run without a
pod logs none. It is best effort: a failure is logged and never fails the collection.
"""

import logging
from datetime import datetime
from pathlib import Path

from transcribe_ui.runs.constants import PRICING_PREFIX, PRICING_UNKNOWN, SECONDS_PER_HOUR, SUMMARY_COST_DECIMALS
from transcribe_ui.runs.elapsed import elapsed_s
from transcribe_ui.runs.followed_jobs import FollowedJobs, followed_jobs
from transcribe_ui.runs.losers import loser_cost_usd, losers_of
from transcribe_ui.runs.manifests import total_duration
from transcribe_ui.runs.payloads import LaunchAttempt, ReleasedRecord, RunPayload
from transcribe_ui.runs.pricing import Pairs, log_line
from transcribe_ui.runs.records import read_payload, update_run
from transcribe_ui.runs.worker_logs import worker_log_path
from transcribe_ui.state.store import LocalState

logger = logging.getLogger(__name__)


def log_pricing_summary(state: LocalState, run_id: str, now: datetime) -> None:
    """Log the run's pricing summary once (none for a run that never had a pod), then record that it was logged.

    A multi-queue run released by its claimant follows no pod at its end (`pod_id` cleared), yet
    had pods: its releases and losers are logged all the same.

    Best effort: a failure to build it is logged and the collection goes on (the summary is then
    not tried again).
    """
    payload = read_payload(state, run_id)
    others = bool(payload.released) or bool(payload.losers)
    had_pod = payload.pod_recorded_at is not None or others
    if payload.pricing_logged or not had_pod:
        return
    try:
        line = _summary(state, run_id, payload)
    except Exception:  # log only: no failure of it may fail the run's collection
        logger.warning("The pricing summary of run %s could not be built", run_id, exc_info=True)
    else:
        logger.info("%s", line)
    update_run(state, run_id, now, changes={"pricing_logged": True})


def _summary(state: LocalState, run_id: str, payload: RunPayload) -> str:
    with state.session() as session:
        jobs = followed_jobs(session, payload.covered_batch_ids, payload.known_batch_ids, run_id)
    log = worker_log_path(state.paths.log_dir, run_id)
    return pricing_line(run_id, payload, jobs, log if log.is_file() else None)


def pricing_line(run_id: str, payload: RunPayload, jobs: FollowedJobs, worker_log: Path | None) -> str:
    """Return the run's pricing summary line.

    `jobs`: the run's followed jobs; its results are those with an `ok` or `no_speech` result that
    this database knows (a failed job may have taken no time), and with covered batches this
    database does not know (`unknown_batches`, another computer's) they are only a part, so the
    wall pace is unknown. The times are the payload's: the pod's creation, the first refresh that
    read it `RUNNING` (so the start-up is approximate: by up to `refresh_gap_s`, the time since
    the refresh before it; the worker's `engine_ready_s` gives the exact part after its container
    started) and the run's end. The cost is the pod's time at its price, to 4 decimals; the wall
    pace is the audio over the time from the first `RUNNING` read to the end, start-up and gaps
    included. `worker_log`: the kept log (None: the run wrote none).

    A run that switched to another pod under its name (a straggler, a queued pod's later pod;
    rare) has the last pod's facts (`gpu`, `dc`, `cuda`, `pod_price`), but its times
    (`pod_created_at`, `first_running_at`, `refreshed_before_running_at`) and the cost's price
    (`price_per_hour_usd`) stay the first pod's (the run's whole span, as its cost on the cloud
    page counts it), so its line mixes the pods.
    """
    pod_s = elapsed_s(payload.pod_created_at, payload.ended_at)
    pairs: Pairs = [
        ("run_id", run_id),
        ("gpu", payload.gpu_type_id),
        ("dc", payload.data_center_id),
        ("cuda", payload.cuda_version),
        *_plan_figures(payload),
        ("pod_price", payload.pod_price_per_hour_usd),
        ("startup_approx_s", _tenths(elapsed_s(payload.pod_created_at, payload.first_running_at))),
        ("refresh_gap_s", _tenths(_refresh_gap_s(payload))),
        ("pod_s", _tenths(pod_s)),
        ("cost_usd", _cost_usd(pod_s, payload.price_per_hour_usd)),
        *_result_figures(payload, jobs),
        ("speed_factor", _speed_factor(payload)),
        *_handoff_figures(payload),
        ("worker_log", None if worker_log is None else str(worker_log)),
    ]
    return log_line(PRICING_PREFIX, pairs)


def _handoff_figures(payload: RunPayload) -> Pairs:
    """Return the queued pods' GPUs, the losers and their cost, and each release as `<gpu>:<reason>` in claim order.

    The pod's figures above (`pod_s`, `cost_usd`) are the claimant's: following it reset them.
    """
    queued = [entry.gpu_type_id or PRICING_UNKNOWN for entry in payload.queued_pods]
    released = [_release_text(entry) for entry in payload.released]
    return [
        ("queued_gpus", ",".join(queued)),
        ("losers", len(losers_of(payload))),
        ("loser_cost_usd", loser_cost_usd(payload)),
        ("released", " ".join(released)),
    ]


def _result_figures(payload: RunPayload, jobs: FollowedJobs) -> Pairs:
    """Return the results' figures: jobs, audio, the covered batches not known here, and the wall pace."""
    transcribed = [job for job in jobs.worked if job.paced]
    audio_s = total_duration(job.audio_s for job in transcribed)
    unknown = len(jobs.unknown_batch_ids)
    running_s = elapsed_s(payload.first_running_at, payload.ended_at)
    pace = None if unknown else _ratio(audio_s, running_s)
    return [
        ("jobs", len(transcribed)),
        ("audio_s", _tenths(audio_s)),
        ("unknown_batches", unknown),
        ("wall_pace", pace),
    ]


def _refresh_gap_s(payload: RunPayload) -> float | None:
    """Return how long before the first `RUNNING` read the pod may have started running.

    From the later of the pod's creation and the refresh before that read, to the read.
    """
    moments = [moment for moment in (payload.pod_created_at, payload.refreshed_before_running_at) if moment]
    return elapsed_s(max(moments, default=None), payload.first_running_at)


def _cost_usd(pod_s: float | None, price: float | None) -> float | None:
    if pod_s is None or price is None:
        return None
    return round(price * pod_s / SECONDS_PER_HOUR, SUMMARY_COST_DECIMALS)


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


def _release_text(entry: ReleasedRecord) -> str:
    """Return a release as `<gpu>:<reason>`: its GPU type id, else the name its worker read, else `unknown`."""
    gpu = entry.gpu_type_id or entry.gpu_name or PRICING_UNKNOWN
    return f"{gpu}:{entry.reason}"
