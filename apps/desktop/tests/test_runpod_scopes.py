"""The Runpod key check probes every required scope (plan m8 M8.7; architecture §3.6).

A key that lacks scopes gets every missing one listed at once, in `REQUIRED_SCOPES` order; a
key refused everything gets its own message; a 401 wins over any other answer, then any other
failure, then the missing scopes; and no probe ever creates, changes or deletes anything.
"""

import json
from pathlib import Path

import pytest

from support.runpod import Cloud
from support.runpod_api import Failure, FakeSettings
from transcribe_ui.api.ports import CancelFlag, DiscardProgress, RequestContext
from transcribe_ui.credentials.classes import ServiceCheck
from transcribe_ui.i18n.texts import code_text
from transcribe_ui.runpod.check import check_runpod
from transcribe_ui.runpod.constants import (
    REQUIRED_SCOPES,
    SCOPE_PODS_READ,
    SCOPE_PODS_WRITE,
    SCOPE_PROBE_ID,
    SCOPE_TEMPLATES_WRITE,
)
from transcribe_ui.runpod.errors import RunpodApiError
from transcribe_ui.runpod.scopes import ScopeProbe, check_probe_set, judge, scope_probes

# The probe id as it goes over the wire: one quoted path segment (written out, not derived).
PROBE_WIRE_ID = "no%20such%20id%20%28transcribe-ui%20scope%20check%29"
# The methods a probe may use: listings and deletes of an id no object has.
PROBE_METHODS = frozenset(("GET", "DELETE"))
GET = "GET"
# A scope the app does not need (a probe or a requirement too many).
EXTRA_SCOPE = "endpoints:write"
# The collections a probe deletes from (an id no object has).
DELETED_COLLECTIONS = ("pods", "templates", "account/secrets", "global-volumes")
# Path of the fake API's pod list.
PODS = "/v2/pods"
# A secret value a seeded pod carries in its `env` (never read by the check).
POD_SECRET = "POD-ENV-SECRET-SENTINEL"  # noqa: S105 -- a fake value to look for.
# Answers of a write probe that show the key may use the scope (the check is lenient there).
GRANTED_WRITE_ERRORS = (400, 404, 409, 422)
# A redirect: never a sign of the scope, for writes either.
REDIRECT = 302
# Where the redirected probe is sent (a host the key must never go to).
REDIRECT_TARGET = "https://elsewhere.example.invalid/v2/pods"
# Path of the fake API's template list.
TEMPLATES = "/v2/templates"
TOO_MANY = 429
# Answers of a listing that say nothing about the scope (only a success grants a read scope).
FAILED_READ_ANSWERS = (400, 404, 422)
# Answers that end the check, whatever the probe.
FAILURES = (429, 500, 503)
SERVICE_UNAVAILABLE = 503
UNAUTHORIZED = 401
FORBIDDEN = 403


def _checked(tmp_path: Path, cloud: Cloud) -> ServiceCheck:
    context = RequestContext(cloud.ports(tmp_path), DiscardProgress(), CancelFlag())
    return check_runpod(context)


def _probe(scope: str) -> ScopeProbe:
    return scope_probes()[scope]


def _state(cloud: Cloud) -> str:
    api = cloud.api
    collections = (api.pods, api.queued_pods, api.templates, api.secrets, api.volumes)
    bodies = [[record.body for record in collection.records.values()] for collection in collections]
    return json.dumps(bodies, sort_keys=True, default=str)


def _seeded() -> Cloud:
    cloud = Cloud()
    api = cloud.api
    api.pods.add("transcribe-ui-worker", env={"R2_SECRET_ACCESS_KEY": POD_SECRET})
    api.templates.add("transcribe-ui-worker", "example/worker:1", {})
    api.secrets.add("transcribe_ui_r2_secret", POD_SECRET)
    api.volumes.add("transcribe-ui-results")
    return cloud


def test_the_probes_are_the_required_scopes() -> None:
    """One probe per required scope, no other; a scope added to one list only fails at once."""
    assert set(scope_probes()) == set(REQUIRED_SCOPES)
    with pytest.raises(ValueError, match="differ"):
        check_probe_set(set(REQUIRED_SCOPES), {*REQUIRED_SCOPES, EXTRA_SCOPE})
    with pytest.raises(ValueError, match="differ"):
        check_probe_set({*REQUIRED_SCOPES, EXTRA_SCOPE}, set(REQUIRED_SCOPES))


def test_scope_probes_checks_its_set(monkeypatch: pytest.MonkeyPatch) -> None:
    """`scope_probes` itself refuses a requirement it has no probe for."""
    monkeypatch.setattr("transcribe_ui.runpod.constants.REQUIRED_SCOPES", (*REQUIRED_SCOPES, EXTRA_SCOPE))
    with pytest.raises(ValueError, match="differ"):
        scope_probes()


def test_a_read_only_pods_key_lists_every_other_scope(tmp_path: Path) -> None:
    """A key with only pods:read fails with the eight others, in order, each shown with what it is for."""
    cloud = Cloud(settings=FakeSettings(scopes=frozenset((SCOPE_PODS_READ,))))
    checked = _checked(tmp_path, cloud)
    others = [scope for scope in REQUIRED_SCOPES if scope != SCOPE_PODS_READ]
    assert (checked.outcome, checked.code, checked.details.get("missing_scopes")) == (
        "failed",
        "runpod_key_missing_scope",
        others,
    )
    text = code_text("check", checked.code, checked.details, checked.message)
    listed = [line.removeprefix("• ").split(": ", 1)[0] for line in text.splitlines()[1:-1]]
    assert listed == others


def test_missing_writes_next_to_granted_reads(tmp_path: Path) -> None:
    """Only the write scopes the key lacks are listed; its reads and other writes pass."""
    granted = frozenset(REQUIRED_SCOPES) - {SCOPE_PODS_WRITE, SCOPE_TEMPLATES_WRITE}
    checked = _checked(tmp_path, Cloud(settings=FakeSettings(scopes=granted)))
    assert checked.details.get("missing_scopes") == [SCOPE_PODS_WRITE, SCOPE_TEMPLATES_WRITE]


def test_a_key_refused_everything_is_told_apart(tmp_path: Path) -> None:
    """Every probe refused: the key may be blocked or the account restricted (not a list of nine)."""
    checked = _checked(tmp_path, Cloud(settings=FakeSettings(scopes=frozenset())))
    assert (checked.outcome, checked.code) == ("failed", "runpod_key_refused")


def test_a_full_key_passes_and_changes_nothing(tmp_path: Path) -> None:
    """With every scope the check passes; it only lists and deletes an id no object has, and nothing changes."""
    cloud = _seeded()
    before = _state(cloud)
    checked = _checked(tmp_path, cloud)
    assert (checked.outcome, _state(cloud)) == ("ok", before)
    seen = cloud.api.seen()
    assert {request.method for request in seen} == PROBE_METHODS
    deletes = [request.raw_path for request in seen if request.method == "DELETE"]
    # Exactly four deletes, each of the id as one quoted path segment.
    expected = [f"/v2/{collection}/{PROBE_WIRE_ID}" for collection in DELETED_COLLECTIONS]
    assert sorted(deletes) == sorted(expected)
    assert POD_SECRET not in checked.model_dump_json()


def test_garbled_bodies_still_pass(tmp_path: Path) -> None:
    """No probe parses a body: listings of an unexpected shape still pass."""
    cloud = Cloud()
    for probe in scope_probes().values():
        if probe.call.method == GET:
            cloud.api.fail(GET, f"/v2{probe.call.path}", Failure(garbled_body=True))
    assert _checked(tmp_path, cloud).outcome == "ok"


def test_a_rejected_key_wins(tmp_path: Path) -> None:
    """A 401 stays "key rejected", whatever the other probes say (here: every scope missing)."""
    cloud = Cloud(credentials={"runpod_api_key": "rpa_WRONG"}, settings=FakeSettings(scopes=frozenset()))
    assert _checked(tmp_path, cloud).code == "runpod_key_rejected"


def test_a_rejection_wins_over_missing_scopes(tmp_path: Path) -> None:
    """One probe answering 401 next to 403s: the key is rejected."""
    cloud = Cloud(settings=FakeSettings(scopes=frozenset((SCOPE_PODS_READ,))))
    cloud.api.fail(GET, PODS, Failure(status=UNAUTHORIZED))
    assert _checked(tmp_path, cloud).code == "runpod_key_rejected"


@pytest.mark.parametrize("failure", [SERVICE_UNAVAILABLE, TOO_MANY])
def test_a_rejection_wins_over_failures(tmp_path: Path, failure: int) -> None:
    """A 401 next to a 503 or 429 of another probe: the key is rejected."""
    cloud = Cloud()
    cloud.api.fail(GET, PODS, Failure(status=UNAUTHORIZED))
    cloud.api.fail(GET, TEMPLATES, *(Failure(status=failure),) * 2)
    assert _checked(tmp_path, cloud).code == "runpod_key_rejected"


def _redirected_delete() -> Cloud:
    """Return an account whose pod delete probe is answered with a 302."""
    cloud = Cloud()
    cloud.api.fail("DELETE", f"{PODS}/{SCOPE_PROBE_ID}", Failure(redirect_to=REDIRECT_TARGET))
    return cloud


def test_a_redirected_write_probe_fails_the_check(tmp_path: Path) -> None:
    """A 302 answering a delete probe is no sign of the scope: the check fails as unreachable."""
    assert _checked(tmp_path, _redirected_delete()).code == "cloud_unreachable"


def test_a_failure_wins_over_missing_scopes(tmp_path: Path) -> None:
    """A 503 next to 403s: nothing can be said, the check fails as unreachable."""
    cloud = Cloud(settings=FakeSettings(scopes=frozenset((SCOPE_PODS_READ,))))
    cloud.api.fail(GET, PODS, *(Failure(status=SERVICE_UNAVAILABLE),) * 2)
    assert _checked(tmp_path, cloud).code == "cloud_unreachable"


def test_a_write_probe_answered_is_granted() -> None:
    """A write probe that got an answer without an error (a success, or the 404 of the unknown id) grants."""
    assert judge(_probe(SCOPE_PODS_WRITE), None) is True


@pytest.mark.parametrize("status", GRANTED_WRITE_ERRORS)
def test_write_probe_errors_that_grant(status: int) -> None:
    """A write probe is lenient: any 4xx but 401, 403 and 429 means the key has the scope."""
    assert judge(_probe(SCOPE_PODS_WRITE), RunpodApiError("probe", status=status)) is True


@pytest.mark.parametrize("status", FAILED_READ_ANSWERS)
def test_read_probe_answers_that_fail(status: int) -> None:
    """A listing is strict: only a success grants its scope; another answer ends the check."""
    error = RunpodApiError("probe", status=status)
    assert judge(_probe(SCOPE_PODS_READ), error) is error


@pytest.mark.parametrize("status", [*FAILURES, REDIRECT])
@pytest.mark.parametrize("scope", [SCOPE_PODS_READ, SCOPE_PODS_WRITE])
def test_failures_end_the_check(scope: str, status: int) -> None:
    """429, 5xx and a redirect end the check for reads and writes alike; 403 is missing; 401 ends it too."""
    error = RunpodApiError("probe", status=status)
    assert judge(_probe(scope), error) is error
    assert judge(_probe(scope), RunpodApiError("probe", status=FORBIDDEN)) is False
    rejected = RunpodApiError("probe", status=UNAUTHORIZED)
    assert judge(_probe(scope), rejected) is rejected
