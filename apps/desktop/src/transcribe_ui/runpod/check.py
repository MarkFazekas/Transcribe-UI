"""The Runpod half of `check_credentials`, and `check_runpod_key`: what may the key do?

Each scope of `REQUIRED_SCOPES` is probed with a harmless call (`runpod/scopes.py`), all at
once; every missing one is reported together, in that order. A key missing exactly the write
scopes is a "Read Only" key: the app then only watches the cloud (architecture §3.6). The checks
use short limits (2 attempts, 5 s connect, 10 s read, waits of at most 1 s), like the R2 check,
stop on the request's cancel token, and never parse a body (pods carry secrets in their `env`).
"""

from collections.abc import Mapping

from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.credentials.checks import failed_check
from transcribe_ui.credentials.classes import CredentialName, ServiceCheck
from transcribe_ui.runpod.access import api_failure, missing_scopes_error
from transcribe_ui.runpod.classes import CheckRunpodKeyRequest, CheckRunpodKeyResponse
from transcribe_ui.runpod.constants import (
    ERROR_RUNPOD_KEY_READ_ONLY,
    REQUIRED_SCOPES,
    RUNPOD_CHECK_PASSED,
    RUNPOD_CHECK_PASSED_CODE,
    RUNPOD_CHECK_READ_ONLY,
)
from transcribe_ui.runpod.errors import RunpodApiError
from transcribe_ui.runpod.scopes import key_access

# Credentials typed into a form, tried instead of the stored ones (None or empty: the stored ones).
type Given = Mapping[CredentialName, str] | None


def check_runpod(context: RequestContext, given: Given = None) -> ServiceCheck:
    """Probe every required scope with the stored key (the one `given` instead, when there is one)."""
    try:
        missing = probe_missing(context, given)
    except CancelledError:
        raise
    except DomainError as error:
        return failed_check("runpod", error)
    access = key_access(missing)
    if access == "full":
        return ServiceCheck(service="runpod", outcome="ok", code=RUNPOD_CHECK_PASSED_CODE, message=RUNPOD_CHECK_PASSED)
    if access == "read_only":
        details = {"missing_scopes": list(missing)}
        return ServiceCheck(
            service="runpod",
            outcome="read_only",
            code=ERROR_RUNPOD_KEY_READ_ONLY,
            message=RUNPOD_CHECK_READ_ONLY,
            details=details,
        )
    return failed_check("runpod", missing_scopes_error(missing))


def check_runpod_key(request: CheckRunpodKeyRequest, context: RequestContext) -> CheckRunpodKeyResponse:
    """Report what the key may do: every scope, read-only, or limited (with the missing scopes).

    Raises:
        DomainError: `credentials_missing` or `credentials_invalid` from the store,
            `runpod_key_rejected`, `runpod_key_refused` (every probe refused) or `cloud_unreachable`.
    """
    missing = probe_missing(context, request.given())
    if set(missing) >= set(REQUIRED_SCOPES):
        raise missing_scopes_error(missing)
    return CheckRunpodKeyResponse(access=key_access(missing), missing_scopes=missing)


def probe_missing(context: RequestContext, given: Given = None) -> tuple[str, ...]:
    """Return the required scopes the stored key (or the one `given`) lacks, in `REQUIRED_SCOPES` order.

    Raises:
        DomainError: `credentials_missing` or `credentials_invalid` from the store, or the
            failure of the probes (`runpod_key_rejected`, `cloud_unreachable`), raised outside
            the `except` block, so nothing of the call is chained.
    """
    ports = context.ports
    api_key = ports.credentials.runpod_api_key(given)
    try:
        with ports.runpod.check_client(api_key, context.cancel.is_cancelled) as client:
            return client.scopes.missing()
    except RunpodApiError as error:
        failure = api_failure(error)
    raise failure
