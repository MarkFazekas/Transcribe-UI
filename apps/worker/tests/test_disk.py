"""Disk use logging of the worker (architecture §5.3)."""

import logging
from pathlib import Path

import pytest

from transcribe_worker.pipeline.audio import log_disk_usage

# Logger of the disk use lines.
DISK_LOGGER = "transcribe_worker.pipeline.audio"


def test_unreadable_work_dir_is_logged_not_raised(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A work folder that does not exist yields an "unreadable" part, not an exception."""
    caplog.set_level(logging.INFO, logger=DISK_LOGGER)
    missing = tmp_path / "missing"

    log_disk_usage("at start", missing)

    lines = [record.getMessage() for record in caplog.records if record.name == DISK_LOGGER]
    assert [f"{missing} unreadable" in line for line in lines] == [True]
