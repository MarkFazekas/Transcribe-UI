"""The pricing log of a run: the machine's facts and the launch steps (plans/secure-gpus.md §8).

What refines the prices, the speed factors and the start-up figure; log only, nothing here
changes what a run does (architecture §3.7 "Pricing log"):

- the machine's facts from the pod reads (`pod_facts`): the GPU type, the host's CUDA version,
  the data center and the price Runpod bills, each recorded in the run payload by the first read
  that carries it; a list item may lack them, so a running run reads its pod by id once
  (`read_pod_facts`, called by `runs/following.py`);
- one `launch step:` line per pod request of the launch (`record_attempt`), kept in the payload's
  `launch_attempts` too, with the price and speed factor the plan used and the answer's status;
- the run's `pricing summary:` line (`runs/pricing_summary.py`).

The lines are `key=value` pairs (logfmt): a value with white space, a quote, `=` or a backslash
is quoted, an unknown one is `unknown`. They hold no secret (a pod's `env` is never parsed,
`runpod/wire.py`).
"""

import json
import logging
from datetime import datetime

from transcribe_ui.runpod.access import api_failure
from transcribe_ui.runpod.constants import HTTP_ACCEPTED, HTTP_CREATED
from transcribe_ui.runpod.errors import RunpodApiError
from transcribe_ui.runpod.pods import PodsApi
from transcribe_ui.runpod.wire import Pod, QueuedPod
from transcribe_ui.runs.classes import CostEstimate
from transcribe_ui.runs.constants import (
    COMPARISON_AUDIO_S,
    COMPARISON_COST_DECIMALS,
    EXPECTED_REAL_TIME_FACTOR,
    EXPECTED_STARTUP_S,
    GPU_SPEED_FACTOR,
    GPU_SPEED_SOURCE,
    GPU_TYPE_ID,
    LAUNCH_STEP_PREFIX,
    PRICING_QUOTED_CHARS,
    PRICING_UNKNOWN,
    SECONDS_PER_HOUR,
)
from transcribe_ui.runs.payloads import LaunchAttempt, RunPayload
from transcribe_ui.runs.records import read_payload, update_run
from transcribe_ui.state.store import LocalState

logger = logging.getLogger(__name__)

# A value of a log line: None is unknown.
type Figure = str | int | float | None
# The key and value pairs of a log line, in order.
type Pairs = list[tuple[str, Figure]]


def pod_facts(payload: RunPayload | None, pod: Pod) -> dict[str, object]:
    """Return the machine's facts this pod read carries that the payload has not recorded yet.

    `payload`: the run as recorded (None: nothing recorded yet, as for a create's answer).
    """
    read: dict[str, object] = {
        "gpu_type_id": pod.gpu_type_id,
        "cuda_version": pod.cuda_version,
        "data_center_id": pod.data_center_id,
        "pod_price_per_hour_usd": _billed_price(pod),
    }
    recorded = {} if payload is None else payload.model_dump()
    unrecorded = [field for field in read if recorded.get(field) is None]
    return {field: read[field] for field in unrecorded if read[field] is not None}


def read_pod_facts(pods: PodsApi, listed: Pod) -> tuple[Pod, bool]:
    """Read the listed pod by id for the facts its list item lacks; return the pod to record and whether it was read.

    A failed read is logged and the listed pod is recorded (the next refresh tries again); a pod
    the read does not find (404) is recorded as listed.
    """
    try:
        found = pods.get_pod(listed.pod_id)
    except RunpodApiError as error:
        failure = api_failure(error).code
    else:
        return found or listed, True
    logger.warning("Reading pod %s by id failed (%s); its GPU is recorded later", listed.pod_id, failure)
    return listed, False


def answer_status(sent: object) -> int | None:
    """Return the HTTP status of a pod request's outcome (None without an answer: a timeout, a lost connection, a cancel).

    A pod answer counts as `201`, a queued pod as `202`, a failure as its status.
    """
    if isinstance(sent, Pod):
        return HTTP_CREATED
    if isinstance(sent, QueuedPod):
        return HTTP_ACCEPTED
    if isinstance(sent, RunpodApiError):
        return sent.status
    return None


def record_attempt(
    state: LocalState, run_id: str, estimate: CostEstimate, http_status: int | None, now: datetime
) -> None:
    """Keep a pod request of the launch (the worker's GPU at the plan's price) in `launch_attempts`, and log it."""
    attempt = LaunchAttempt(
        gpu_type_id=GPU_TYPE_ID,
        price_per_hour_usd=estimate.price_per_hour_usd,
        price_source=estimate.price_source,
        speed_factor=GPU_SPEED_FACTOR,
        speed_source=GPU_SPEED_SOURCE,
        http_status=http_status,
    )
    attempts = (*read_payload(state, run_id).launch_attempts, attempt)
    update_run(state, run_id, now, changes={"launch_attempts": attempts})
    _log_launch_step(run_id, len(attempts), attempt)


def comparison_cost_usd(price: float, speed_factor: float) -> float:
    """Return the cost of 100 h of audio on a GPU: one typical start-up plus 100 h at the typical pace there.

    The GPUs' comparison figure (plans/secure-gpus.md §7), not a bound of a run's cost.
    """
    work_s = COMPARISON_AUDIO_S * EXPECTED_REAL_TIME_FACTOR / speed_factor
    return price * (EXPECTED_STARTUP_S + work_s) / SECONDS_PER_HOUR


def log_line(prefix: str, pairs: Pairs) -> str:
    """Return the line: the prefix, then each pair as `key=value` (logfmt)."""
    texts = [_pair(key, figure) for key, figure in pairs]
    return " ".join((prefix, *texts))


def _billed_price(pod: Pod) -> float | None:
    """Return the price per hour the pod read gives (None when it gives none or a negative one)."""
    price = pod.cost
    return None if price is None or price < 0 else price


def _log_launch_step(run_id: str, step: int, attempt: LaunchAttempt) -> None:
    """Log one pod request of the launch (`step` counts from 1)."""
    comparison = comparison_cost_usd(attempt.price_per_hour_usd, attempt.speed_factor)
    pairs: Pairs = [
        ("run_id", run_id),
        ("step", step),
        ("gpu", attempt.gpu_type_id),
        ("price", attempt.price_per_hour_usd),
        ("price_source", attempt.price_source),
        ("speed_factor", attempt.speed_factor),
        ("speed_source", attempt.speed_source),
        ("per_100h_usd", round(comparison, COMPARISON_COST_DECIMALS)),
        ("http_status", attempt.http_status),
    ]
    logger.info("%s", log_line(LAUNCH_STEP_PREFIX, pairs))


def _pair(key: str, figure: Figure) -> str:
    return f"{key}={_format(figure)}"


def _format(figure: Figure) -> str:
    """Return a logfmt value: unknown as `unknown`, a text with a space, quote, `=` or control character quoted."""
    if figure is None:
        return PRICING_UNKNOWN
    text = str(figure)
    quoted = any(_needs_quotes(char) for char in text)
    if text and text.isprintable() and not quoted:
        return text
    return json.dumps(text)


def _needs_quotes(char: str) -> bool:
    return char.isspace() or char in PRICING_QUOTED_CHARS
