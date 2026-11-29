"""Which of the required scopes a Runpod API key has (the Runpod half of `check_credentials`).

Runpod has no endpoint that tells a key's scopes (`GET /v2/account` gives only the account's id
and e-mail), so each scope of `REQUIRED_SCOPES` is probed with a call that can never create,
change or delete anything, even with every scope: a read scope lists its collection (the pods
with `limit=1`; no body is parsed: pods carry secrets in their `env`), a write scope deletes an
id no object can have (`SCOPE_PROBE_ID`). A 403 means the scope is missing; any other answer
of the API (2xx, 400, 404, 409, 422) means the key may use it. A 401 or a failure of the API
fails the whole check. The probes run concurrently, so the check takes about one call's time.
"""

from concurrent.futures import ThreadPoolExecutor

from transcribe_ui.runpod import constants
from transcribe_ui.runpod.calls import Call, Endpoint, item_path
from transcribe_ui.runpod.errors import RunpodApiError
from transcribe_ui.runpod.session import RunpodHttp


def _endpoints() -> tuple[Endpoint, ...]:
    return (
        Endpoint(constants.PODS_PATH, "pod", "pods", constants.SCOPE_PODS_READ, constants.SCOPE_PODS_WRITE),
        Endpoint(
            constants.TEMPLATES_PATH,
            "template",
            "templates",
            constants.SCOPE_TEMPLATES_READ,
            constants.SCOPE_TEMPLATES_WRITE,
        ),
        Endpoint(
            constants.SECRETS_PATH, "secret", "secrets", constants.SCOPE_SECRETS_READ, constants.SCOPE_SECRETS_WRITE
        ),
        Endpoint(
            constants.GLOBAL_VOLUMES_PATH,
            "global volume",
            "global volumes",
            constants.SCOPE_VOLUMES_READ,
            constants.SCOPE_VOLUMES_WRITE,
        ),
    )


def scope_probes() -> dict[str, Call]:
    """Return the harmless call that needs each required scope, by scope."""
    probes: dict[str, Call] = {}
    for endpoint in _endpoints():
        # The pod list pages (`limit=1` keeps it short); the others are listed as the app lists them.
        query = {constants.LIMIT_PARAMETER: "1"} if endpoint.path == constants.PODS_PATH else None
        probes[endpoint.read_scope] = endpoint.listing(query)
        # Deletes an id no object can have: with the scope the answer is a 404 (or 400), never a deletion.
        probes[endpoint.write_scope] = Call(
            "DELETE",
            item_path(endpoint.path, constants.SCOPE_PROBE_ID),
            endpoint.one,
            endpoint.write_scope,
            missing_ok=True,
        )
    probes[constants.SCOPE_CATALOG_READ] = Call(
        "GET", constants.GPU_CATALOG_PATH, "gpu types", constants.SCOPE_CATALOG_READ
    )
    return {scope: probes[scope] for scope in constants.REQUIRED_SCOPES}


class ScopesApi:
    """The scope probes of a key."""

    def __init__(self, http: RunpodHttp) -> None:
        """Probe over this connection."""
        self._http = http

    def missing(self) -> tuple[str, ...]:
        """Return the required scopes the key lacks, in `REQUIRED_SCOPES` order (empty: it has them all).

        Raises:
            RunpodApiError: The key was rejected (401) or the API failed for a probe.
        """
        probes = scope_probes()
        with ThreadPoolExecutor(max_workers=len(probes)) as pool:
            granted = list(pool.map(self._granted, probes.values()))
        answers = zip(probes, granted, strict=True)
        return tuple(scope for scope, has in answers if not has)

    def _granted(self, call: Call) -> bool:
        try:
            self._http.send(call)
        except RunpodApiError as error:
            if error.status == constants.HTTP_FORBIDDEN:
                return False
            if error.status in constants.SCOPE_PROBE_ANSWERS:
                return True
            raise
        return True
