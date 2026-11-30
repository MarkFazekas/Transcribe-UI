"""The run: claim it, plan, start the engine, process every pending job in order, finish the batches."""

import logging

from transcribe_worker.pipeline.audio import log_disk_usage
from transcribe_worker.pipeline.backup import Backup
from transcribe_worker.pipeline.claim import claim_run, log_releases
from transcribe_worker.pipeline.config import WorkerConfig
from transcribe_worker.pipeline.constants import EXIT_FAILED, EXIT_OK
from transcribe_worker.pipeline.ending import Ending, close_run, failed_ending
from transcribe_worker.pipeline.plan import plan_run
from transcribe_worker.pipeline.pod import log_host
from transcribe_worker.pipeline.ports import WorkerPorts
from transcribe_worker.pipeline.pricing import RunFigures, Timeline, log_pricing
from transcribe_worker.pipeline.status import start_status
from transcribe_worker.pipeline.work import RunContext, process_plan

logger = logging.getLogger(__name__)


def run_worker(config: WorkerConfig, ports: WorkerPorts) -> int:
    """Process every pending job of the batches the run's lease lists; return the process exit code.

    The run is claimed first: a pod whose run is over or claimed by another pod writes nothing
    and returns EXIT_CLAIM_LOST. Failed jobs do not fail the run. EXIT_FAILED means the run
    could not work (no claim, no readable lease, storage unreachable, engine not starting) or
    left jobs without a result in R2 for the next run. An interruption (KeyboardInterrupt,
    SystemExit) is recorded as a failed run and propagates.
    """
    log_host(ports.host)
    log_disk_usage("at start", config.work_dir)
    claimed = claim_run(config, ports)
    if claimed.claim is None:
        return claimed.exit_code
    log_releases(ports.store, config.run_id)
    status = start_status(ports.store, config, ports.now)
    backup = Backup(config.backup_dir)
    timeline = Timeline(ports.host)
    run = RunContext(config, ports, backup, status, timeline, claimed.claim)
    ending = Ending(error="the run was interrupted")
    try:
        process_plan(run, plan_run(ports.store, backup, config.run_id))
        ending = Ending(error=None)
    except Exception as failure:
        logger.exception("the run failed")
        ending = failed_ending(run, failure)
    finally:
        _finish(run, ending)
    return EXIT_FAILED if ending.error else EXIT_OK


def _finish(run: RunContext, ending: Ending) -> None:
    """Log disk use, stop the engine, log the run's phase sums and pricing summary, and record the end."""
    ports = run.ports
    log_disk_usage("at the end", run.config.work_dir)
    try:
        ports.engine.close()
    except Exception:
        logger.exception("could not stop the engine process")
    run.totals.log()
    run.timeline.mark_end(ports.monotonic())
    gpu = ports.engine.gpu
    figures = RunFigures(run.config.run_id, run.totals, gpu, run.timeline)
    log_pricing(figures)
    close_run(run, ending)
