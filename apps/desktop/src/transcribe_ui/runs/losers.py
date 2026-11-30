"""The losers of a multi-queue run for the pricing log (plans/secure-gpus.md §5a "The desktop", §8).

A loser is a pod of the run (listed under its name) that is neither the pod the run follows (its
claimant), nor one that released the run: it started, lost the claim and ended itself (or was
stopped). Each refresh records the losers it sees, with their GPU, price and creation; the first
refresh that sees one ended (read `TERMINATED`, or missing after it was seen) records that time,
an upper bound of its end (up to one refresh late), and logs one `loser pod:` line. A loser that
lived only while the app was closed is never seen; the pricing summary then says its cost is
unknown (`loser_cost_usd`).
"""

import logging
from datetime import datetime

from transcribe_ui.runpod.constants import POD_TERMINATED
from transcribe_ui.runpod.wire import Pod
from transcribe_ui.runs.constants import LOSER_POD_PREFIX, SECONDS_PER_HOUR, SUMMARY_COST_DECIMALS
from transcribe_ui.runs.elapsed import elapsed_s
from transcribe_ui.runs.payloads import LoserRecord, RunPayload
from transcribe_ui.runs.pricing import log_line
from transcribe_ui.runs.records import read_payload, read_run, update_run
from transcribe_ui.runs.settling import Listed
from transcribe_ui.state.store import LocalState

logger = logging.getLogger(__name__)


def note_losers(state: LocalState, run_id: str, listed: Listed, now: datetime, claimant: str | None) -> None:
    """Record the losers of the run the lists show, and the end of each recorded one seen ended (logged once).

    `claimant`: the pod the run's claim names now (None without one), never a loser.
    """
    payload = read_payload(state, run_id)
    if claimant is not None:
        payload = payload.model_copy(update={"claimed_pod_id": claimant})
    shown = _shown_losers(payload, listed, read_run(state, run_id).pod_name)
    known = {loser.pod_id: loser for loser in payload.losers}
    for pod_id, pod in shown.items():
        known[pod_id] = _seen(known.get(pod_id), pod, now)
    missing = set(known) - set(shown) - _not_losers(payload)
    for pod_id in missing:
        known[pod_id] = _gone(known[pod_id], now)  # missing after it was seen: gone
    updated = tuple(known.values())
    if updated == payload.losers:
        return
    update_run(state, run_id, now, changes={"losers": updated})
    for ended in updated:
        if ended.ended_at is not None and ended not in payload.losers:
            logger.info("%s", loser_line(run_id, ended))


def _shown_losers(payload: RunPayload, listed: Listed, name: str) -> dict[str, Pod]:
    """Return the pods listed under the run's name that are losers, by id."""
    excluded = _not_losers(payload)
    named = [pod for pod in listed.pods if pod.name == name]
    return {pod.pod_id: pod for pod in named if pod.pod_id not in excluded}


def _gone(loser: LoserRecord, now: datetime) -> LoserRecord:
    """Return the loser ended now unless an end was seen before."""
    if loser.ended_at is not None:
        return loser
    return loser.model_copy(update={"ended_at": now})


def _not_losers(payload: RunPayload) -> set[str]:
    """Return the pods of the run that are not losers: the one it follows (its claimant) and those that released it."""
    pods = {entry.pod_id for entry in payload.released}
    followed = (payload.pod_id, payload.claimed_pod_id)
    pods.update(pod_id for pod_id in followed if pod_id is not None)
    return pods


def _seen(earlier: LoserRecord | None, pod: Pod, now: datetime) -> LoserRecord:
    """Return the loser as this read shows it (the first read's creation, GPU and price kept)."""
    cost = pod.cost
    price = cost if cost is not None and cost >= 0 else None
    loser = earlier or LoserRecord(pod_id=pod.pod_id, created_at=pod.created_at)
    changes: dict[str, object] = {}
    if loser.gpu_type_id is None:
        changes["gpu_type_id"] = pod.gpu_type_id
    if loser.price_per_hour_usd is None:
        changes["price_per_hour_usd"] = price
    # Listed live again after one list did not show it (a glitch): its end was not seen after all.
    ended = pod.status == POD_TERMINATED
    changes["ended_at"] = (loser.ended_at or now) if ended else None
    return loser.model_copy(update=changes)


def losers_of(payload: RunPayload) -> tuple[LoserRecord, ...]:
    """Return the run's losers as of its end: neither its last followed pod (its claimant) nor a released one."""
    excluded = _not_losers(payload)
    kept = [loser for loser in payload.losers if loser.pod_id not in excluded]
    return tuple(kept)


def loser_cost_usd(payload: RunPayload) -> float | None:
    """Return what the run's losers cost (price x time from creation to the end seen); None when one is not known.

    Also unknown when a queued pod deployed a pod the desktop never saw (it lived while the app was closed).
    """
    known = {loser.pod_id for loser in payload.losers} | _not_losers(payload)
    deployed = {entry.pod_id for entry in payload.queued_pods if entry.pod_id is not None}
    costs = [_cost(loser) for loser in losers_of(payload)]
    counted = [cost for cost in costs if cost is not None]
    if deployed - known or len(counted) < len(costs):
        return None
    return round(sum(counted), SUMMARY_COST_DECIMALS)


def _cost(loser: LoserRecord) -> float | None:
    seconds = elapsed_s(loser.created_at, loser.ended_at)
    price = loser.price_per_hour_usd
    if seconds is None or price is None:
        return None
    return price * seconds / SECONDS_PER_HOUR


def loser_line(run_id: str, loser: LoserRecord) -> str:
    """Return the loser's `loser pod:` line: its pod, GPU, price and time from its creation to the end seen."""
    seconds = elapsed_s(loser.created_at, loser.ended_at)
    pairs: list[tuple[str, str | float | None]] = [
        ("run_id", run_id),
        ("pod_id", loser.pod_id),
        ("gpu", loser.gpu_type_id),
        ("price", loser.price_per_hour_usd),
        ("pod_s_max", None if seconds is None else f"{seconds:.1f}"),
    ]
    return log_line(LOSER_POD_PREFIX, pairs)
