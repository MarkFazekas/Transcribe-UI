"""The failed GPUs of a multi-queue run (plans/secure-gpus.md §5a): `runs/<run_id>/failed-<pod_id>.json` and `.log`.

A pod whose engine could not start on its GPU, or whose GPU self-test failed, writes nothing to
the run's shared objects (it never claimed): only its own report (its reason and sanitized GPU
diagnostic) and its log, then it exits; the run's other queued pods keep waiting. The desktop
lists the reports (one `LIST`) at each refresh of a multi-queue run and at the collection, and
records each once in the payload's `failed_pods` (merged by pod id, never replaced): they feed the
GPU reports and the run's "failed its GPU self-test" lines.

The worker's contract model of the report is read through `parse_failed_report`, the one place
to switch to it; until then a local model (`FailedReport`) reads the fields it must have.
"""

import logging
from collections.abc import Iterable
from datetime import datetime

from pydantic import ValidationError

from transcribe_contracts.base import ContractModel, OpenName, PodId, SchemaVersion
from transcribe_contracts.classes import Ulid
from transcribe_contracts.constants import JSON_SUFFIX, RUNS_PREFIX
from transcribe_contracts.diagnostic import GpuDiagnostic
from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.runs.cloud import LazyStore
from transcribe_ui.runs.constants import FAILED_OBJECT_PREFIX
from transcribe_ui.runs.payloads import FailedPodRecord, RunPayload
from transcribe_ui.runs.records import read_payload, update_run
from transcribe_ui.state.store import LocalState
from transcribe_ui.storage.r2 import ObjectStore

logger = logging.getLogger(__name__)

# The object keys of a run already listed, or None to list its failed reports.
type Keys = Iterable[str] | None


class FailedReport(ContractModel):
    """A failed pod's report as the desktop reads it (the worker's contract model replaces it in `parse_failed_report`)."""

    schema_version: SchemaVersion
    run_id: Ulid
    pod_id: PodId
    reason: OpenName
    diagnostic: GpuDiagnostic


def failed_prefix(run_id: str) -> str:
    """Return the prefix of a run's failed reports and logs."""
    return f"{RUNS_PREFIX}{run_id}/{FAILED_OBJECT_PREFIX}"


def parse_failed_report(key: str, run_id: str, body: bytes) -> FailedReport | None:
    """Return the report stored at the key, or None when it cannot be read or does not belong there.

    Its run, its pod (the key's) and its diagnostic's pod must agree. Only the error's type is
    logged: its text would quote worker-written values.
    """
    pod_id = key.removeprefix(failed_prefix(run_id)).removesuffix(JSON_SUFFIX)
    try:
        report = FailedReport.model_validate_json(body)
    except ValidationError as error:
        logger.warning("Run %s: skipping the unreadable failed report %r (%s)", run_id, key, type(error).__name__)
        return None
    owners = {report.pod_id, report.diagnostic.pod_id}
    if report.run_id != run_id or owners != {pod_id}:
        logger.warning("Run %s: skipping the failed report %r (it names another run or pod)", run_id, key)
        return None
    return report


def read_failed_reports(store: ObjectStore, run_id: str, keys: Keys) -> tuple[FailedReport, ...]:
    """Return the run's failed reports (`keys`: the run's object keys if listed already, else None).

    A key whose pod id is not letters and digits only is skipped: its report cannot name that pod.

    Raises:
        StorageError: R2 could not be read.
    """
    prefix = failed_prefix(run_id)
    if keys is None:
        keys = [found.key for found in store.list_objects(prefix)]
    under = [key for key in keys if key.startswith(prefix)]
    reports = [key for key in under if key.endswith(JSON_SUFFIX)]
    found = [_read(store, run_id, key) for key in reports]
    return tuple(report for report in found if report is not None)


def _read(store: ObjectStore, run_id: str, key: str) -> FailedReport | None:
    body = store.read(key)
    return None if body is None else parse_failed_report(key, run_id, body)


def record_failed(state: LocalState, run_id: str, reports: Iterable[FailedReport], now: datetime) -> RunPayload:
    """Add the failed pods the run has not recorded yet (by pod id), by the time of their diagnostic; return the payload.

    A GPU type learnt since (a queued pod's read naming the pod) fills an earlier entry.
    """
    payload = read_payload(state, run_id)
    known = {entry.pod_id for entry in payload.failed_pods}
    new = [report for report in reports if report.pod_id not in known]
    added = [_record(payload, report) for report in new]
    kept = [_typed(payload, entry) for entry in payload.failed_pods]
    merged = tuple(sorted((*kept, *added), key=_failed_order))
    if merged == payload.failed_pods:
        return payload
    update_run(state, run_id, now, changes={"failed_pods": merged})
    return read_payload(state, run_id)


def record_listed_failed(store: LazyStore, state: LocalState, run_id: str, now: datetime) -> DomainError | None:
    """List the run's failed reports and record the new ones; return the R2 error that kept them from being read.

    Raises:
        CancelledError: The request was cancelled.
    """
    try:
        reports = read_failed_reports(store.get(), run_id, None)
    except CancelledError:
        raise
    except DomainError as error:
        logger.warning("Run %s: its failed GPU reports could not be listed (%s)", run_id, error.code)
        return error
    record_failed(state, run_id, reports, now)
    return None


def _record(payload: RunPayload, report: FailedReport) -> FailedPodRecord:
    gpu_type_id = payload.pod_gpu_type_id(report.pod_id)
    return FailedPodRecord(
        pod_id=report.pod_id,
        gpu_type_id=gpu_type_id,
        reason=report.reason,
        diagnostic=report.diagnostic,
    )


def _typed(payload: RunPayload, entry: FailedPodRecord) -> FailedPodRecord:
    if entry.gpu_type_id is not None:
        return entry
    gpu_type_id = payload.pod_gpu_type_id(entry.pod_id)
    return entry if gpu_type_id is None else entry.model_copy(update={"gpu_type_id": gpu_type_id})


def _failed_order(entry: FailedPodRecord) -> tuple[datetime, str]:
    return entry.diagnostic.at, entry.pod_id
