"""The owner's cancel of the run's other queued pods (plans/secure-gpus.md §5a "The owner cancels the rest").

In a multi-queue run (`TRANSCRIBE_HANDOFF=true`) the claimant tries once, in a background thread,
to cancel the queued pods still waiting for the run, after the status that carries
`engine_ready` is in R2 (so the desktop sees the claimant settled too). Strictly this run: it
reads its own pod for the run's pod name and goes on only when the name parses to this run's
id; then it cancels only the `QUEUED` queued pods named exactly so, never the one that deployed
as this pod. Pods and queued pods of other runs carry other names and are never touched;
deployed losers end themselves at their claim. Best effort within `COMPETITOR_CANCEL_BUDGET_S`:
nothing it does fails the run, and the desktop's backstop and the reaper cancel what it leaves.

The calls go through the entry's `ApiSession` (the key only to runpod.io, no redirects, no
request or response data in errors); the import goes from the app to the entry, never back.
"""

import json
import logging
import re
import threading
import time
from collections import Counter
from urllib.parse import quote, urlencode

from pydantic import ValidationError

from transcribe_contracts.pods import parse_pod_name
from transcribe_worker.entry.constants import HTTP_TIMEOUT_S
from transcribe_worker.entry.pod_api import ApiSession, PodApiError
from transcribe_worker.pipeline.classes import OwnPod, QueuedPod, QueuedPodPage
from transcribe_worker.pipeline.config import WorkerConfig
from transcribe_worker.pipeline.constants import HTTP_REFUSED, LOCAL_POD_ID
from transcribe_worker.runpod_rest.constants import (
    CURSOR_PARAMETER,
    ITEM_ID_PATTERN,
    MAX_PAGES,
    PODS_PATH,
    QUEUED_PODS_PATH,
    QUEUED_STATUS,
)

logger = logging.getLogger(__name__)


class _OutOfTimeError(Exception):
    """The cancel's budget ended before the next call."""


class _Budget:
    """The cancel's deadline on the monotonic clock."""

    def __init__(self, budget_s: float) -> None:
        """Start the budget now."""
        self.deadline = time.monotonic() + budget_s

    def remaining_s(self) -> float:
        """Return the seconds left (0 once spent)."""
        return max(self.deadline - time.monotonic(), 0)


class CompetitorCancel:
    """One best-effort pass that cancels the run's other queued pods, in a daemon thread."""

    def __init__(  # noqa: WPS211 - each argument is a distinct fact of the pass
        self,
        session: ApiSession,
        run_id: str,
        pod_id: str,
        budget_s: float,
        ready: threading.Event,
    ) -> None:
        """Prepare the pass; it starts with `start` and waits for `ready` (the `engine_ready` status in R2)."""
        self._session = session
        self._run_id = run_id
        self._pod_id = pod_id
        self._budget = _Budget(budget_s)
        self._ready = ready
        self._thread = threading.Thread(target=self._run, name="competitor-cancel", daemon=True)

    def start(self) -> None:
        """Start the pass in the background."""
        self._thread.start()

    def wait(self) -> None:
        """Wait for the pass, at most until its budget ends (a stuck call is left to its daemon thread)."""
        self._thread.join(self._budget.remaining_s())

    def _run(self) -> None:
        try:
            self._cancel_competitors()
        except _OutOfTimeError:
            logger.warning(
                "the cancel of run %s's other queued pods ran out of time; the desktop cancels the rest", self._run_id
            )
        except PodApiError as error:
            if error.status in HTTP_REFUSED:
                _log_refusal()
            else:
                logger.warning("could not cancel run %s's other queued pods: %s", self._run_id, error)
        except Exception:
            logger.exception("the cancel of run %s's other queued pods failed", self._run_id)

    def _cancel_competitors(self) -> None:
        if not self._ready.wait(self._budget.remaining_s()):
            logger.warning("engine_ready was not published in time: no queued pod of run %s is cancelled", self._run_id)
            return
        name = self._own_name()
        parsed = None if name is None else parse_pod_name(name)
        if name is None or parsed is None or parsed.run_id != self._run_id:
            logger.warning("this pod's name is not run %s's pod name: no queued pod is cancelled", self._run_id)
            return
        targets = [queued for queued in self._queued_pods() if self._is_competitor(queued, name)]
        counts: Counter[str] = Counter()
        for queued in targets:
            outcome = self._cancel_one(str(queued.queued_pod_id))
            counts[outcome.split(" ")[0]] += 1
            logger.info("cancelling queued pod %s of run %s: %s", queued.queued_pod_id, self._run_id, outcome)
            if outcome.startswith("refused"):
                _log_refusal()
                break
        logger.info(
            "run %s's other queued pods: %d found, %d cancelled, %d refused, %d failed",
            self._run_id,
            len(targets),
            counts["cancelled"],
            counts["refused"],
            counts["failed"],
        )

    def _own_name(self) -> str | None:
        path = f"{PODS_PATH}/{quote(self._pod_id, safe='')}"
        body = self._call("GET", path, "own pod")
        if body is None:
            return None
        try:
            return OwnPod.model_validate_json(body).name
        except ValidationError:  # its message echoes response data: never logged
            return None

    def _queued_pods(self) -> list[QueuedPod]:
        """Return the queued pods of at most `MAX_PAGES` pages (more is logged; the desktop cancels the rest)."""
        listed: list[QueuedPod] = []
        query = ""
        for _ in range(MAX_PAGES):
            body = self._call("GET", f"{QUEUED_PODS_PATH}{query}", "queued pods") or b"{}"
            page = _page(body)
            listed.extend(page.entries)
            cursor = page.pagination.next_cursor
            if not page.pagination.has_next_page or not cursor:
                return listed
            query = f"?{urlencode({CURSOR_PARAMETER: cursor})}"
        logger.warning(
            "the queued-pod list has more than %d pages: only run %s's queued pods on them are cancelled",
            MAX_PAGES,
            self._run_id,
        )
        return listed

    def _is_competitor(self, queued: QueuedPod, name: str) -> bool:
        """Return whether the queued pod is another one of this run still waiting (its id fit for a path)."""
        queued_id = queued.queued_pod_id or ""
        usable = re.fullmatch(ITEM_ID_PATTERN, queued_id) is not None
        waiting = queued.status == QUEUED_STATUS and queued.name == name
        return usable and waiting and queued.pod_id != self._pod_id

    def _cancel_one(self, queued_id: str) -> str:
        """Cancel one queued pod; return the outcome as logged ("cancelled", "refused (HTTP 403)", "failed (...)")."""
        try:
            self._call("DELETE", f"{QUEUED_PODS_PATH}/{queued_id}", "queued pod")
        except PodApiError as error:
            if error.status in HTTP_REFUSED:
                return f"refused (HTTP {error.status})"
            return f"failed ({error})"
        return "cancelled"

    def _call(self, method: str, path: str, what: str) -> bytes | None:
        remaining_s = self._budget.remaining_s()
        if remaining_s <= 0:
            raise _OutOfTimeError
        timeout_s = min(HTTP_TIMEOUT_S, remaining_s)
        return self._session.request(method, path, what=what, timeout_s=timeout_s)


def competitor_cancel(config: WorkerConfig, ready: threading.Event) -> CompetitorCancel | None:
    """Return the pass for this pod, or None (logged) when it cannot run: no pod key, or not on Runpod.

    `ready` is set once the status with `engine_ready` is in R2; the pass waits for it.
    """
    api_key = config.runpod_api_key
    if api_key is None or config.pod_id == LOCAL_POD_ID:
        logger.info("no pod key: the run's other queued pods are left to the desktop")
        return None
    try:
        session = ApiSession(config.runpod_api_base_url, api_key.get_secret_value())
    except ValueError:
        logger.warning("refusing the Runpod API base URL: the run's other queued pods are left to the desktop")
        return None
    return CompetitorCancel(session, config.run_id, config.pod_id, config.competitor_cancel_budget_s, ready)


def _page(body: bytes) -> QueuedPodPage:
    try:
        return QueuedPodPage.model_validate_json(body)
    except (ValidationError, json.JSONDecodeError):  # its message echoes response data: never passed on
        msg = "GET queued pods: unexpected response shape"
        raise PodApiError(msg) from None


def _log_refusal() -> None:
    logger.warning("the pod key may not cancel queued pods; the desktop does it")
