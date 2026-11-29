"""Handlers of `store_credentials`, `credentials_status` and `check_credentials` (DB-free, §3.6)."""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager

from transcribe_ui.api.errors import DomainError
from transcribe_ui.api.ports import Ports, RequestContext
from transcribe_ui.credentials.checks import failed_check
from transcribe_ui.credentials.classes import (
    CheckCredentialsRequest,
    CheckCredentialsResponse,
    CredentialName,
    CredentialsStatusRequest,
    CredentialsStatusResponse,
    ServiceCheck,
    StoreCredentialsRequest,
    StoreCredentialsResponse,
)
from transcribe_ui.credentials.constants import R2_CHECK_PASSED, R2_CHECK_PASSED_CODE, R2_CREDENTIALS
from transcribe_ui.runpod.check import check_runpod
from transcribe_ui.storage.client import CHECK_LIMITS, bucket_identity, open_object_store
from transcribe_ui.storage.r2 import R2ObjectStore


def store_credentials(request: StoreCredentialsRequest, context: RequestContext) -> StoreCredentialsResponse:
    """Store the request's credentials in the keyring; the response names them, never the values."""
    stored = context.ports.credentials.store(request.given())
    return StoreCredentialsResponse(stored=stored)


def credentials_status(_request: CredentialsStatusRequest, context: RequestContext) -> CredentialsStatusResponse:
    """Report which credentials are set and where from, and whether the Runpod key counts as set."""
    lookup = context.ports.credentials.lookup()
    return CredentialsStatusResponse(
        keyring=lookup.keyring,
        credentials=lookup.statuses(),
        runpod_key_set=lookup.runpod_key_set(),
        r2_set=lookup.r2_set(),
    )


def check_credentials(request: CheckCredentialsRequest, context: RequestContext) -> CheckCredentialsResponse:
    """Try the credentials: R2 lists one key of the bucket, Runpod probes every scope (short timeouts, 2 attempts).

    The credentials the request gives are tried instead of the stored ones; nothing is stored.
    """
    given = request.given()
    context.check_cancelled()
    r2 = _check_r2(context, given)
    context.check_cancelled()
    return CheckCredentialsResponse(checks=(r2, check_runpod(context, given)))


def _check_r2(context: RequestContext, given: Mapping[CredentialName, str]) -> ServiceCheck:
    try:
        with _check_store(context.ports, given) as store:
            store.check_access()
    except DomainError as error:
        return failed_check("r2", error)
    return ServiceCheck(service="r2", outcome="ok", code=R2_CHECK_PASSED_CODE, message=R2_CHECK_PASSED)


@contextmanager
def _check_store(ports: Ports, given: Mapping[CredentialName, str]) -> Iterator[R2ObjectStore]:
    """Yield the store to check: on the app's kept client, or with given R2 credentials on one closed afterwards.

    Credentials typed but not saved (the set-up wizard, possibly wrong) never reach the cache.

    Raises:
        DomainError: `credentials_missing` or `credentials_invalid`; `StorageError` when the
            client cannot be built.
    """
    if not any(name in given for name in R2_CREDENTIALS):
        yield open_object_store(ports.credentials, ports.r2_clients, CHECK_LIMITS, given)
        return
    r2 = ports.credentials.r2(given)
    with ports.r2_clients.single_use(r2, CHECK_LIMITS) as client:
        yield R2ObjectStore(client, r2.bucket, identity=bucket_identity(r2))
