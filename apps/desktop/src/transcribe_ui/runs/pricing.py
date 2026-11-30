"""The pricing log of a run: the machine's facts and the launch steps (plans/secure-gpus.md §8).

What refines the prices, the speed factors and the start-up figure; log only, nothing here
changes what a run does (architecture §3.7 "Pricing log"):

- the machine's facts from the pod reads (`pod_facts`): the GPU type, the host's CUDA version,
  the data center and the price Runpod bills, each recorded in the run payload by the first read
  of its pod that carries it; a list item may lack them, so a running run whose `RUNNING` listed
  pod lacks one reads it by id, at most `POD_FACT_READS_MAX` times (`facts_missing`,
  `read_pod_facts`, called by `runs/following.py`); a run that switches to another pod starts
  over (`switched_pod`);
- one `launch step:` line per pod request of the launch that was sent (`LaunchStep`), kept in the
  payload's `launch_attempts` too (in the same write as the request's outcome), with the GPU, the
  price and speed factor the plan used for it, whether it carried `queue`, and the answer's status;
- the run's `pricing summary:` line (`runs/pricing_summary.py`).

The lines are `key=value` pairs (logfmt): a value with white space, a quote, `=` or a backslash
is quoted, an unknown one is `unknown`. They hold no secret (a pod's `env` is never parsed,
`runpod/wire.py`).
"""

import json
import logging
from dataclasses import dataclass
from fractions import Fraction

from transcribe_ui.runpod.access import api_failure
from transcribe_ui.runpod.constants import HTTP_ACCEPTED, HTTP_CREATED, POD_RUNNING
from transcribe_ui.runpod.errors import RunpodApiError
from transcribe_ui.runpod.pods import PodsApi
from transcribe_ui.runpod.wire import Pod, QueuedPod
from transcribe_ui.runs.classes import GpuOption
from transcribe_ui.runs.constants import (
    FACT_FIELDS,
    HOST_FACT_FIELDS,
    HUNDRED_HOURS_DECIMALS,
    LAUNCH_STEP_PREFIX,
    POD_FACT_READS_MAX,
    PRICING_QUOTED_CHARS,
    PRICING_UNKNOWN,
)
from transcribe_ui.runs.gpu_options import hundred_hours_usd
from transcribe_ui.runs.payloads import LaunchAttempt, RunPayload

logger = logging.getLogger(__name__)

# A value of a log line: None is unknown.
type Figure = str | int | float | None
# The key and value pairs of a log line, in order.
type Pairs = list[tuple[str, Figure]]


@dataclass
class LaunchStep:
    """A pod request of the launch, planned before it is sent; kept and logged only once an attempt was sent."""

    run_id: str
    # The steps kept before this one.
    earlier: tuple[LaunchAttempt, ...]
    # This step, without its answer's status.
    planned: LaunchAttempt
    # Whether an attempt of the request was sent (set just before each attempt).
    sent: bool = False
    # The status of the last refusal the client retried (None: none, only failed connections): the
    # answer kept when a cancel ends the step before its next attempt.
    retried_status: int | None = None
    # What the answer created: its pod and queued pod (set once answered; None for a refusal).
    created: tuple[str | None, str | None] = (None, None)

    @classmethod
    def plan(
        cls,
        run_id: str,
        earlier: tuple[LaunchAttempt, ...],
        option: GpuOption,
        *,
        queued: bool,
    ) -> "LaunchStep":
        """Return the next step of the run: a request for the option's GPU at the plan's price (`queued`: with `queue`)."""
        planned = LaunchAttempt(
            gpu_type_id=option.gpu_type_id,
            price_per_hour_usd=option.price_per_hour_usd,
            price_source=option.price_source,
            speed_factor=option.speed_factor,
            speed_source=option.speed_source,
            queued=queued,
        )
        return cls(run_id, earlier, planned)

    def carries_queue(self, *, queued: bool) -> None:
        """Keep whether the attempt about to be sent carries `queue` (the last attempt's is kept)."""
        if self.planned.queued != queued:
            self.planned = self.planned.model_copy(update={"queued": queued})

    def retrying(self, http_status: int | None) -> None:
        """Keep the status of a refusal the client is about to retry (`PodsApi.create`'s `on_retry`).

        A failed connection (None) is no refusal: the last refusal before it (a 429, say) is kept.
        """
        if http_status is not None:
            self.retried_status = http_status

    def answered(self, sent: object) -> None:
        """Keep what the answer created: a pod (`201`), or a queued pod and the pod it may name (`202`)."""
        if isinstance(sent, Pod):
            self.created = (sent.pod_id, None)
        elif isinstance(sent, QueuedPod):
            self.created = (sent.pod_id, sent.queued_pod_id)

    def attempts(self, http_status: int | None) -> tuple[LaunchAttempt, ...]:
        """Return the run's `launch_attempts` with this step answered so (without it when nothing was sent)."""
        if not self.sent:
            return self.earlier
        return (*self.earlier, self._answered(http_status))

    def log(self, http_status: int | None) -> None:
        """Log this step's line (nothing when nothing was sent); called after its outcome was recorded."""
        if self.sent:
            step = len(self.earlier) + 1
            _log_launch_step(self.run_id, step, self._answered(http_status))

    def _answered(self, http_status: int | None) -> LaunchAttempt:
        pod_id, queued_pod_id = self.created
        return self.planned.model_copy(
            update={"http_status": http_status, "pod_id": pod_id, "queued_pod_id": queued_pod_id},
        )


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


def facts_missing(payload: RunPayload, listed: Pod) -> bool:
    """Return whether a read by id may still give a host fact that neither the run nor its `RUNNING` list item has.

    Only a `RUNNING` pod has its host's facts, and the reads are capped (`POD_FACT_READS_MAX`),
    so a pod whose reads never carry them, or a failing read, costs a few requests, not one per refresh.
    """
    if listed.status != POD_RUNNING or payload.pod_fact_reads >= POD_FACT_READS_MAX:
        return False
    recorded = payload.model_dump(include=set(HOST_FACT_FIELDS))
    known = {**recorded, **pod_facts(None, listed)}
    return any(known.get(field) is None for field in HOST_FACT_FIELDS)


def read_pod_facts(pods: PodsApi, listed: Pod) -> Pod:
    """Read the listed pod by id for the facts its list item lacks; return the pod to record.

    A failed read is logged and the listed pod is recorded; a pod the read does not find (404) is
    recorded as listed too. Either way the read counts towards `POD_FACT_READS_MAX`.
    """
    try:
        found = pods.get_pod(listed.pod_id)
    except RunpodApiError as error:
        failure = api_failure(error).code
    else:
        return found or listed
    logger.warning("Reading pod %s by id failed (%s); its GPU may be recorded later", listed.pod_id, failure)
    return listed


def switched_pod(pod: Pod | None) -> dict[str, object]:
    """Return the payload fields of a run that follows another pod now: that pod's facts (if read), none of the old one's."""
    cleared: dict[str, object] = dict.fromkeys(FACT_FIELDS)
    if pod is None:
        return {**cleared, "pod_fact_reads": 0}
    return {**cleared, "pod_fact_reads": 0, **pod_facts(None, pod)}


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
    price = Fraction(repr(attempt.price_per_hour_usd))
    comparison = hundred_hours_usd(price, Fraction(repr(attempt.speed_factor)))
    pairs: Pairs = [
        ("run_id", run_id),
        ("step", step),
        ("gpu", attempt.gpu_type_id),
        ("price", attempt.price_per_hour_usd),
        ("price_source", attempt.price_source),
        ("speed_factor", attempt.speed_factor),
        ("speed_source", attempt.speed_source),
        ("per_100h_usd", round(float(comparison), HUNDRED_HOURS_DECIMALS)),
        ("queue", "true" if attempt.queued else "false"),
        ("http_status", attempt.http_status),
        ("queued_pod_id", attempt.queued_pod_id),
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
