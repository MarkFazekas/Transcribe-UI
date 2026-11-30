"""What the worker learns about its pod when it starts (log only): pod variables and the entry's age."""

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from transcribe_worker.pipeline.constants import (
    LOGGED_ENVIRONMENT,
    LOGGED_ENVIRONMENT_CHARS,
    PROC_ROOT,
    PROC_STAT_START_INDEX,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HostFacts:
    """The pod's facts at the worker's start."""

    # Monotonic seconds at the worker's start.
    started: float
    # The allowlisted environment variables that are set (name, value), in LOGGED_ENVIRONMENT order.
    environment: tuple[tuple[str, str], ...] = ()
    # Seconds the entry (the worker's parent, started with the container) ran before the worker; None when unknown.
    entry_age_s: float | None = None

    def setting(self, name: str) -> str | None:
        """Return a logged environment variable's value, or None when it is not set."""
        return dict(self.environment).get(name)


def read_host_facts(
    env: Mapping[str, str],
    started: float,
    proc_root: Path = PROC_ROOT,
    entry_pid: int | None = None,
) -> HostFacts:
    """Return the pod's facts: only allowlisted variables are read from `env` (it holds secrets).

    `entry_pid` is the entry's process id (default: this process's parent, which the entry starts).
    """
    present = [name for name in LOGGED_ENVIRONMENT if name in env]
    settings = [env[name][:LOGGED_ENVIRONMENT_CHARS] for name in present]
    environment = tuple(zip(present, settings, strict=True))
    pid = os.getppid() if entry_pid is None else entry_pid
    entry_age_s = process_age_s(proc_root, pid)
    return HostFacts(started=started, environment=environment, entry_age_s=entry_age_s)


def process_age_s(proc_root: Path, pid: int) -> float | None:
    """Return the seconds since process `pid` started, or None when /proc cannot tell."""
    stat_file = proc_root / str(pid) / "stat"
    try:
        uptime = (proc_root / "uptime").read_text(encoding="ascii")
        stat = stat_file.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return None
    try:
        uptime_s = float(uptime.split()[0])
    except (ValueError, IndexError):
        return None
    _, _, after_name = stat.rpartition(")")
    fields = after_name.split()
    try:
        started_s = int(fields[PROC_STAT_START_INDEX]) / os.sysconf("SC_CLK_TCK")
    except (ValueError, IndexError, OSError):
        return None
    age_s = uptime_s - started_s
    return age_s if age_s >= 0 else None


def log_host(host: HostFacts) -> None:
    """Log the allowlisted pod variables and the timeline's first point, the entry's start."""
    variables = (f"{name}={setting!r}" for name, setting in host.environment)
    logger.info("pod environment: %s", ", ".join(variables) or "none set")
    if host.entry_age_s is None:
        logger.info("timeline: entry start unknown; the times count from the worker's start")
    else:
        logger.info("timeline: entry start; the worker started %.1f s after it", host.entry_age_s)
