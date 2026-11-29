"""`delete_backup_volume`: the Runpod backup volume deleted on request (architecture §3.7; plan m8 M8.10).

Requests run through the backend and the CLI (parity) against a fresh fake Runpod API per leg.
No volume: nothing is asked or deleted. Otherwise the answer asks first, listing the volumes;
confirmed with exactly those ids, every volume with the app's name is deleted (other ids ask
again). A run, a live pod or an active queued pod of the app refuses it (a deployed one whose pod
the list does not show yet too), as does Runpod's 409 for a volume still mounted; a read-only
key is refused before anything is asked. A delete stopped part-way resumes with what is left.
"""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from support.launch import error_of, send
from support.parity import Exchange, run_one, run_parity
from support.runpod import READ_ONLY_SCOPES, CloudLegs
from support.runpod_api import Failure, FakeRunpodApi, iso
from support.runs import RUN_ID, RunsWorld, app_pod_name, seed_run
from transcribe_ui.cli.constants import EXIT_ERROR, EXIT_OK
from transcribe_ui.runpod.constants import (
    ERROR_CLOUD_VOLUME_IN_USE,
    ERROR_RUNPOD_KEY_READ_ONLY,
    GLOBAL_VOLUME_NAME,
    POD_TERMINATED,
    QUEUED_POD_CANCELLED,
    QUEUED_POD_DEPLOYED,
)

ASK = '{"action": "delete_backup_volume"}'
# Ids the fake gives the first and second volume (created at the same time: listed by id).
FIRST_VOLUME, SECOND_VOLUME = "gsb_7919", "gsb_5838"
# The two in the order the app takes them: oldest first, then by id.
BOTH_VOLUMES = (SECOND_VOLUME, FIRST_VOLUME)
OTHER_VOLUME = "someone-elses-volume"
# Name of a pod that is not the app's.
FOREIGN_POD = "someone-elses-pod"
# Keys of an error body.
CODE, DETAILS = "code", "details"
# How long a new pod stays out of the pod list in the deploy-lag test.
LIST_LAG = timedelta(days=1)
CONFLICT = 409
NOT_FOUND = 404
# Path of the delete of the first volume (in the order the app takes them, the second).
VOLUMES = "/v2/global-volumes"


def _confirmed(*volume_ids: str) -> str:
    """Return the delete confirmed with these ids (the question's `set_to`)."""
    return json.dumps({"action": "delete_backup_volume", "confirm_volume_ids": list(volume_ids)})


CONFIRMED_FIRST = _confirmed(FIRST_VOLUME)


def _response(exchange: Exchange) -> dict[str, Any]:
    document = json.loads(exchange.response)
    assert isinstance(document, dict)
    return document


def _error(exchange: Exchange) -> dict[str, Any]:
    error = _response(exchange)["error"]
    assert isinstance(error, dict)
    return error


def _volume_names(legs: CloudLegs) -> list[str]:
    volumes = legs.clouds[0].api.volumes
    return [record.body["name"] for record in volumes.records.values()]


def _seed_volumes(api: FakeRunpodApi) -> None:
    api.volumes.add(GLOBAL_VOLUME_NAME)
    api.volumes.add(GLOBAL_VOLUME_NAME)
    api.volumes.add(OTHER_VOLUME)


def _seed_one_volume(api: FakeRunpodApi) -> None:
    api.volumes.add(GLOBAL_VOLUME_NAME)


def test_without_a_volume_nothing_is_asked(tmp_path: Path) -> None:
    """No volume with the app's name: the answer lists none, without a question."""
    legs = CloudLegs()
    exchange = run_one(tmp_path, ASK, ports=legs)
    response = _response(exchange)
    assert (exchange.exit_code, response["status"], response["deleted_volume_ids"]) == (EXIT_OK, "ok", [])


def test_asks_then_deletes_every_backup_volume(tmp_path: Path) -> None:
    """Unconfirmed, the answer asks with the ids and nothing changes; confirmed with them, both app volumes go."""
    legs = CloudLegs(seed=_seed_volumes)
    asked, deleted = run_parity(tmp_path, [ASK, _confirmed(*BOTH_VOLUMES)], ports=legs)
    confirmation = _response(asked)["confirmations"][0]
    assert (confirmation[CODE], confirmation["field"], confirmation["set_to"]) == (
        "delete_backup_volume",
        "confirm_volume_ids",
        list(BOTH_VOLUMES),
    )
    assert _response(deleted)["deleted_volume_ids"] == list(BOTH_VOLUMES)
    assert _volume_names(legs) == [OTHER_VOLUME]


def _seed_live_app_pod(api: FakeRunpodApi) -> None:
    _seed_one_volume(api)
    api.pods.add(app_pod_name(RUN_ID, api.now()), status="EXITED")
    api.pods.add(app_pod_name(RUN_ID, api.now()), status=POD_TERMINATED)


def test_refused_while_an_app_pod_lives(tmp_path: Path) -> None:
    """A stopped (exited) pod of the app keeps its mount: refused before anything is asked."""
    legs = CloudLegs(seed=_seed_live_app_pod)
    exchange = run_one(tmp_path, ASK, ports=legs)
    error = _error(exchange)
    assert (exchange.exit_code, error[CODE], len(error[DETAILS]["pod_ids"])) == (
        EXIT_ERROR,
        ERROR_CLOUD_VOLUME_IN_USE,
        1,
    )
    assert _volume_names(legs) == [GLOBAL_VOLUME_NAME]


def _seed_waiting_queued_pod(api: FakeRunpodApi) -> None:
    _seed_one_volume(api)
    name = app_pod_name(RUN_ID, api.now())
    api.queued_pods.add(name)
    api.queued_pods.add(name, status=QUEUED_POD_CANCELLED)


def test_refused_while_a_queued_pod_waits(tmp_path: Path) -> None:
    """A waiting queued pod of the app would mount the volume once it deploys: refused (a cancelled one is not)."""
    legs = CloudLegs(seed=_seed_waiting_queued_pod)
    error = _error(run_one(tmp_path, CONFIRMED_FIRST, ports=legs))
    assert (error[CODE], len(error[DETAILS]["queued_pod_ids"])) == (ERROR_CLOUD_VOLUME_IN_USE, 1)
    assert _volume_names(legs) == [GLOBAL_VOLUME_NAME]


def _seed_foreign_mount(api: FakeRunpodApi) -> None:
    volume = api.volumes.add(GLOBAL_VOLUME_NAME)
    pod = api.pods.add(FOREIGN_POD)
    record = api.pods.records[pod["id"]]
    record.body["mounts"] = {"global": [{"volumeId": volume["id"]}]}


def test_a_conflict_is_in_use(tmp_path: Path) -> None:
    """A pod outside the app mounting the volume: Runpod answers 409, reported as in use."""
    legs = CloudLegs(seed=_seed_foreign_mount)
    error = _error(run_one(tmp_path, CONFIRMED_FIRST, ports=legs))
    assert (error[CODE], error[DETAILS]["volume_ids"]) == (ERROR_CLOUD_VOLUME_IN_USE, [FIRST_VOLUME])
    assert _volume_names(legs) == [GLOBAL_VOLUME_NAME]


def test_a_read_only_key_is_refused_before_asking(tmp_path: Path) -> None:
    """A read-only key gets the read-only refusal at once, not a question it could never confirm."""
    legs = CloudLegs(seed=_seed_one_volume, scopes=READ_ONLY_SCOPES)
    exchange = run_one(tmp_path, ASK, ports=legs)
    assert _error(exchange)[CODE] == ERROR_RUNPOD_KEY_READ_ONLY
    assert _volume_names(legs) == [GLOBAL_VOLUME_NAME]


def test_refused_while_a_local_run_has_not_ended(runs_world: RunsWorld) -> None:
    """A run of this computer that has not ended may still create its pod: refused."""
    runs_world.cloud.api.volumes.add(GLOBAL_VOLUME_NAME)
    seed_run(runs_world, "launching")
    code, details = error_of(send(runs_world, "delete_backup_volume", confirm_volume_ids=[FIRST_VOLUME]))
    assert (code, details["run_ids"]) == (ERROR_CLOUD_VOLUME_IN_USE, [RUN_ID])


def _seed_deployed_unlisted(api: FakeRunpodApi) -> None:
    """A queued pod of the app that deployed a pod the pod list does not show yet (list lag)."""
    _seed_one_volume(api)
    name = app_pod_name(RUN_ID, api.now())
    api.settings.list_lag = LIST_LAG
    pod = api.pods.add(name)
    api.settings.list_lag = timedelta(0)
    entry = api.queued_pods.add(name, status=QUEUED_POD_DEPLOYED)
    entry.update({"podId": pod["id"], "resolvedAt": iso(api.now())})


def test_a_deployed_pod_not_listed_yet_is_in_use(tmp_path: Path) -> None:
    """A deployed queued pod whose pod is only readable by id still counts (the run activity's rule)."""
    legs = CloudLegs(seed=_seed_deployed_unlisted)
    error = _error(run_one(tmp_path, ASK, ports=legs))
    assert (error[CODE], len(error[DETAILS]["queued_pod_ids"]), error[DETAILS]["pod_ids"]) == (
        ERROR_CLOUD_VOLUME_IN_USE,
        1,
        [],
    )


def test_changed_volumes_are_asked_about_again(tmp_path: Path) -> None:
    """Confirmed ids that are not the volumes found now delete nothing: the question comes again, new list."""
    legs = CloudLegs(seed=_seed_volumes)
    asked = _response(run_one(tmp_path, CONFIRMED_FIRST, ports=legs))
    confirmation = asked["confirmations"][0]
    assert (asked["status"], confirmation["set_to"], confirmation[DETAILS]["changed"]) == (
        "needs_confirmation",
        list(BOTH_VOLUMES),
        True,
    )
    assert _volume_names(legs).count(GLOBAL_VOLUME_NAME) == len(BOTH_VOLUMES)


def _seed_second_in_use(api: FakeRunpodApi) -> None:
    """Two app volumes; Runpod answers the second delete (of the first id) with a 409."""
    _seed_volumes(api)
    api.fail("DELETE", f"{VOLUMES}/{FIRST_VOLUME}", Failure(status=CONFLICT))


def test_a_delete_stopped_part_way_resumes(tmp_path: Path) -> None:
    """The first volume goes, the second is in use: the next question lists only the one left."""
    legs = CloudLegs(seed=_seed_second_in_use)
    stopped, asked_again, deleted = run_parity(
        tmp_path,
        [_confirmed(*BOTH_VOLUMES), ASK, CONFIRMED_FIRST],
        ports=legs,
    )
    assert (_error(stopped)[CODE], _error(stopped)[DETAILS]["volume_ids"]) == (
        ERROR_CLOUD_VOLUME_IN_USE,
        [FIRST_VOLUME],
    )
    assert _response(asked_again)["confirmations"][0]["set_to"] == [FIRST_VOLUME]
    assert _response(deleted)["deleted_volume_ids"] == [FIRST_VOLUME]
    assert _volume_names(legs) == [OTHER_VOLUME]


def _seed_gone_meanwhile(api: FakeRunpodApi) -> None:
    _seed_one_volume(api)
    api.fail("DELETE", f"{VOLUMES}/{FIRST_VOLUME}", Failure(status=NOT_FOUND))


def test_a_volume_gone_already_counts_as_deleted(tmp_path: Path) -> None:
    """Runpod no longer knows the volume (404): it counts as deleted."""
    legs = CloudLegs(seed=_seed_gone_meanwhile)
    exchange = run_one(tmp_path, CONFIRMED_FIRST, ports=legs)
    assert (exchange.exit_code, _response(exchange)["deleted_volume_ids"]) == (EXIT_OK, [FIRST_VOLUME])
