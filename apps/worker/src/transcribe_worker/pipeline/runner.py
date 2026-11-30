"""The run: plan, start the engine (its GPU self-test included), claim, process every pending job, finish.

Before its claim a pod writes nothing to the run's shared objects (plans/secure-gpus.md §5a "The
worker"): it reads the lease and plans, starts prefetching the audio, and starts the engine. A
pod whose engine cannot start writes only its own `failed-<pod_id>` report and log; a pod whose
run is over or claimed by another pod writes nothing.
"""

import logging
from contextlib import closing

from transcribe_worker.engine.host import EngineStartError
from transcribe_worker.pipeline.audio import log_disk_usage
from transcribe_worker.pipeline.backup import Backup
from transcribe_worker.pipeline.claim import claim_run, has_usable_pod_id
from transcribe_worker.pipeline.config import WorkerConfig
from transcribe_worker.pipeline.constants import EXIT_CLAIM_LOST, EXIT_FAILED, EXIT_OK
from transcribe_worker.pipeline.ending import Ending, failed_ending
from transcribe_worker.pipeline.plan import RunOverError, RunPlan, plan_run
from transcribe_worker.pipeline.pod import log_host
from transcribe_worker.pipeline.ports import WorkerPorts
from transcribe_worker.pipeline.pricing import Timeline
from transcribe_worker.pipeline.starting import PodStart
from transcribe_worker.pipeline.work import prefetcher_of, process_plan

logger = logging.getLogger(__name__)


def run_worker(config: WorkerConfig, ports: WorkerPorts) -> int:
    """Process every pending job of the batches the run's lease lists; return the process exit code.

    The run is claimed only once the engine started and passed its GPU self-test. A pod whose
    run is over or claimed by another pod writes nothing and returns EXIT_CLAIM_LOST. A pod whose
    engine cannot start writes its `failed-<pod_id>` report and returns EXIT_FAILED. Failed jobs
    do not fail the run. EXIT_FAILED also means the claimed run could not work (no readable
    lease, storage unreachable, the engine not starting again) or left jobs without a result in
    R2 for the next run, or that the pod could not claim (a malformed pod id, R2 unreachable).
    An interruption (KeyboardInterrupt, SystemExit) of a claimed run is recorded as a failed run
    and propagates.
    """
    log_host(ports.host)
    log_disk_usage("at start", config.work_dir)
    if not has_usable_pod_id(config):
        return EXIT_FAILED
    started_at = ports.now()
    backup = Backup(config.backup_dir)
    pod = PodStart(config, ports, backup, started_at, Timeline(ports.host))
    planned = _plan(pod)
    if planned is None:
        return EXIT_CLAIM_LOST
    # `close` records the end, also of an interrupted run.
    with closing(pod):
        lost = _work(pod, planned)
    if lost is not None:
        return lost
    return EXIT_FAILED if pod.failed else EXIT_OK


def _plan(pod: PodStart) -> RunPlan | Exception | None:
    """Plan the run (reads only); None when the run is over, the error when it cannot be planned (the claimant fails with it)."""
    run_id = pod.config.run_id
    try:
        return plan_run(pod.ports.store, pod.backup, run_id)
    except RunOverError:
        logger.warning("run %s is over: this pod ends itself", run_id)
        return None
    except Exception as error:
        logger.exception("run %s cannot be planned; it fails once this pod claims it", run_id)
        return error


def _work(pod: PodStart, planned: RunPlan | Exception) -> int | None:
    """Start the engine and claim the run, then work; return the exit code of a pod that may not work."""
    jobs = planned.to_transcribe if isinstance(planned, RunPlan) else []
    # Started first, so the downloads overlap the model load.
    with prefetcher_of(pod.config, pod.ports, jobs) as prefetcher:
        if not pod.start_engine():
            return None
        claimed = claim_run(pod.config, pod.ports)
        if claimed.claim is None:
            return claimed.exit_code
        run = pod.claimed(claimed.claim)
        if isinstance(planned, Exception):
            pod.ending = failed_ending(run, planned)
            return None
        try:
            process_plan(run, planned, prefetcher)
        except EngineStartError as error:
            # `failed_ending` logs it, sanitized (no traceback: it may name a secret).
            pod.ending = failed_ending(run, error)
        except Exception as error:
            logger.exception("the run failed")
            pod.ending = failed_ending(run, error)
        else:
            pod.ending = Ending(error=None)
    return None
