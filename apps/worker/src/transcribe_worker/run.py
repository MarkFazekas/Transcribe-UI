"""Worker child process (started by the entry): transcribe every ready batch, then exit.

Exit code 0 means the run ended normally, failed jobs included; 1 means it could not work
(configuration, storage or engine start); 87 (`EXIT_CLAIM_LOST`) means the run was over or
claimed by another pod, and nothing was written. Either way the entry then terminates the pod
(on 87 also in test mode).
"""

import logging
import os
import sys
import time
from datetime import UTC, datetime

from pydantic import ValidationError

from transcribe_worker.engine.host import EngineProcess
from transcribe_worker.pipeline.audio import decode_to_wav
from transcribe_worker.pipeline.config import WorkerConfig
from transcribe_worker.pipeline.constants import ENGINE_START_TIMEOUT_S, EXIT_FAILED, LOG_FILE_NAME
from transcribe_worker.pipeline.logs import configure_logging
from transcribe_worker.pipeline.pod import read_host_facts
from transcribe_worker.pipeline.ports import WorkerPorts
from transcribe_worker.pipeline.runner import run_worker
from transcribe_worker.pipeline.storage import S3ObjectStore, r2_client

logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(UTC)


def main() -> int:
    """Read the configuration from the environment and run the worker."""
    host = read_host_facts(os.environ, time.monotonic())
    try:
        config = WorkerConfig.from_env(os.environ, utc_now())
    except ValidationError as error:
        logging.basicConfig(level=logging.INFO)
        logger.critical("invalid worker configuration; check: %s", _invalid_fields(error))
        return EXIT_FAILED
    except KeyError as error:
        logging.basicConfig(level=logging.INFO)
        logger.critical("unknown engine %s", error)
        return EXIT_FAILED
    configure_logging(config.work_dir / LOG_FILE_NAME)
    engine = EngineProcess(
        config.engine_factory,
        ENGINE_START_TIMEOUT_S,
        redacted_values=config.redacted_values,
    )
    ports = WorkerPorts(
        store=S3ObjectStore(r2_client(config.r2), config.r2.bucket),
        engine=engine,
        decode=decode_to_wav,
        now=utc_now,
        monotonic=time.monotonic,
        host=host,
    )
    return run_worker(config, ports)


def _invalid_fields(error: ValidationError) -> str:
    """Return the names of the invalid fields; the values (possibly secrets) are left out."""
    details = error.errors(include_input=False, include_url=False)
    return ", ".join(_location(detail["loc"]) for detail in details)


def _location(parts: tuple[int | str, ...]) -> str:
    return ".".join(str(part) for part in parts)


if __name__ == "__main__":
    sys.exit(main())
