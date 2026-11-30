"""How a claimed run ends: its final status, or the release of a claimant that failed on its GPU.

A run ends `finished`, or `failed` with its error; an engine that could not start adds a GPU
diagnostic (in a single-pod run and a multi-queue run alike). Only in a multi-queue run
(`TRANSCRIBE_HANDOFF=true`), and only while the claimant is not settled (no `engine_ready` yet),
does an engine start or GPU self-test failure release the run instead (plans/secure-gpus.md §5a
"The release"); the release path never publishes a final status. Every other failure keeps the
claim, since any other pod would fail the same way.
"""

import logging
from dataclasses import dataclass

from transcribe_contracts.claims import RunRelease
from transcribe_contracts.constants import (
    RELEASE_REASON_ENGINE_START,
    RELEASE_REASON_SELF_TEST,
    STAGE_SELF_TEST_DECODE,
    STAGE_SELF_TEST_TORCH,
)
from transcribe_contracts.diagnostic import GpuDiagnostic
from transcribe_worker.engine.host import EngineStartError, describe
from transcribe_worker.engine.sanitize import sanitized
from transcribe_worker.pipeline.claim import gpu_text, release_run
from transcribe_worker.pipeline.constants import LOG_FILE_NAME
from transcribe_worker.pipeline.diagnostic import DiagnosticContext, gpu_diagnostic
from transcribe_worker.pipeline.status import failed_status
from transcribe_worker.pipeline.work import RunContext

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Ending:
    """How the run ends: `error` None for `finished`; a release reason when the run is given back."""

    error: str | None
    diagnostic: GpuDiagnostic | None = None
    release_reason: str | None = None


def failed_ending(run: RunContext, failure: Exception) -> Ending:
    """Return the ending of a run that failed with `failure` (a GPU diagnostic and maybe a release for an engine start)."""
    if not isinstance(failure, EngineStartError):
        return Ending(describe(failure))
    secrets = tuple(secret.get_secret_value() for secret in run.config.redacted_values)
    error = sanitized(describe(failure), secrets)
    diagnostic = _diagnostic(run, failure, secrets)
    if not run.config.handoff or run.status.snapshot().engine_ready:
        return Ending(error, diagnostic)
    report = failure.failure
    on_self_test = report is not None and report.stage in {STAGE_SELF_TEST_DECODE, STAGE_SELF_TEST_TORCH}
    reason = RELEASE_REASON_SELF_TEST if on_self_test else RELEASE_REASON_ENGINE_START
    return Ending(error, diagnostic, reason)


def close_run(run: RunContext, ending: Ending) -> None:
    """Wait for the owner's cancel (within its budget), then publish the final status or release the run."""
    for cancel in run.competitors:
        cancel.wait()
    if ending.release_reason is None:
        run.status.finish(ending.error, ending.diagnostic)
        return
    try:
        _release(run, ending, ending.release_reason)
    except Exception:
        logger.exception("the release of run %s failed; the desktop releases the run", run.config.run_id)


def _diagnostic(run: RunContext, failure: EngineStartError, secrets: tuple[str, ...]) -> GpuDiagnostic | None:
    ports = run.ports
    context = DiagnosticContext(run.config.pod_id, ports.host, ports.now, secrets)
    try:
        return gpu_diagnostic(failure, run.ports.engine.gpu, context)
    except Exception:
        logger.exception("could not build the GPU diagnostic")
        return None


def _release(run: RunContext, ending: Ending, reason: str) -> None:
    """Give the run back; never publishes a final status (a skipped release leaves the non-final one)."""
    claim = run.claim
    run_id = claim.run_id
    logger.warning("releasing run %s on %s: %s", run_id, gpu_text(claim), reason)
    if not run.status.stop_for_release():
        logger.error("the status upload did not stop in time: the release is skipped; the desktop releases the run")
        return
    error = ending.error or reason
    snapshot = run.status.snapshot()
    status = failed_status(snapshot, error, ending.diagnostic, run.ports.now)
    report = RunRelease(claim=claim, reason=reason, status=status)
    log_file = run.config.work_dir / LOG_FILE_NAME
    if release_run(run.ports.store, report, log_file, run.ports.sleep):
        logger.info("released run %s on %s: %s", run_id, gpu_text(claim), reason)
    else:
        logger.error("the release of run %s did not complete; the desktop releases the run", run_id)
