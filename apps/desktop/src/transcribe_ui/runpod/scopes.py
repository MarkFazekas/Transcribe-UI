"""Which of the required scopes a Runpod API key has (the Runpod half of `check_credentials`).

Runpod has no endpoint that tells a key's scopes (`GET /v2/account` gives only the account's id
and e-mail), so each scope of `REQUIRED_SCOPES` is probed with a call that can never create,
change or delete anything, even with every scope:

- a read scope lists its collection (the pods with `limit=1`; no body is parsed: pods carry
  secrets in their `env`); only a 2xx means the key has it;
- a write scope deletes an id no object can have (`SCOPE_PROBE_ID`); a 2xx or any 4xx but 401,
  403 and 429 means the key has it (lenient: the answer with the scope is not verified yet,
  `research/runpod.md`); a 3xx is an unexpected answer.

A 403 means the scope is missing. When probes disagree, the outcome is the first that applies:
a 401 (the key is rejected), then any other failure (429, 5xx, a 3xx, a transport error, an
unexpected answer to a listing: nothing can be said), then the missing scopes. At most
`SCOPE_PROBE_WORKERS` probes run at the same time.

A key missing exactly the write scopes (`WRITE_SCOPES`) is a "Read Only" key (`key_access`):
the app then only watches the cloud (architecture §3.6).
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from transcribe_ui.runpod import constants
from transcribe_ui.runpod.calls import Call, Endpoint, item_path
from transcribe_ui.runpod.classes import KeyAccess
from transcribe_ui.runpod.errors import RunpodApiError
from transcribe_ui.runpod.session import RunpodHttp


@dataclass(frozen=True)
class ProbedCollection:
    """A collection whose read and write scopes are probed."""

    endpoint: Endpoint
    # Whether its list pages (then one entry is asked for).
    paged: bool


@dataclass(frozen=True)
class ScopeProbe:
    """The harmless call that needs a scope, and whether it probes a write scope (lenient) or a read one."""

    call: Call
    write: bool


# What a probe found: whether the key has its scope, or the error that ends the check.
type ProbeAnswer = bool | RunpodApiError


def key_access(missing: tuple[str, ...]) -> KeyAccess:
    """Return what a key lacking these scopes may do (read-only: exactly the write scopes miss)."""
    if not missing:
        return "full"
    if set(missing) == set(constants.WRITE_SCOPES):
        return "read_only"
    return "limited"


def _collections() -> tuple[ProbedCollection, ...]:
    return (
        ProbedCollection(
            Endpoint(constants.PODS_PATH, "pod", "pods", constants.SCOPE_PODS_READ, constants.SCOPE_PODS_WRITE),
            paged=True,
        ),
        ProbedCollection(
            Endpoint(
                constants.TEMPLATES_PATH,
                "template",
                "templates",
                constants.SCOPE_TEMPLATES_READ,
                constants.SCOPE_TEMPLATES_WRITE,
            ),
            paged=False,
        ),
        ProbedCollection(
            Endpoint(
                constants.SECRETS_PATH, "secret", "secrets", constants.SCOPE_SECRETS_READ, constants.SCOPE_SECRETS_WRITE
            ),
            paged=False,
        ),
        ProbedCollection(
            Endpoint(
                constants.GLOBAL_VOLUMES_PATH,
                "global volume",
                "global volumes",
                constants.SCOPE_VOLUMES_READ,
                constants.SCOPE_VOLUMES_WRITE,
            ),
            paged=False,
        ),
    )


def _delete_probe(endpoint: Endpoint) -> ScopeProbe:
    path = item_path(endpoint.path, constants.SCOPE_PROBE_ID)
    call = Call("DELETE", path, endpoint.one, endpoint.write_scope, missing_ok=True)
    return ScopeProbe(call, write=True)


def scope_probes() -> dict[str, ScopeProbe]:
    """Return the harmless probe of each required scope, by scope, in `REQUIRED_SCOPES` order."""
    probes: dict[str, ScopeProbe] = {}
    for collection in _collections():
        endpoint = collection.endpoint
        query = {constants.LIMIT_PARAMETER: "1"} if collection.paged else None
        probes[endpoint.read_scope] = ScopeProbe(endpoint.listing(query), write=False)
        probes[endpoint.write_scope] = _delete_probe(endpoint)
    catalog = Call("GET", constants.GPU_CATALOG_PATH, "gpu types", constants.SCOPE_CATALOG_READ)
    probes[constants.SCOPE_CATALOG_READ] = ScopeProbe(catalog, write=False)
    check_probe_set(set(probes), set(constants.REQUIRED_SCOPES))
    return {scope: probes[scope] for scope in constants.REQUIRED_SCOPES}


def check_probe_set(probed: set[str], required: set[str]) -> None:
    """Fail unless the probes are exactly the required scopes (a scope added to one list but not the other).

    Raises:
        ValueError: The probes and `REQUIRED_SCOPES` differ.
    """
    if probed != required:
        msg = f"scope probes {sorted(probed)} differ from the required scopes {sorted(required)}"
        raise ValueError(msg)


def _grants_write(status: int | None) -> bool:
    """Return whether a write probe's error answer still shows the scope: a 4xx but 401, 403 and 429."""
    if status is None or status in {constants.HTTP_UNAUTHORIZED, constants.HTTP_TOO_MANY_REQUESTS}:
        return False
    return constants.HTTP_CLIENT_ERROR <= status < constants.HTTP_SERVER_ERROR


def judge(probe: ScopeProbe, error: RunpodApiError | None) -> ProbeAnswer:
    """Return what a probe's outcome says: True (granted), False (missing), or the error that ends the check."""
    if error is None:
        return True
    if error.status == constants.HTTP_FORBIDDEN:
        return False
    if probe.write and _grants_write(error.status):
        return True
    return error


def decide(answers: dict[str, ProbeAnswer]) -> tuple[str, ...]:
    """Return the missing scopes, or raise the error that wins: a 401 first, then any other failure.

    Raises:
        RunpodApiError: The key was rejected, or the API failed for a probe.
    """
    errors = [answer for answer in answers.values() if isinstance(answer, RunpodApiError)]
    rejected = [error for error in errors if error.status == constants.HTTP_UNAUTHORIZED]
    if rejected:
        raise rejected[0]
    if errors:
        raise errors[0]
    missing = [scope for scope, answer in answers.items() if answer is False]
    return tuple(missing)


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
        with ThreadPoolExecutor(max_workers=constants.SCOPE_PROBE_WORKERS) as pool:
            answers = list(pool.map(self._answer, probes.values()))
        return decide(dict(zip(probes, answers, strict=True)))

    def has(self, scope: str) -> bool:
        """Return whether the key has one required scope (its probe alone).

        Raises:
            RunpodApiError: The key was rejected (401) or the API failed for the probe.
        """
        answer = self._answer(scope_probes()[scope])
        if isinstance(answer, RunpodApiError):
            raise answer
        return answer

    def _answer(self, probe: ScopeProbe) -> ProbeAnswer:
        try:
            self._http.send(probe.call)
        except RunpodApiError as error:
            return judge(probe, error)
        return judge(probe, None)
