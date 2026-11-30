"""Tests of a run's claim, a failed pod's report and the GPU diagnostic (architecture §4).

The schema snapshots, round trips and key checks of `RunClaim` and `PodFailure` are with the
other stored objects in `test_contracts.py`; this file tests their validators and keys.
"""

import json
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from transcribe_contracts import claim_layout, layout
from transcribe_contracts.constants import (
    DIAGNOSTIC_FRAMES_MAX,
    DIAGNOSTIC_NAME_MAX,
    DIAGNOSTIC_RUNTIME_MAX,
    DIAGNOSTIC_TEXT_MAX,
)
from transcribe_contracts.errors import ContractError
from transcribe_contracts.reading import read_pod_failure, read_run_claim, read_run_status

FIXTURES_DIR = Path(__file__).parent / "fixtures"
RUN_ID = "01JDA4B7C8D9E0F1G2H3J4K5M6"
# The pod id of the claim and failed pod fixtures.
POD_ID = "abc123xyz"
STATUS_KEY = layout.run_status_key(RUN_ID)
CLAIM_KEY = claim_layout.run_claim_key(RUN_ID)
FAILURE_KEY = claim_layout.pod_failure_key(RUN_ID, POD_ID)
CLAIM_FIXTURE = "run_claim.json"
FAILURE_FIXTURE = "pod_failure.json"
STATUS_FIXTURE = "run_status.json"
CHANGES_AND_MESSAGE = ("changes", "message")
POD_ID_FIELD = "pod_id"
# The validation message of a string that does not have the required shape.
MATCH_PATTERN = "should match pattern"
LONG_NAME = "x" * (DIAGNOSTIC_NAME_MAX + 1)
TOO_MANY_FRAMES = tuple({"filename": "a.py", "line": 1, "function": "f"} for _ in range(DIAGNOSTIC_FRAMES_MAX + 1))
TOO_MANY_VERSIONS = MappingProxyType({f"lib{index}": "1" for index in range(DIAGNOSTIC_RUNTIME_MAX + 1)})


def _load(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))
    return loaded


def _change(document: dict[str, Any], changes: dict[str, object]) -> dict[str, Any]:
    """Return the document with values replaced at dotted paths (`diagnostic.stage`)."""
    for path, new in changes.items():
        *parents, leaf = path.split(".")
        node: Any = document
        for part in parents:
            node = node[part]
        node[leaf] = new
    return document


def _changed_document(name: str, changes: dict[str, object]) -> dict[str, Any]:
    """Return a fixture with values replaced at dotted paths."""
    return _change(_load(name), changes)


def _failed_status(changes: dict[str, object]) -> str:
    """Return a failed status with the failed pod fixture's diagnostic, changed at dotted paths, as JSON."""
    failed = {"state": "failed", "current": None, "error": "the engine did not start again"}
    document = _load(STATUS_FIXTURE) | failed | {"diagnostic": _load(FAILURE_FIXTURE)["diagnostic"]}
    return json.dumps(_change(document, changes))


@pytest.mark.parametrize(
    CHANGES_AND_MESSAGE,
    [
        ({"state": "transcribing", "error": None}, "only allowed when state is 'failed'"),
        ({"diagnostic.error": "x" * (DIAGNOSTIC_TEXT_MAX + 1)}, "at most 2000 characters"),
        ({"diagnostic.gpu_name": LONG_NAME}, "at most 200 characters"),
        ({"diagnostic.frames": list(TOO_MANY_FRAMES)}, "at most 10 items"),
        ({"diagnostic.runtime": dict(TOO_MANY_VERSIONS)}, "at most 16 items"),
        ({"diagnostic.runtime": {"torch": LONG_NAME}}, "at most 200 characters"),
        ({"diagnostic.stage": "Model Load"}, MATCH_PATTERN),
        ({"diagnostic.at": "2026-11-26T15:04:12"}, "timezone"),
    ],
)
def test_invalid_diagnostic_is_refused(changes: dict[str, object], message: str) -> None:
    """A diagnostic only goes with a failed status, and every field of it is bounded."""
    with pytest.raises(ContractError, match=message):
        read_run_status(STATUS_KEY, _failed_status(changes))


def test_an_unknown_stage_is_read() -> None:
    """The stages are an open set: a later worker's new stage reads (the desktop shows it generically)."""
    status = read_run_status(STATUS_KEY, _failed_status({"diagnostic.stage": "driver_check"}))
    assert status.diagnostic is not None
    assert status.diagnostic.stage == "driver_check"


def test_status_of_an_older_worker_reads() -> None:
    """A 1.2 status has no `engine_ready` and no `diagnostic`: not ready, no report."""
    added = {"engine_ready", "diagnostic"}
    document = {key: field for key, field in _load(STATUS_FIXTURE).items() if key not in added}
    document["schema_version"] = "1.2"
    status = read_run_status(STATUS_KEY, json.dumps(document))
    assert (status.engine_ready, status.diagnostic) == (False, None)


@pytest.mark.parametrize(
    CHANGES_AND_MESSAGE,
    [
        ({POD_ID_FIELD: ""}, MATCH_PATTERN),
        ({POD_ID_FIELD: "pod-1"}, MATCH_PATTERN),
        ({POD_ID_FIELD: "a/b"}, MATCH_PATTERN),
        ({POD_ID_FIELD: "pod\N{ARABIC-INDIC DIGIT ONE}"}, MATCH_PATTERN),
        ({"gpu": ""}, "at least 1 character"),
        ({"gpu": LONG_NAME}, "at most 200 characters"),
        ({"claimed_at": "2026-11-26T15:00:00"}, "timezone"),
    ],
)
def test_invalid_run_claim_is_refused(changes: dict[str, object], message: str) -> None:
    """A claim names a pod id of letters and digits only (it goes into keys and file names)."""
    with pytest.raises(ContractError, match=message):
        read_run_claim(CLAIM_KEY, json.dumps(_changed_document(CLAIM_FIXTURE, changes)))


def test_unknown_gpu_is_a_missing_name() -> None:
    """A claim's `unknown` GPU (no NVML) reads as no name; any other is the name."""
    unknown = read_run_claim(CLAIM_KEY, json.dumps(_changed_document(CLAIM_FIXTURE, {"gpu": "unknown"})))
    known = read_run_claim(CLAIM_KEY, json.dumps(_load(CLAIM_FIXTURE)))
    assert (unknown.gpu_name, known.gpu_name) == (None, "NVIDIA RTX A5000")


@pytest.mark.parametrize(
    CHANGES_AND_MESSAGE,
    [
        ({"diagnostic.pod_id": "other1"}, "must be its own"),
        ({"diagnostic": None}, "valid dictionary"),
        ({POD_ID_FIELD: "pod-1", "diagnostic.pod_id": "pod-1"}, MATCH_PATTERN),
        ({"reason": "Self Test"}, MATCH_PATTERN),
    ],
)
def test_invalid_pod_failure_is_refused(changes: dict[str, object], message: str) -> None:
    """A failed pod's report carries its own diagnostic and a reason of the open set's shape."""
    with pytest.raises(ContractError, match=message):
        read_pod_failure(FAILURE_KEY, json.dumps(_changed_document(FAILURE_FIXTURE, changes)))


def test_an_unknown_reason_is_read() -> None:
    """The reasons are an open set: a later worker's new reason reads (the desktop shows it generically)."""
    failure = read_pod_failure(FAILURE_KEY, json.dumps(_changed_document(FAILURE_FIXTURE, {"reason": "driver_check"})))
    assert failure.reason == "driver_check"


def test_failed_pod_keys_follow_the_layout() -> None:
    """The claim and failed pod keys, and the failed pod key parser's round trip."""
    keys = (
        claim_layout.run_claim_key(RUN_ID),
        claim_layout.failed_pods_prefix(RUN_ID),
        claim_layout.pod_failure_key(RUN_ID, POD_ID),
        claim_layout.pod_failure_log_key(RUN_ID, POD_ID),
    )
    assert keys == (
        f"runs/{RUN_ID}/claim.json",
        f"runs/{RUN_ID}/failed-",
        f"runs/{RUN_ID}/failed-{POD_ID}.json",
        f"runs/{RUN_ID}/failed-{POD_ID}.log",
    )
    assert claim_layout.parse_failed_pod_key(keys[2]) == (RUN_ID, POD_ID, ".json")
    assert claim_layout.parse_failed_pod_key(keys[3]) == (RUN_ID, POD_ID, ".log")


@pytest.mark.parametrize(
    "key",
    [
        f"runs/{RUN_ID}/failed-.json",
        f"runs/{RUN_ID}/failed-pod-1.json",
        f"runs/{RUN_ID}/failed-{POD_ID}.txt",
        f"runs/{RUN_ID}/failed-a/{POD_ID}.json",
        f"runs/{RUN_ID.lower()}/failed-{POD_ID}.json",
        f"other/{RUN_ID}/failed-{POD_ID}.json",
        f"runs/{RUN_ID}/status.json",
    ],
)
def test_malformed_failed_pod_keys_are_ignored(key: str) -> None:
    """Listing `failed-` only yields keys of well-formed run and pod ids."""
    assert claim_layout.parse_failed_pod_key(key) is None


@pytest.mark.parametrize("pod_id", ["", "pod-1", "../x", "a.b"])
def test_failed_pod_keys_refuse_malformed_pod_ids(pod_id: str) -> None:
    """A failed pod's key carries a pod id of letters and digits only."""
    with pytest.raises(ValueError, match="invalid pod id"):
        claim_layout.pod_failure_key(RUN_ID, pod_id)
