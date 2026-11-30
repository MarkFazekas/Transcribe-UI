"""Pods and queued pods of the Runpod API (architecture §3.7)."""

from collections.abc import Callable
from functools import partial

from transcribe_ui.runpod.bodies import CreatePod
from transcribe_ui.runpod.calls import Call, Endpoint
from transcribe_ui.runpod.constants import (
    HTTP_ACCEPTED,
    POD_STATUSES,
    PODS_PATH,
    QUEUED_POD_STATUSES,
    QUEUED_PODS_PATH,
    SCOPE_PODS_READ,
    SCOPE_PODS_WRITE,
)
from transcribe_ui.runpod.errors import AmbiguousCreateError
from transcribe_ui.runpod.parsing import parse_body
from transcribe_ui.runpod.session import RunpodHttp
from transcribe_ui.runpod.timing import BeforeAttempt, OnRetry, ignore_retry
from transcribe_ui.runpod.wire import Pod, PodPage, QueuedPod, QueuedPodPage


class PodsApi:
    """Pods and queued pods (both under the pods scopes)."""

    def __init__(self, http: RunpodHttp) -> None:
        """Use this session."""
        self._http = http
        self._pods = Endpoint(PODS_PATH, "pod", "pods", SCOPE_PODS_READ, SCOPE_PODS_WRITE)
        self._queued = Endpoint(QUEUED_PODS_PATH, "queued pod", "queued pods", SCOPE_PODS_READ, SCOPE_PODS_WRITE)

    def list_pods(self) -> tuple[Pod, ...]:
        """Return every pod of the account (all pages; terminated ones too while listed)."""
        call = self._pods.listing()
        return self._http.collect(call, PodPage, lambda page: page.pods)

    def list_queued_pods(self) -> tuple[QueuedPod, ...]:
        """Return every queued pod of the account, whatever its status (all pages)."""
        call = self._queued.listing()
        return self._http.collect(call, QueuedPodPage, lambda page: page.queued_pods)

    def get_pod(self, pod_id: str) -> Pod | None:
        """Return the pod, or None if Runpod does not know it (404)."""
        return self._http.fetch(self._pods.read(pod_id), Pod)

    def get_queued_pod(self, queued_pod_id: str) -> QueuedPod | None:
        """Return the queued pod, or None if Runpod does not know it (404)."""
        return self._http.fetch(self._queued.read(queued_pod_id), QueuedPod)

    def create(
        self,
        body: CreatePod | Callable[[], CreatePod],
        before_attempt: BeforeAttempt | None = None,
        on_retry: OnRetry = ignore_retry,
    ) -> Pod | QueuedPod:
        """Create a pod: 201 gives the pod, 202 (with `queue`) the queued pod.

        `before_attempt` runs before each attempt is sent (the caller records the time). `body`
        may be a function giving each attempt's body, asked after `before_attempt` (a body that
        depends on the time, such as one whose `queue` must not expire before it is sent).
        `on_retry` gets the status of each refusal that is retried (a 429; None after a failed
        connection), so a cancel during the retries can keep the last refusal.

        Raises:
            AmbiguousCreateError: The outcome is unknown, or the body's status does not fit the
                answer (a pod status for 201, a queued-pod status for 202); look the name up
                instead of retrying.
        """
        make = _maker(body)
        call = self._create_call(make)
        rebuild = partial(self._create_call, make)
        response = self._http.require(call, before_attempt, rebuild, on_retry)
        if response.status_code == HTTP_ACCEPTED:
            created: Pod | QueuedPod = parse_body(call, response, QueuedPod)
            known = QUEUED_POD_STATUSES
        else:
            created = parse_body(call, response, Pod)
            known = POD_STATUSES
        if created.status not in known:
            msg = f"{call.label}: unexpected status in the answer; it may have taken effect"
            raise AmbiguousCreateError(msg, status=response.status_code, scope=call.scope)
        return created

    def terminate(self, pod_id: str) -> bool:
        """Terminate a pod; return False if Runpod does not know it (404)."""
        return self._http.send(self._pods.delete(pod_id)) is not None

    def cancel_queued(self, queued_pod_id: str) -> bool:
        """Cancel a queued pod (a pod it already created stays); False if unknown (404)."""
        return self._http.send(self._queued.delete(queued_pod_id)) is not None

    def _create_call(self, make: Callable[[], CreatePod]) -> Call:
        """Return the create call of the body `make` gives now."""
        return self._pods.create(make().body())


def _maker(body: CreatePod | Callable[[], CreatePod]) -> Callable[[], CreatePod]:
    """Return a function giving each attempt's body: the body itself, or the given function."""
    if isinstance(body, CreatePod):
        return lambda: body
    return body
