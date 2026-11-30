"""The desktop's stop of a run past its deadline, as `refresh_status` makes it (architecture §3.7).

A stop that could not be sent or checked is the run's `stop_error`, and the refresh raises it
once every run was handled (the next refresh tries again). A read-only Runpod key can never
stop it (`runpod_key_read_only`, §3.6): that is recorded as the `stop_error`, and the refresh
goes on without failing (the pod stops itself at its time limit, §5.2). Once recorded, a refusal
of the same key is not probed again at every poll; the stop is still tried (one call), so a key
with write permission stored meanwhile stops the pod at the next poll. The skip goes by the
recorded `stop_error`, not by the key: a key stored meanwhile that lacks only the pods' write
scope is still reported as read-only, not as `runpod_key_missing_scope` (accepted: both mean
that the key cannot stop the pod, and the pod stops itself).
"""

from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runpod.constants import ERROR_RUNPOD_KEY_READ_ONLY, ERROR_RUNPOD_KEY_SCOPE
from transcribe_ui.runpod.pods import PodsApi
from transcribe_ui.runpod.write_access import refine_write_refusal
from transcribe_ui.runs.ending import stop_at_deadline
from transcribe_ui.runs.records import read_payload
from transcribe_ui.runs.worker import WorkerReport

# The run's stop error code (None: stopped), and the error the refresh raises once every run was handled.
type DeadlineStop = tuple[str | None, DomainError | None]


def stop_past_deadline(
    context: RequestContext, pods: PodsApi, run_id: str, worker: WorkerReport | None
) -> DeadlineStop:
    """Stop the run's pod (verified) and fail the run; return its stop error and the error to raise.

    Raises:
        CancelledError: The request was cancelled.
    """
    ports = context.ports
    try:
        return stop_at_deadline(ports.state, pods, run_id, worker, ports.clock), None
    except CancelledError:
        raise
    except DomainError as error:
        failure = error
    recorded = read_payload(ports.state, run_id).stop_error
    if recorded == ERROR_RUNPOD_KEY_READ_ONLY and failure.code == ERROR_RUNPOD_KEY_SCOPE:
        # The read-only key refused again: known already, so the scopes are not probed again.
        return recorded, None
    refused = refine_write_refusal(context, failure)
    if refused.code == ERROR_RUNPOD_KEY_READ_ONLY:
        return refused.code, None
    return failure.code, failure
