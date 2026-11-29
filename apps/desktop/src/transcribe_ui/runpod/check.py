"""The Runpod half of `check_credentials`: does the key work, and has it every required scope?

Each scope of `REQUIRED_SCOPES` is probed with a harmless call (`runpod/scopes.py`), all at
once; every missing one is reported together, in that order. The check uses short limits (2
attempts, 5 s connect, 10 s read, waits of at most 1 s), like the R2 check, stops on the
request's cancel token, and never parses a body (pods carry secrets in their `env`).
"""

from collections.abc import Mapping

from transcribe_ui.api.errors import DomainError
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.credentials.checks import failed_check
from transcribe_ui.credentials.classes import CredentialName, ServiceCheck
from transcribe_ui.runpod.access import api_failure, missing_scopes_error
from transcribe_ui.runpod.constants import RUNPOD_CHECK_PASSED, RUNPOD_CHECK_PASSED_CODE
from transcribe_ui.runpod.errors import RunpodApiError


def check_runpod(context: RequestContext, given: Mapping[CredentialName, str] | None = None) -> ServiceCheck:
    """Probe every required scope with the stored key (the one `given` instead, when there is one)."""
    ports = context.ports
    try:
        api_key = ports.credentials.runpod_api_key(given)
    except DomainError as error:
        return failed_check("runpod", error)
    try:
        with ports.runpod.check_client(api_key, context.cancel.is_cancelled) as client:
            missing = client.scopes.missing()
    except RunpodApiError as error:
        return failed_check("runpod", api_failure(error))
    if missing:
        return failed_check("runpod", missing_scopes_error(missing))
    return ServiceCheck(service="runpod", outcome="ok", code=RUNPOD_CHECK_PASSED_CODE, message=RUNPOD_CHECK_PASSED)
