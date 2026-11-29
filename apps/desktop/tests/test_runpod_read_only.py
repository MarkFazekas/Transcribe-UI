"""A "Read Only" Runpod key: watch-only mode (architecture §3.6; plan m8 M8.10).

The key check recognises it (every read probe passes, every write probe is refused) and says
"status only" instead of listing the missing scopes; `check_runpod_key` tells the frontends
what the key may do; every Runpod write (start, stop, the cloud setup) is refused with the one
code `runpod_key_read_only`, before anything is recorded. A key lacking only some scopes keeps
the missing-scope answers. Requests run through the backend and the CLI (parity) where they
need no database.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from support.launch import (
    error_of,
    launch_confirmed,
    launch_run,
    plan_fingerprint,
    posts,
    run_ids,
    run_status,
    send,
    set_up_cloud,
)
from support.parity import Exchange, run_one
from support.runpod import Cloud, CloudLegs
from support.runpod_api import FAKE_API_KEY, FakeSettings
from support.runs import RUN_ID, RunsWorld, app_pod_name, seed_ready
from transcribe_ui.api.ports import CancelFlag, DiscardProgress, RequestContext
from transcribe_ui.cli.constants import EXIT_ERROR, EXIT_OK
from transcribe_ui.i18n.texts import code_text
from transcribe_ui.runpod.check import check_runpod
from transcribe_ui.runpod.constants import (
    ERROR_RUNPOD_KEY_READ_ONLY,
    ERROR_RUNPOD_KEY_SCOPE,
    REQUIRED_SCOPES,
    SCOPE_PODS_WRITE,
    SCOPE_SECRETS_WRITE,
    WRITE_SCOPES,
)

# The scopes of a "Read Only" key: every read scope the app needs, no write scope.
READ_SCOPES = frozenset(REQUIRED_SCOPES) - frozenset(WRITE_SCOPES)
# A key lacking one write scope only (not read-only: the missing-scope answers stay).
NO_SECRET_WRITES = frozenset(REQUIRED_SCOPES) - {SCOPE_SECRETS_WRITE}
# A key lacking only the pods' write scope.
NO_POD_WRITES = frozenset(REQUIRED_SCOPES) - {SCOPE_PODS_WRITE}
CHECK_KEY = '{"action": "check_runpod_key"}'
SETUP = '{"action": "setup_cloud"}'
# The scope probes' DELETE of an id no object has (the only DELETE a refused key sends).
PROBE_PATH_PREFIX = "/v2/pods/no such id"


def _response(exchange: Exchange) -> dict[str, Any]:
    document = json.loads(exchange.response)
    assert isinstance(document, dict)
    return document


def _error_code(exchange: Exchange) -> str:
    error = _response(exchange)["error"]
    assert isinstance(error, dict)
    return str(error["code"])


def _read_only(world: RunsWorld) -> None:
    """Turn the world's key into a read-only one (the fake answers 403 to every write)."""
    world.cloud.api.settings.scopes = READ_SCOPES


def test_the_check_says_status_only(tmp_path: Path) -> None:
    """A read-only key passes as `read_only` with its own text, not as a list of missing permissions."""
    cloud = Cloud(settings=FakeSettings(scopes=READ_SCOPES))
    context = RequestContext(cloud.ports(tmp_path), DiscardProgress(), CancelFlag())
    checked = check_runpod(context)
    assert (checked.outcome, checked.code, checked.details) == (
        "read_only",
        ERROR_RUNPOD_KEY_READ_ONLY,
        {"missing_scopes": list(WRITE_SCOPES)},
    )
    text = code_text("check", checked.code, checked.details, checked.message)
    assert text.startswith("Status only:")


@pytest.mark.parametrize(
    ("scopes", "access", "missing"),
    [
        (None, "full", []),
        (READ_SCOPES, "read_only", list(WRITE_SCOPES)),
        (NO_SECRET_WRITES, "limited", [SCOPE_SECRETS_WRITE]),
    ],
)
def test_check_runpod_key_tells_the_access(
    tmp_path: Path,
    scopes: frozenset[str] | None,
    access: str,
    missing: list[str],
) -> None:
    """`check_runpod_key` answers what the stored key may do, alike through the backend and the CLI."""
    exchange = run_one(tmp_path, CHECK_KEY, ports=CloudLegs(scopes=scopes))
    response = _response(exchange)
    assert (exchange.exit_code, response["access"], response["missing_scopes"]) == (EXIT_OK, access, missing)


def test_check_runpod_key_probes_a_typed_key(tmp_path: Path) -> None:
    """A key given in the request is probed instead of the stored one (here: a wrong stored key)."""
    legs = CloudLegs(credentials={"runpod_api_key": "rpa_WRONG"})
    typed = json.dumps({"action": "check_runpod_key", "runpod_api_key": FAKE_API_KEY})
    exchange = run_one(tmp_path, typed, ports=legs)
    assert _response(exchange)["access"] == "full"
    assert FAKE_API_KEY not in exchange.response


def test_check_runpod_key_refused_everything(tmp_path: Path) -> None:
    """A key every probe refused is an error (it may be blocked), not an access."""
    exchange = run_one(tmp_path, CHECK_KEY, ports=CloudLegs(scopes=frozenset()))
    assert (exchange.exit_code, _error_code(exchange)) == (EXIT_ERROR, "runpod_key_refused")


def test_the_cloud_setup_refuses_a_read_only_key(tmp_path: Path) -> None:
    """`setup_cloud` with a read-only key: the one read-only refusal, and nothing was created."""
    legs = CloudLegs(scopes=READ_SCOPES)
    exchange = run_one(tmp_path, SETUP, ports=legs)
    assert _error_code(exchange) == ERROR_RUNPOD_KEY_READ_ONLY
    assert all(not collection.records for collection in (legs.clouds[0].api.volumes, legs.clouds[0].api.secrets))


def test_a_partial_key_keeps_the_missing_scope(tmp_path: Path) -> None:
    """A key lacking only `secrets:write` is not read-only: the setup names the missing scope."""
    exchange = run_one(tmp_path, SETUP, ports=CloudLegs(scopes=NO_SECRET_WRITES))
    error = _response(exchange)["error"]
    assert (error["code"], error["details"]["scope"]) == (ERROR_RUNPOD_KEY_SCOPE, SCOPE_SECRETS_WRITE)


@pytest.fixture
def ready(runs_world: RunsWorld) -> RunsWorld:
    """The cloud set up and the seeded batch uploaded, its manifest published."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return runs_world


def test_start_refused_before_anything_is_recorded(ready: RunsWorld) -> None:
    """A read-only key cannot start: no run row, no lease, no pod request."""
    fingerprint = plan_fingerprint(ready)
    _read_only(ready)
    code, _details = error_of(send(ready, "launch_worker", confirm_fingerprint=fingerprint))
    assert (code, run_ids(ready), posts(ready)) == (ERROR_RUNPOD_KEY_READ_ONLY, [], 0)
    assert not ready.store.list_objects("runs/")


def test_start_without_pod_writes_names_the_scope(ready: RunsWorld) -> None:
    """A key lacking only `pods:write` keeps the missing-scope answer, also before anything is recorded."""
    fingerprint = plan_fingerprint(ready)
    ready.cloud.api.settings.scopes = NO_POD_WRITES
    code, details = error_of(send(ready, "launch_worker", confirm_fingerprint=fingerprint))
    assert (code, details["scope"], run_ids(ready)) == (ERROR_RUNPOD_KEY_SCOPE, SCOPE_PODS_WRITE, [])


def test_stop_refused_and_the_run_kept(ready: RunsWorld) -> None:
    """A read-only key cannot stop a run: the refusal names the key, and the run is still followed."""
    run = launch_run(ready)
    _read_only(ready)
    code, _details = error_of(send(ready, "cancel_worker", run_id=run.run_id, confirm=True))
    assert (code, run_status(ready, run.run_id)) == (ERROR_RUNPOD_KEY_READ_ONLY, run.status)


def test_terminating_a_straggler_refused(ready: RunsWorld) -> None:
    """Terminating a cloud machine with a read-only key is refused; the machine stays."""
    pod = ready.cloud.api.pods.add(app_pod_name(RUN_ID, ready.now()))
    _read_only(ready)
    code, _details = error_of(send(ready, "terminate_pod", pod_id=pod["id"], confirm=True))
    live = [found["id"] for found in ready.cloud.api.pods.live()]
    assert (code, live) == (ERROR_RUNPOD_KEY_READ_ONLY, [pod["id"]])


def test_a_full_key_starts_after_one_probe(ready: RunsWorld) -> None:
    """With write permission the start costs one extra call: the probe of `pods:write` (nothing deleted)."""
    response = launch_confirmed(ready)
    assert response.status == "ok"
    deletes = [seen.path for seen in ready.cloud.api.seen() if seen.method == "DELETE"]
    assert len(deletes) == 1
    assert deletes[0].startswith(PROBE_PATH_PREFIX)
