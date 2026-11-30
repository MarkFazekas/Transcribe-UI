"""The failed GPUs of a multi-queue run (plans/secure-gpus.md §5a): `runs/<run_id>/failed-<pod_id>.json` and `.log`.

A pod whose engine could not start on its GPU, or whose GPU self-test failed, writes nothing to
the run's shared objects (it never claimed): only its own report (`PodFailure`: its reason and
sanitized GPU diagnostic) and its log, then it ends; the run's other queued pods keep waiting.
The desktop lists the reports (one `LIST`) at each refresh of a multi-queue run and at the
collection, and records each once in the payload's `failed_pods` (merged by pod id, never
replaced): they are shown as that GPU's failure and kept as its GPU report.
"""

import logging
from collections.abc import Collection, Iterable
from datetime import datetime

from transcribe_contracts.claim_layout import failed_pods_prefix, parse_failed_pod_key
from transcribe_contracts.claims import PodFailure
from transcribe_contracts.constants import JSON_SUFFIX
from transcribe_contracts.errors import ContractError
from transcribe_contracts.reading import read_pod_failure
from transcribe_ui.api.errors import CancelledError, DomainError
from transcribe_ui.runs.cloud import LazyStore
from transcribe_ui.runs.gpu_reports import clean
from transcribe_ui.runs.payloads import FailedPodRecord, RunPayload
from transcribe_ui.runs.records import read_payload, update_run
from transcribe_ui.state.store import LocalState
from transcribe_ui.storage.r2 import ObjectStore

logger = logging.getLogger(__name__)

# The object keys of a run already listed, or None to list its failed pods' objects.
type Keys = Iterable[str] | None
# The pods whose failure the run recorded already (their reports are not read again).
type Known = Collection[str]
# The R2 error that kept the failed reports from being listed (None: they were).
type ListFailure = DomainError | None


def read_failed_reports(store: ObjectStore, run_id: str, keys: Keys, known: Known) -> tuple[PodFailure, ...]:
    """Return the run's failed pods' reports (`keys`: the run's object keys if listed already, else None).

    A report of a pod in `known` (recorded already) is not read again.

    A key that is not a report of this run (a malformed pod id included), or a report that
    cannot be read or does not match its key, is skipped; only the error's type is logged, as its
    text would quote worker-written values.

    Raises:
        StorageError: R2 could not be read.
    """
    if keys is None:
        keys = [found.key for found in store.list_objects(failed_pods_prefix(run_id))]
    reports = [key for key in keys if _is_report(run_id, key, known)]
    found = [_read(store, run_id, key) for key in reports]
    return tuple(report for report in found if report is not None)


def _is_report(run_id: str, key: str, known: Known) -> bool:
    parts = parse_failed_pod_key(key)
    if parts is None or parts.pod_id in known:
        return False
    return parts.run_id == run_id and parts.suffix == JSON_SUFFIX


def _read(store: ObjectStore, run_id: str, key: str) -> PodFailure | None:
    body = store.read(key)
    if body is None:
        return None
    try:
        return read_pod_failure(key, body)
    except ContractError as error:
        logger.warning("Run %s: skipping the unreadable failed report %r (%s)", run_id, key, type(error).__name__)
        return None


def record_failed(state: LocalState, run_id: str, reports: Iterable[PodFailure], now: datetime) -> RunPayload:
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


def record_listed_failed(store: LazyStore, state: LocalState, run_id: str, now: datetime) -> ListFailure:
    """List the run's failed reports and record the new ones; return the R2 error that kept them from being read.

    Raises:
        CancelledError: The request was cancelled.
    """
    known = [entry.pod_id for entry in read_payload(state, run_id).failed_pods]
    try:
        reports = read_failed_reports(store.get(), run_id, None, known)
    except CancelledError:
        raise
    except DomainError as error:
        logger.warning("Run %s: its failed GPU reports could not be listed (%s)", run_id, error.code)
        return error
    record_failed(state, run_id, reports, now)
    return None


def _record(payload: RunPayload, report: PodFailure) -> FailedPodRecord:
    """Return how the run keeps a failed pod; the GPU name the worker wrote is cleaned once, here."""
    gpu_type_id = payload.pod_gpu_type_id(report.pod_id)
    diagnostic = report.diagnostic
    gpu_name = diagnostic.gpu_name
    if gpu_name is not None:
        diagnostic = diagnostic.model_copy(update={"gpu_name": clean(gpu_name)})
    pod_id = report.pod_id
    return FailedPodRecord(pod_id=pod_id, gpu_type_id=gpu_type_id, reason=report.reason, diagnostic=diagnostic)


def _typed(payload: RunPayload, entry: FailedPodRecord) -> FailedPodRecord:
    if entry.gpu_type_id is not None:
        return entry
    gpu_type_id = payload.pod_gpu_type_id(entry.pod_id)
    return entry if gpu_type_id is None else entry.model_copy(update={"gpu_type_id": gpu_type_id})


def _failed_order(entry: FailedPodRecord) -> tuple[datetime, str]:
    return entry.diagnostic.at, entry.pod_id
