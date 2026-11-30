"""The live run leases `refresh_status` stores for the run scope (architecture §3.9 "Run scope").

The leases are judged as the launch's activity check judges them (`runs/leases.py`
`may_still_run`), by the run ids of the live Runpod entries (`runs/pods.py`): a lease older than
the settle time whose run has no live entry is not stored, and a recent one whose run is not
listed yet counts only until its settle time ends (the next refresh judges it again). The lists
the refresh already read are used; with none read (no open run, nothing to collect), they are
read here while a live lease is in R2, but not again after the refresh's own read failed. Fail
closed: without a Runpod key, or when the lists or a lookup fail (logged, not raised), every live
lease is stored as read.
"""

import logging
from datetime import datetime
from functools import partial

from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runpod.access import api_failure
from transcribe_ui.runpod.client import RunpodClient
from transcribe_ui.runpod.errors import RunpodApiError
from transcribe_ui.runs.leases import LAUNCH_SETTLE, live_leases, may_still_run
from transcribe_ui.runs.pods import listed_sources
from transcribe_ui.runs.settling import Listed, RefreshLists
from transcribe_ui.state.classes import LiveLease
from transcribe_ui.state.leases import replace_known_leases
from transcribe_ui.storage.r2 import ObjectStore

logger = logging.getLogger(__name__)

# The run ids of the live Runpod entries (None: a name that is not the app's).
type RunIds = set[str | None]


def remember_leases(
    context: RequestContext,
    store: ObjectStore,
    client: RunpodClient | None,
    lists: RefreshLists,
) -> None:
    """Read the live leases, then store those whose run may still be live (`waits_for_current_run`).

    `client` is None without a Runpod key; `lists` holds the lists the refresh read, if any. R2 and
    Runpod are read outside the transaction.

    Raises:
        StorageError: R2 could not be read (the stored leases stay as they were).
    """
    now = context.ports.clock.now()
    leases = live_leases(store, now)
    in_lists = None if client is None else _lease_lists(client, lists, leases, now)
    kept = leases if in_lists is None else _judged(leases, in_lists, now)
    with context.ports.state.session() as session:
        replace_known_leases(session, kept)


def _lease_lists(
    client: RunpodClient,
    lists: RefreshLists,
    leases: tuple[LiveLease, ...],
    now: datetime,
) -> RunIds | None:
    """Return the run ids of the live Runpod entries; None when unknown (every lease counts).

    Nothing is read without leases, nor after the refresh's own read failed (logged there); lists
    that cannot be read here are logged.
    """
    # Any live lease reads the lists when the refresh read none: an orphan lease too (its pod
    # request never created a pod, so it is never stored), on every refresh until its deadline.
    # Accepted: the lists are two GETs, and such a lease is rare.
    if not leases or lists.failed:
        return None
    pods = client.pods
    try:
        found = Listed.read(pods) if lists.listed is None else lists.listed
        sources = listed_sources(found, pods, now)
    except RunpodApiError as error:
        failure = api_failure(error).code
        logger.warning("The Runpod lists could not be read (%s); every live run lease counts", failure)
        return None
    return {source.run_id for source in sources}


def _judged(leases: tuple[LiveLease, ...], in_lists: RunIds, now: datetime) -> list[LiveLease]:
    """Return the leases that may still run, each counting at most until its settle time ends while its run is not listed."""
    still = partial(may_still_run, in_lists=in_lists, now=now)
    counted = [lease for lease in leases if still(lease)]
    return [_until_settled(lease, in_lists) for lease in counted]


def _until_settled(lease: LiveLease, in_lists: RunIds) -> LiveLease:
    written = lease.written_at
    if written is None or lease.run_id in in_lists:
        return lease
    settled = written + LAUNCH_SETTLE
    return lease.model_copy(update={"until": min(lease.until, settled)})
