"""Runtime limit and cost estimate of a run (plan m5 §1 "Run deadline and wait", "Cost estimate").

Both are sized on the pending transcribe jobs of the launch scope, `careful` jobs counted
`CAREFUL_WEIGHT` (3) times. The cost range's factors follow the measured pace (Q47,
`docs/ai/research/runpod-run-2026-11-30.md`), divided by each GPU's speed factor; the runtime
limit's are placeholders recalibrated at M7 (the same for every GPU: its margin covers the slowest,
plans/secure-gpus.md §6). The plan's GPU options come from `runs/gpu_options.py`.
"""

import hashlib
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple

from transcribe_ui.runpod.account import CatalogApi
from transcribe_ui.runpod.classes import GpuCandidate
from transcribe_ui.runs.classes import CostEstimate, GpuOption, LaunchPlan, LaunchScope, PendingJob
from transcribe_ui.runs.constants import (
    CAREFUL_WEIGHT,
    COST_DECIMALS,
    COST_FACTOR_HIGH,
    COST_FACTOR_LOW,
    COST_STARTUP_HIGH_S,
    COST_STARTUP_LOW_S,
    EXPECTED_JOB_OVERHEAD_S,
    LOSER_STARTUP_S,
    MAX_RUNTIME_CAP_S,
    RUNTIME_JOB_OVERHEAD_S,
    RUNTIME_MARGIN,
    RUNTIME_REAL_TIME_FACTOR,
    SECONDS_PER_HOUR,
    STARTUP_ALLOWANCE_S,
    TEST_MODE_RUNTIME_S,
)
from transcribe_ui.runs.errors import GpuTypeUnknownError
from transcribe_ui.runs.gpu_options import OptionFigures, Priced, Prices, checked_ids, gpu_option, overall_note
from transcribe_ui.runs.manifests import total_duration

# The GPU type ids a request checks besides the cheapest.
type GpuTypeIds = tuple[str, ...]


def job_weight(job: PendingJob) -> int:
    """Return a job's weight: how many normal-mode GPU times it takes (`careful`: `CAREFUL_WEIGHT`)."""
    return CAREFUL_WEIGHT if job.mode == "careful" else 1


def weighted_duration(jobs: Iterable[PendingJob]) -> float:
    """Return the pending audio duration with `careful` jobs counted `CAREFUL_WEIGHT` times."""
    return total_duration(job.duration_s * job_weight(job) for job in jobs)


def job_runtime_s(job: PendingJob, margin: float = 1) -> float:
    """Return a job's expected processing time: (audio x real-time factor x margin + overhead) per pass."""
    return (job.duration_s * RUNTIME_REAL_TIME_FACTOR * margin + RUNTIME_JOB_OVERHEAD_S) * job_weight(job)


def typical_job_s(job: PendingJob, pace: float) -> float:
    """Return a job's typical time at this pace (GPU seconds per second of audio), its overhead and passes included."""
    return (job.duration_s * pace + EXPECTED_JOB_OVERHEAD_S) * job_weight(job)


def max_runtime_s(jobs: Iterable[PendingJob], *, test_mode: bool) -> int:
    """Return `MAX_RUNTIME_S`: start-up allowance + per job (audio x factor x margin + overhead), capped.

    Test mode: a fixed 2 h (the pod is kept alive until then).
    """
    if test_mode:
        return TEST_MODE_RUNTIME_S
    per_job = [job_runtime_s(job, RUNTIME_MARGIN) for job in jobs]
    seconds = math.ceil(STARTUP_ALLOWANCE_S + total_duration(per_job))
    return min(seconds, MAX_RUNTIME_CAP_S)


def cost_estimate(weighted_s: float, priced: Priced, note: str | None, *, test_mode: bool) -> CostEstimate:
    """Return the cost range on a GPU: price x (start-up + weighted audio x real-time factor / speed), low and high.

    In test mode the pod stays up for its whole runtime limit, so that replaces the audio term.
    """
    low_s: float
    high_s: float
    if test_mode:
        low_s = COST_STARTUP_LOW_S + TEST_MODE_RUNTIME_S
        high_s = COST_STARTUP_HIGH_S + TEST_MODE_RUNTIME_S
    else:
        speed = priced.speed_factor
        low_s = COST_STARTUP_LOW_S + weighted_s * COST_FACTOR_LOW / speed
        high_s = COST_STARTUP_HIGH_S + weighted_s * COST_FACTOR_HIGH / speed
    price = priced.price_usd
    return CostEstimate(
        low_usd=round(price * low_s / SECONDS_PER_HOUR, COST_DECIMALS),
        high_usd=round(price * high_s / SECONDS_PER_HOUR, COST_DECIMALS),
        price_per_hour_usd=price,
        price_source="catalog" if note is None else "fallback",
        note=note,
    )


@dataclass(frozen=True)
class GpuChoice:
    """The GPU candidates of a plan, the catalog's prices and the ids the request checks besides the cheapest."""

    gpus: tuple[GpuCandidate, ...]
    prices: Prices
    gpu_types: tuple[str, ...] = ()

    @classmethod
    def read(cls, gpus: tuple[GpuCandidate, ...], catalog: CatalogApi, gpu_types: GpuTypeIds) -> "GpuChoice":
        """Return the choice with the candidates priced from one catalog read (a failure: their fallbacks)."""
        return cls(gpus, Prices.read(catalog), gpu_types)


def require_known(gpus: tuple[GpuCandidate, ...], gpu_types: GpuTypeIds) -> None:
    """Refuse a request that names a GPU type that is not a candidate.

    Raises:
        GpuTypeUnknownError: An id is not a candidate (details: the unknown ids and the candidates').
    """
    known = [candidate.gpu_type_id for candidate in gpus]
    unknown = sorted({gpu_type for gpu_type in gpu_types if gpu_type not in known})
    if unknown:
        raise GpuTypeUnknownError(unknown, known)


def launch_plan(scope: LaunchScope, choice: GpuChoice, *, test_mode: bool) -> LaunchPlan:
    """Return the plan of a launch over this scope on the checked GPUs, priced from the catalog (or the fallbacks)."""
    jobs = [job for batch in scope.batches for job in batch.pending_jobs]
    weighted_s = weighted_duration(jobs)
    runtime_s = max_runtime_s(jobs, test_mode=test_mode)
    ordered = choice.prices.priced(choice.gpus)
    checked = checked_ids(ordered, choice.gpu_types)
    readable = choice.prices.readable
    options = tuple(
        gpu_option(
            each,
            ordered[0],
            OptionFigures(
                cost_estimate(weighted_s, each, each.note(catalog_read=readable), test_mode=test_mode),
                checked=each.candidate.gpu_type_id in checked,
            ),
        )
        for each in ordered
    )
    above = tuple(option.gpu_type_id for option in options if _asks(option))
    fallbacks = [each for each in ordered if _on_fallback(each, checked)]
    return LaunchPlan(
        scope=scope,
        test_mode=test_mode,
        weighted_duration_s=weighted_s,
        max_runtime_s=runtime_s,
        cost=_overall_cost(options, overall_note(fallbacks, catalog_read=readable)),
        gpu_options=options,
        fingerprint=plan_fingerprint(scope.fingerprint, runtime_s, Checked(checked, above), test_mode=test_mode),
    )


def _on_fallback(priced: Priced, checked: tuple[str, ...]) -> bool:
    """Return whether the candidate is checked and priced at its fallback (the overall note names it)."""
    return not priced.from_catalog and priced.gpu_type_id in checked


def _asks(option: GpuOption) -> bool:
    """Return whether the option is checked and above the cost ratio (the cost question asks about it)."""
    return option.checked and option.above_cost_ratio


def _overall_cost(options: tuple[GpuOption, ...], note: str | None) -> CostEstimate:
    """Return the range across the checked options: the least of their lows to the largest of their highs.

    With more than one checked GPU the high end adds the losers' bound (plans/secure-gpus.md §5a
    "The cost question"): every checked GPU may queue, and each that starts after another claimed
    the run costs its start-up (`LOSER_STARTUP_S`) before it ends itself; the cheapest is left out,
    as one GPU wins. The low end has no loser.
    """
    checked = [option for option in options if option.checked]
    chosen = [option.cost for option in checked]
    prices = sorted(option.price_per_hour_usd for option in checked)
    losers_usd = sum(prices[1:]) * LOSER_STARTUP_S / SECONDS_PER_HOUR
    return CostEstimate(
        low_usd=min(cost.low_usd for cost in chosen),
        high_usd=round(max(cost.high_usd for cost in chosen) + losers_usd, COST_DECIMALS),
        price_per_hour_usd=options[0].price_per_hour_usd,
        price_source="catalog" if note is None else "fallback",
        note=note,
    )


class Checked(NamedTuple):
    """The checked GPU type ids in the plan's order, and those of them above the cost ratio."""

    gpu_types: tuple[str, ...]
    above_cost_ratio: tuple[str, ...]


def plan_fingerprint(scope_fingerprint: str, runtime_s: int, checked: Checked, *, test_mode: bool) -> str:
    """Return the SHA-256 (hex) of the scope's fingerprint, `MAX_RUNTIME_S`, the test mode and the checked GPUs."""
    document = {
        "scope": scope_fingerprint,
        "max_runtime_s": runtime_s,
        "test_mode": test_mode,
        "gpu_types": list(checked.gpu_types),
        "above_cost_ratio": list(checked.above_cost_ratio),
    }
    canonical = json.dumps(document, sort_keys=True).encode()
    return hashlib.sha256(canonical).hexdigest()
