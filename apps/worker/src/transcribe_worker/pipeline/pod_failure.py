"""The report of a pod whose engine could not start before its claim (plans/secure-gpus.md §5a "The worker").

The pod never claimed the run, so it writes only its own two objects: `failed-<pod_id>.log` (its
log so far) and then `failed-<pod_id>.json` (`PodFailure`: the reason and the sanitized GPU
diagnostic). Both are conditional puts, so a restarted container never overwrites them, and the
report goes last, so a reader that finds it finds the log too (unless the log's put failed: the
report is still written). Nothing here fails the pod's end:
a write that fails is only logged, the run's other queued pods may still claim the run, and the
desktop ends the run once nothing of it may still run or wait.
"""

import logging

from transcribe_contracts import claim_layout
from transcribe_contracts.claims import PodFailure
from transcribe_contracts.constants import (
    DIAGNOSTIC_NAME_MAX,
    POD_FAILURE_ENGINE_START,
    POD_FAILURE_SELF_TEST,
    SCHEMA_VERSION,
    STAGE_SELF_TEST_DECODE,
    STAGE_SELF_TEST_TORCH,
    STAGE_UNKNOWN,
)
from transcribe_contracts.diagnostic import GpuDiagnostic
from transcribe_worker.engine.host import EngineStartError
from transcribe_worker.engine.sanitize import bounded
from transcribe_worker.pipeline.config import WorkerConfig
from transcribe_worker.pipeline.constants import JSON_CONTENT_TYPE, LOG_CONTENT_TYPE, LOG_FILE_NAME
from transcribe_worker.pipeline.diagnostic import diagnose, start_error_text
from transcribe_worker.pipeline.ports import WorkerPorts
from transcribe_worker.pipeline.storage import ObjectStore

logger = logging.getLogger(__name__)


def pod_failure(config: WorkerConfig, ports: WorkerPorts, failure: EngineStartError) -> PodFailure:
    """Log the failed engine start and return this pod's report of it (built then, so the diagnostic's time is then).

    The log has the sanitized text only, no traceback: it or a chained cause may name a secret.
    """
    logger.error("the engine could not start: %s", start_error_text(config, failure))
    diagnostic = _diagnostic(config, ports, failure)
    reason = _reason(failure)
    return PodFailure(run_id=config.run_id, pod_id=config.pod_id, reason=reason, diagnostic=diagnostic)


def write_pod_failure(config: WorkerConfig, store: ObjectStore, report: PodFailure) -> None:
    """Write this pod's `failed-<pod_id>` log, then its report (also after a failed log); failures are only logged."""
    run_id = report.run_id
    pod_id = report.pod_id
    # Logged first, so the copied log ends with it.
    logger.error(
        "pod %s could not start its engine (%s): it leaves run %s to the run's other pods",
        pod_id,
        report.reason,
        run_id,
    )
    log_file = config.work_dir / LOG_FILE_NAME
    try:
        if log_file.exists():
            store.write_new(claim_layout.pod_failure_log_key(run_id, pod_id), log_file.read_bytes(), LOG_CONTENT_TYPE)
    except Exception:
        logger.exception("could not write the log of failed pod %s", pod_id)
    try:
        store.write_new(
            claim_layout.pod_failure_key(run_id, pod_id), report.model_dump_json().encode(), JSON_CONTENT_TYPE
        )
    except Exception:
        logger.exception("could not write the report of failed pod %s", pod_id)


def _reason(failure: EngineStartError) -> str:
    report = failure.failure
    on_self_test = report is not None and report.stage in {STAGE_SELF_TEST_DECODE, STAGE_SELF_TEST_TORCH}
    return POD_FAILURE_SELF_TEST if on_self_test else POD_FAILURE_ENGINE_START


def _diagnostic(config: WorkerConfig, ports: WorkerPorts, failure: EngineStartError) -> GpuDiagnostic:
    """Return the GPU diagnostic, or (when it cannot be built) one with the stage `unknown` and the sanitized error."""
    diagnostic = diagnose(config, ports, failure)
    if diagnostic is not None:
        return diagnostic
    return GpuDiagnostic(
        pod_id=bounded(config.pod_id, DIAGNOSTIC_NAME_MAX),
        at=ports.now(),
        stage=STAGE_UNKNOWN,
        contracts_version=SCHEMA_VERSION,
        error=start_error_text(config, failure),
    )
