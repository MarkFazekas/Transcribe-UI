"""How a claimed run ends: `finished`, or `failed` with its error.

A claimant passed its GPU self-test before it claimed, so its engine fails only when it has to
start again (after a crash or a timeout); that failure adds a GPU diagnostic and sanitizes the
error. A failure before the claim never reaches here: the pod writes its own `failed-<pod_id>`
report instead (`pipeline/pod_failure.py`).
"""

import logging
from dataclasses import dataclass

from transcribe_contracts.diagnostic import GpuDiagnostic
from transcribe_worker.engine.host import EngineStartError, describe
from transcribe_worker.pipeline.diagnostic import diagnose, start_error_text
from transcribe_worker.pipeline.work import RunContext

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Ending:
    """How the run ends: `error` None for `finished`."""

    error: str | None
    diagnostic: GpuDiagnostic | None = None


def failed_ending(run: RunContext, failure: Exception) -> Ending:
    """Return the ending of a run that failed with `failure` (a GPU diagnostic for an engine that could not start)."""
    if not isinstance(failure, EngineStartError):
        return Ending(describe(failure))
    config = run.config
    error = start_error_text(config, failure)
    # Logged by its sanitized text only: its traceback or a chained cause may name a secret.
    logger.error("the engine could not start again: %s", error)
    return Ending(error, diagnose(config, run.ports, failure))


def close_run(run: RunContext, ending: Ending) -> None:
    """Wait for the owner's cancel (within its budget), then publish the final status."""
    for cancel in run.competitors:
        cancel.wait()
    run.status.finish(ending.error, ending.diagnostic)
