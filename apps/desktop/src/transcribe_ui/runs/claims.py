"""A multi-queue run's claim in R2, as the desktop reads it (plans/secure-gpus.md §5a).

The claim (`runs/<run_id>/claim.json`) names the pod that owns the run: the first pod whose GPU
passed its self-test. Only a conditional put creates it, so while it exists no other pod can
claim; the desktop only reads it (the collection deletes it with the run's other objects).
"""

import logging
from dataclasses import dataclass

from transcribe_contracts.claim_layout import run_claim_key
from transcribe_contracts.claims import RunClaim
from transcribe_contracts.errors import ContractError
from transcribe_contracts.reading import read_run_claim
from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.runs.cloud import LazyStore
from transcribe_ui.storage.r2 import ObjectStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ClaimRead:
    """The run's claim as read: the claim (None: there is none), or unreadable (invalid, another major, another run)."""

    claim: RunClaim | None
    readable: bool = True


def read_claim(store: ObjectStore, run_id: str) -> ClaimRead:
    """Return the run's claim as stored.

    Raises:
        StorageError: R2 could not be read.
    """
    key = run_claim_key(run_id)
    body = store.read(key)
    if body is None:
        return ClaimRead(None)
    try:
        return ClaimRead(read_run_claim(key, body))
    except ContractError as error:
        # The error's text quotes worker-written values: only its type is logged.
        logger.warning("Run %s: its claim cannot be read (%s)", run_id, type(error).__name__)
        return ClaimRead(None, readable=False)


def read_claim_once(store: LazyStore, run_id: str) -> tuple[ClaimRead, DomainError | None]:
    """Return the run's claim, or (unreadable) the R2 error that kept it from being read (logged).

    Raises:
        CancelledError: The request was cancelled.
    """
    try:
        return read_claim(store.get(), run_id), None
    except CancelledError:
        raise
    except DomainError as error:
        logger.warning("Run %s: its claim could not be read (%s); nothing is decided for it now", run_id, error.code)
        return ClaimRead(None, readable=False), error
