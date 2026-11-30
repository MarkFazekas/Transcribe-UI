"""One worker start (plans/secure-gpus.md §5a "The worker"): its engine start, its claimed run, and its end.

`PodStart` keeps what every path of `runner.run_worker` shares: before the claim, the engine
start and, when it fails, this pod's `failed-<pod_id>` report; after the claim, the run (its
status and the owner's cancel) and how it ends. `close` records the end: the claimed run's
final status, or the report; a pod that may not work records nothing.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime

from transcribe_contracts.claims import PodFailure, RunClaim
from transcribe_worker.engine.host import EngineStartError
from transcribe_worker.pipeline.audio import log_disk_usage
from transcribe_worker.pipeline.backup import Backup
from transcribe_worker.pipeline.config import WorkerConfig
from transcribe_worker.pipeline.ending import Ending, close_run
from transcribe_worker.pipeline.pod_failure import pod_failure, write_pod_failure
from transcribe_worker.pipeline.ports import WorkerPorts
from transcribe_worker.pipeline.pricing import RunFigures, Timeline, log_pricing
from transcribe_worker.pipeline.process import PhaseTotals
from transcribe_worker.pipeline.status import start_status
from transcribe_worker.pipeline.work import RunContext

logger = logging.getLogger(__name__)


def _interrupted() -> Ending:
    return Ending(error="the run was interrupted")


@dataclass
class PodStart:
    """This worker's start: what every path shares, and how it ends."""

    config: WorkerConfig
    ports: WorkerPorts
    backup: Backup
    # When the worker started (the run status's `started_at`).
    started_at: datetime
    timeline: Timeline
    totals: PhaseTotals = field(default_factory=PhaseTotals)
    # The claimed run, once this pod owns it.
    run: RunContext | None = None
    # How the claimed run ends (an interruption leaves this one).
    ending: Ending = field(default_factory=_interrupted)
    # The report of an engine that could not start before the claim.
    failure: PodFailure | None = None

    @property
    def failed(self) -> bool:
        """Return whether the engine could not start or the claimed run failed."""
        return self.failure is not None or self.ending.error is not None

    def start_engine(self) -> bool:
        """Start the engine and its GPU self-test; False (this pod's report kept) when it cannot start."""
        ports = self.ports
        try:
            ports.engine.start()
        except EngineStartError as error:
            logger.exception("the engine could not start")
            self.failure = pod_failure(self.config, ports, error)
            return False
        self.timeline.mark_engine_ready(ports.monotonic())
        return True

    def claimed(self, claim: RunClaim) -> RunContext:
        """Publish the claimed run's first status (its engine ready) and start the owner's cancel."""
        config = self.config
        ports = self.ports
        status = start_status(ports.store, config, ports.now, self.started_at)
        backup = self.backup
        run = RunContext(config, ports, backup, status, self.timeline, claim, self.totals)
        self.run = run
        run.start_owner_cancel()
        return run

    def close(self) -> None:
        """Log disk use, stop the engine, log the phase sums and pricing summary, then record the end."""
        ports = self.ports
        log_disk_usage("at the end", self.config.work_dir)
        try:
            ports.engine.close()
        except Exception:
            logger.exception("could not stop the engine process")
        self.totals.log()
        self.timeline.mark_end(ports.monotonic())
        gpu = ports.engine.gpu
        figures = RunFigures(self.config.run_id, self.totals, gpu, self.timeline)
        log_pricing(figures)
        if self.failure is not None:
            write_pod_failure(self.config, ports.store, self.failure)
        elif self.run is not None:
            close_run(self.run, self.ending)
