"""Runpod writes refused to a read-only key: one code for every frontend (architecture §3.6).

A write the key has no scope for answers 403, which a request reports as
`runpod_key_missing_scope` naming that scope. For a write scope, the key's scopes are then
probed (`runpod/check.py`): a "Read Only" key (every read scope, no write scope) gets
`runpod_key_read_only` instead, the refusal the GUI's disabled buttons and the CLI share. Any
other answer of the probes keeps the original error. `launch_worker` and `delete_backup_volume`
also probe first (`refuse_read_only_key`), so a read-only key is refused before anything is
recorded or asked; that probe fails open.
"""

from collections.abc import Callable
from dataclasses import dataclass

from transcribe_ui.api.classes import Response
from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runpod.access import read_only_error
from transcribe_ui.runpod.check import probe_missing
from transcribe_ui.runpod.constants import ERROR_RUNPOD_KEY_SCOPE, WRITE_SCOPES
from transcribe_ui.runpod.scopes import key_access

# A request runner: the request and its context in, the response out.
type RequestRunner[RequestT] = Callable[[RequestT, RequestContext], Response]


def refine_write_refusal(context: RequestContext, error: DomainError) -> DomainError:
    """Return `runpod_key_read_only` for a write refused to a read-only key, else the error itself."""
    if error.code != ERROR_RUNPOD_KEY_SCOPE or error.details.get("scope") not in WRITE_SCOPES:
        return error
    try:
        missing = probe_missing(context)
    except DomainError:
        # The probes failed (or the request was cancelled): the refusal stands as it was.
        return error
    if key_access(missing) == "read_only":
        return read_only_error()
    return error


@dataclass(frozen=True)
class RefusingReadOnly[RequestT]:
    """A request runner whose Runpod write refused to a read-only key answers `runpod_key_read_only`."""

    run: RequestRunner[RequestT]

    def __call__(self, request: RequestT, context: RequestContext) -> Response:
        """Run the request; a write refusal is refined (`refine_write_refusal`)."""
        try:
            return self.run(request, context)
        except DomainError as error:
            refined = refine_write_refusal(context, error)
            if refined is error:
                raise
        # Raised outside the `except` block: the refined error stands for the original one.
        raise refined


def refuse_read_only_key(context: RequestContext) -> None:
    """Refuse a key the probes show read-only, before a request records or asks anything (fail open).

    Only a consistent probe set (every read scope granted, every write scope refused) refuses.
    Probes that fail, or answer anything else, let the request go on: its own write then meets
    Runpod's answer, and a 403 there is refined by `RefusingReadOnly`. So a write probe that a
    key with the scope answers unexpectedly (unverified, `research/runpod.md`) never blocks it.

    Raises:
        DomainError: `runpod_key_read_only`.
        CancelledError: The request was cancelled during the probes.
    """
    try:
        missing = probe_missing(context)
    except CancelledError:
        raise
    except DomainError:
        return
    if key_access(missing) == "read_only":
        raise read_only_error()
