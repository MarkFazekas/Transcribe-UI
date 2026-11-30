"""Object keys of a run's claim and of its failed pods (architecture §4), next to `layout`.

A failed pod's keys carry its pod id, so the id must be letters and digits only: it is then
always one key segment and a safe part of a local file name.
"""

import re
from typing import NamedTuple

from transcribe_contracts.constants import (
    FAILED_POD_OBJECT_PREFIX,
    JSON_SUFFIX,
    LOG_SUFFIX,
    POD_ID_PATTERN,
    RUN_CLAIM_OBJECT_NAME,
    RUNS_PREFIX,
    ULID_PATTERN,
)
from transcribe_contracts.layout import run_prefix


class FailedPodKey(NamedTuple):
    """Parts of a failed pod's key `runs/<run_id>/failed-<pod_id><suffix>` (`.json` report or `.log`)."""

    run_id: str
    pod_id: str
    suffix: str


def run_claim_key(run_id: str) -> str:
    """Return the key of a run's claim (the pod that owns the run)."""
    return f"{run_prefix(run_id)}{RUN_CLAIM_OBJECT_NAME}"


def failed_pods_prefix(run_id: str) -> str:
    """Return the prefix of a run's failed pods' reports and logs."""
    return f"{run_prefix(run_id)}{FAILED_POD_OBJECT_PREFIX}"


def pod_failure_key(run_id: str, pod_id: str) -> str:
    """Return the key of the report of a pod that failed before it could claim the run.

    Raises:
        ValueError: If the pod id is not letters and digits only.
    """
    return f"{failed_pods_prefix(run_id)}{_pod_segment(pod_id)}{JSON_SUFFIX}"


def pod_failure_log_key(run_id: str, pod_id: str) -> str:
    """Return the key of the log of a pod that failed before it could claim the run.

    Raises:
        ValueError: If the pod id is not letters and digits only.
    """
    return f"{failed_pods_prefix(run_id)}{_pod_segment(pod_id)}{LOG_SUFFIX}"


def parse_failed_pod_key(key: str) -> FailedPodKey | None:
    """Split a failed pod's key into its parts, or return None if it is not one (also for a malformed pod id)."""
    run_id, _, name = key.removeprefix(RUNS_PREFIX).partition("/")
    run_known = re.fullmatch(ULID_PATTERN, run_id) is not None
    if not (key.startswith(RUNS_PREFIX) and run_known and name.startswith(FAILED_POD_OBJECT_PREFIX)):
        return None
    pod_id, suffix = _split_suffix(name.removeprefix(FAILED_POD_OBJECT_PREFIX))
    if suffix is None or re.fullmatch(POD_ID_PATTERN, pod_id) is None:
        return None
    return FailedPodKey(run_id, pod_id, suffix)


def _split_suffix(name: str) -> tuple[str, str | None]:
    for suffix in (JSON_SUFFIX, LOG_SUFFIX):
        if name.endswith(suffix):
            return name.removesuffix(suffix), suffix
    return name, None


def _pod_segment(pod_id: str) -> str:
    if re.fullmatch(POD_ID_PATTERN, pod_id) is None:
        msg = f"invalid pod id {pod_id!r}"
        raise ValueError(msg)
    return pod_id
