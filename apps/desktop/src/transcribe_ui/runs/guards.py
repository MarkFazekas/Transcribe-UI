"""What must hold before `launch_worker` records a run: no run active, no cleanup left pending, a key that may start."""

from sqlalchemy import func, select

from transcribe_ui.api.ports import RequestContext
from transcribe_ui.batches.actions import stored_name
from transcribe_ui.runpod.write_access import refuse_read_only_key
from transcribe_ui.runs.activity import check_activity
from transcribe_ui.runs.cloud import CloudAccess
from transcribe_ui.runs.constants import CLEANUP_PENDING_PATH
from transcribe_ui.runs.errors import CleanupPendingError, RunActiveError
from transcribe_ui.state.models import BatchRow
from transcribe_ui.state.store import LocalState


def require_no_run(context: RequestContext, cloud: CloudAccess) -> None:
    """Refuse while any sign of a worker run exists (a straggler included).

    Raises:
        RunActiveError: A run is active (`run_active`).
        ActivityUnknownError: The run activity cannot be checked (`cloud_unreachable`).
    """
    activity = check_activity(context.ports.state, cloud, context.ports.clock.now())
    if activity.active:
        raise RunActiveError(activity.sources)


def require_no_pending_cleanup(state: LocalState) -> None:
    """Refuse while a cloud cleanup was recorded but not finished (`cleanup_cloud` interrupted).

    Its batch's manifest or audio may still be in R2 although the batch counts as cleaned up, so
    a worker started now could transcribe it; repeating the cleanup finishes it.

    Raises:
        CleanupPendingError: The batches whose cleanup must be repeated, by id and name (`cleanup_pending`).
    """
    marked = func.json_extract(BatchRow.payload, CLEANUP_PENDING_PATH).is_not(None)
    query = select(BatchRow).where(marked).order_by(BatchRow.batch_id)
    with state.session() as session:
        pending = {row.batch_id: stored_name(row) for row in session.scalars(query)}
    if pending:
        raise CleanupPendingError(pending)


def require_can_start(context: RequestContext) -> None:
    """Refuse a read-only key before anything is asked or recorded (probes that fail let the launch go on).

    Raises:
        DomainError: `runpod_key_read_only`.
    """
    refuse_read_only_key(context)
