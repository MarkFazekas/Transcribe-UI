"""The GPU reports of a run (plans/secure-gpus.md §5a, Q49).

A pod whose engine could not start on its GPU (a model load or GPU self-test failure) writes a
diagnostic: before any claim into its own `failed-<pod_id>.json` (recorded in the payload's
`failed_pods`, `runs/failed_reports.py`), or into a `failed` status of the run. The collection
(`runs/collect.py`) renders each diagnostic of the run's payload, once per pod id, into
`<log dir>/gpu-report-<run_id>-<pod_id>.txt` when that file is missing, so the user can send it
as feedback:

- only for a pod id of letters and digits only (matched whole; it goes into a file name), else
  the skip is logged;
- rendered deterministically from the payload (no "now"), every text the worker supplied
  stripped of control and bidi characters first;
- published whole and never over another file (`worker_logs.publish_once`);
- its path recorded in the payload's `gpu_reports`, and one pointer line in the app log ("gpu
  report: {gpu} {reason}: {path}"), never the report's content.

A write that fails raises `OSError`, which the collection retries at the next refresh.
"""

import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from transcribe_contracts.classes import RunStatus as WorkerStatus
from transcribe_contracts.constants import POD_FAILURE_ENGINE_START, POD_FAILURE_SELF_TEST
from transcribe_contracts.diagnostic import DiagnosticFrame, GpuDiagnostic
from transcribe_ui.runs.constants import (
    GPU_REPORT_NAME,
    GPU_REPORT_POINTER,
    GPU_REPORT_TEMP_PREFIX,
    REPORT_POD_ID_PATTERN,
    SELF_TEST_STAGE_PREFIX,
    STRIPPED_CATEGORIES,
    UNKNOWN_GPU_TEXT,
)
from transcribe_ui.runs.payloads import RunPayload, gpu_display_name
from transcribe_ui.runs.records import read_payload, update_run
from transcribe_ui.runs.worker_logs import publish_once
from transcribe_ui.state.store import LocalState

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GpuReport:
    """One diagnostic to keep: its pod, the GPU's display name, why the pod failed, and the diagnostic."""

    pod_id: str
    gpu: str
    reason: str
    diagnostic: GpuDiagnostic


def clean(text: str) -> str:
    """Return a worker-supplied text with every control and bidi (format) character replaced by a space."""
    return "".join(_kept(char) for char in text)


def _kept(char: str) -> str:
    return " " if unicodedata.category(char) in STRIPPED_CATEGORIES else char


def gpu_reports(payload: RunPayload) -> tuple[GpuReport, ...]:
    """Return the run's diagnostics to keep, once per pod id: the failed pods' in order, then the final status's."""
    found: dict[str, GpuReport] = {}
    for entry in payload.failed_pods:
        diagnostic = entry.diagnostic
        gpu = gpu_display_name(entry.gpu_type_id, diagnostic.gpu_name)
        shown = clean(gpu or UNKNOWN_GPU_TEXT)
        failed = GpuReport(entry.pod_id, shown, entry.reason, diagnostic)
        found.setdefault(entry.pod_id, failed)
    final = payload.final_status
    if final is not None and final.diagnostic is not None:
        gpu_type = payload.gpu_type_id or payload.pod_gpu_type_id(final.pod_id)
        reason = _reason_of(final.diagnostic)
        report = _report(final, gpu_display_name(gpu_type, final.diagnostic.gpu_name), reason)
        if report is not None:
            found.setdefault(report.pod_id, report)
    return tuple(found.values())


def _report(status: WorkerStatus, gpu: str | None, reason: str) -> GpuReport | None:
    diagnostic = status.diagnostic
    if diagnostic is None:
        return None
    if diagnostic.pod_id != status.pod_id:
        logger.warning("No GPU report for pod %r: its diagnostic names another pod", status.pod_id)
        return None
    return GpuReport(status.pod_id, clean(gpu or UNKNOWN_GPU_TEXT), reason, diagnostic)


def _reason_of(diagnostic: GpuDiagnostic) -> str:
    self_test = diagnostic.stage.startswith(SELF_TEST_STAGE_PREFIX)
    return POD_FAILURE_SELF_TEST if self_test else POD_FAILURE_ENGINE_START


def report_path(log_dir: Path, run_id: str, pod_id: str) -> Path | None:
    """Return where a pod's GPU report is kept; None for a pod id that is not letters and digits only."""
    if re.fullmatch(REPORT_POD_ID_PATTERN, pod_id) is None:
        return None
    return log_dir / GPU_REPORT_NAME.format(run_id=run_id, pod_id=pod_id)


def keep_gpu_reports(state: LocalState, run_id: str, now: datetime) -> None:
    """Write each of the run's GPU reports that is missing, record its path and log a pointer to it once.

    Raises:
        OSError: A report could not be written (retried at the next refresh).
    """
    payload = read_payload(state, run_id)
    log_dir = state.paths.log_dir
    recorded = list(payload.gpu_reports)
    for report in gpu_reports(payload):
        path = report_path(log_dir, run_id, report.pod_id)
        if path is None:
            logger.warning(
                "Run %s: no GPU report for the pod id %r (not letters and digits only)", run_id, report.pod_id
            )
            continue
        if not path.exists():
            body = render(run_id, report).encode()
            publish_once(log_dir, (path,), body, GPU_REPORT_TEMP_PREFIX.format(run_id=run_id))
        if str(path) not in recorded:
            recorded.append(str(path))
            logger.info("%s %s %s: %s", GPU_REPORT_POINTER, report.gpu, clean(report.reason), path)
    if tuple(recorded) != payload.gpu_reports:
        update_run(state, run_id, now, changes={"gpu_reports": tuple(recorded)})


def render(run_id: str, report: GpuReport) -> str:
    """Return the report's text, built from the payload alone (the same input gives the same text)."""
    diagnostic = report.diagnostic
    versions = sorted(diagnostic.runtime.items())
    runtime = [_runtime_line(name, version) for name, version in versions]
    frames = [_frame_line(frame) for frame in diagnostic.frames]
    exceptions = " <- ".join(clean(name) for name in diagnostic.exceptions)
    lines = [
        "Transcribe-UI GPU report",
        f"Run: {run_id}",
        f"Pod: {report.pod_id}",
        f"GPU: {report.gpu}",
        f"Reason: {clean(report.reason)}",
        f"Stage: {clean(diagnostic.stage)}",
        f"At: {diagnostic.at.isoformat()}",
        f"GPU name (NVML): {_shown(diagnostic.gpu_name)}",
        f"Compute capability: {_shown(diagnostic.compute_capability)}",
        f"Driver: {_shown(diagnostic.driver)}",
        f"CUDA (driver): {_shown(diagnostic.cuda_driver)}",
        f"CUDA (image): {_shown(diagnostic.image_cuda)}",
        f"Contracts: {_shown(diagnostic.contracts_version)}",
        "Runtime:",
        *(runtime or ["  unknown"]),
        f"Error: {clean(diagnostic.error)}",
        f"Exceptions: {exceptions or 'unknown'}",
        "Traceback (innermost last):",
        *(frames or ["  unknown"]),
    ]
    return "".join(f"{line}\n" for line in lines)


def _runtime_line(name: str, version: str) -> str:
    return f"  {clean(name)}: {clean(version)}"


def _frame_line(frame: DiagnosticFrame) -> str:
    filename = clean(frame.filename)
    return f"  {filename}:{frame.line} in {clean(frame.function)}"


def _shown(text: str | None) -> str:
    return "unknown" if text is None else clean(text)
