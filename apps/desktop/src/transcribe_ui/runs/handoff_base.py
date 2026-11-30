"""What the refresh of a multi-queue run shares (`runs/handoff.py`): its inputs, the deadline, the release records."""

from dataclasses import dataclass
from datetime import datetime

from transcribe_ui.api.errors import DomainError
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runpod.pods import PodsApi
from transcribe_ui.runs.cloud import LazyStore
from transcribe_ui.runs.deadline_stop import stop_past_deadline
from transcribe_ui.runs.ending import desktop_deadline
from transcribe_ui.runs.following import Followed, follow_pod
from transcribe_ui.runs.payloads import RunPayload
from transcribe_ui.runs.records import read_payload, read_run
from transcribe_ui.runs.refreshed import Refreshed, Report
from transcribe_ui.runs.released import record_listed
from transcribe_ui.runs.settling import Listed
from transcribe_ui.state.store import LocalState


@dataclass(frozen=True)
class HandoffRefresh:
    """What one refresh follows a multi-queue run with: the request, the pods API, R2 and the lists read once."""

    context: RequestContext
    pods: PodsApi
    store: LazyStore
    listed: Listed

    @property
    def state(self) -> LocalState:
        """Return the local state."""
        return self.context.ports.state

    def now(self) -> datetime:
        """Return the time now."""
        return self.context.ports.clock.now()

    def payload(self, run_id: str) -> RunPayload:
        """Return the run's payload as recorded now."""
        return read_payload(self.state, run_id)

    def name(self, run_id: str) -> str:
        """Return the run's pod name."""
        return read_run(self.state, run_id).pod_name

    def follow(self, run_id: str) -> Followed:
        """Read the pod the run follows (listed, else by id) and record the sighting; whether it is gone.

        Raises:
            DomainError: The read by id failed.
        """
        run = read_run(self.state, run_id)
        return follow_pod(self.state, self.pods, run, self.listed, self.now())

    def record_releases(self, run_id: str) -> DomainError | None:
        """List the run's release reports and record the new ones; return the R2 error that kept them from being read.

        Raises:
            CancelledError: The request was cancelled.
        """
        return record_listed(self.store, self.state, run_id, self.now())


def deadline_checked(refresh: HandoffRefresh, run_id: str, report: Report, *, read: bool) -> Refreshed:
    """Return the run's refresh; past its deadline, stop all of it (verified) and fail it first, whatever R2 does."""
    worker, failure = report
    if refresh.now() < desktop_deadline(refresh.payload(run_id)):
        return Refreshed(run_id, worker, failure=failure, read=read)
    stop_error, stop_failure = stop_past_deadline(refresh.context, refresh.pods, run_id, worker)
    return Refreshed(run_id, worker, stop_error, stop_failure or failure, read=read)


def undecided(refresh: HandoffRefresh, run_id: str, failure: DomainError | None = None) -> Refreshed:
    """Return the refresh of a run nothing is decided for now (no report read): only the deadline applies."""
    return deadline_checked(refresh, run_id, (None, failure), read=False)
