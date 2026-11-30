"""Worker logs kept in the user log dir (`worker-<run_id>.log`), written whole and never over another.

A log is written to a temp file in the log dir first (flushed to disk), then published under its
name without replacing anything:

- with a hard link, which fails on a taken name (POSIX and Windows/NTFS alike);
- on a file system without hard links (exFAT, FAT32, some network or FUSE mounts): on Windows by
  renaming the temp file (Windows never renames over an existing file); on POSIX by creating the
  name exclusively (`O_CREAT | O_EXCL`) and writing it, removed again if the write fails.

On POSIX the log dir is then synced, so the log's entry is durable before the run's objects are
deleted from R2 (best effort: some file systems cannot sync a folder). The temp file is removed
after publishing and after a failure, and temp files a crash left for the run are removed before
the next write (the runs lock and the writer lock keep any other writer out); each removal is best
effort and only logged, so an antivirus or indexer handle on Windows never blocks a collection.
The first log of a run is `worker-<run_id>.log`; a log collected again (after a straggler) goes to
`worker-<run_id>-<n>.log` with the next free n from 2, as does each released log of a multi-queue
run (`runs/collect.py`). A log already kept with the same bytes (a collection retried after a
later step failed) is not written again. The GPU reports are published the same way
(`publish_once`, `runs/gpu_reports.py`).
"""

import itertools
import logging
import os
import sys
import tempfile
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path

from transcribe_contracts.constants import LOG_SUFFIX, RUNS_PREFIX
from transcribe_contracts.layout import run_log_key
from transcribe_ui.runs.constants import (
    FAILED_OBJECT_PREFIX,
    FIRST_EXTRA_LOG_NUMBER,
    WORKER_LOG_CREATE_FLAGS,
    WORKER_LOG_EXTRA_NAME,
    WORKER_LOG_FILE_MODE,
    WORKER_LOG_NAME,
    WORKER_LOG_TEMP_PREFIX,
    WORKER_LOG_TEMP_SUFFIX,
)
from transcribe_ui.runs.payloads import FailedPodRecord
from transcribe_ui.state.files import sync_folder
from transcribe_ui.storage.r2 import ObjectStore

logger = logging.getLogger(__name__)


def worker_log_path(log_dir: Path, run_id: str) -> Path:
    """Return where a run's (first) worker log is kept."""
    return log_dir / WORKER_LOG_NAME.format(run_id=run_id)


def keep_run_logs(log_dir: Path, store: ObjectStore, run_id: str, failed: Sequence[FailedPodRecord]) -> None:
    """Keep the run's `worker.log`, then each failed pod's log in order (`keep_log`'s numbering).

    Without a `worker.log` (no pod claimed the run) the last failed pod's log is kept first,
    under the plain name the Worker log button opens, then the others in order.

    Raises:
        StorageError: R2 failed.
        OSError: A log could not be written.
    """
    log = store.read(run_log_key(run_id))
    keys = [failed_log_key(run_id, entry.pod_id) for entry in failed]
    found = [store.read(key) for key in keys]
    bodies = [body for body in found if body is not None]
    rotated = bodies[-1:] + bodies[:-1]
    run_log = [body for body in (log,) if body is not None]
    ordered = [*run_log, *bodies] if run_log else rotated
    for body in ordered:
        keep_log(log_dir, run_id, body)


def failed_log_key(run_id: str, pod_id: str) -> str:
    """Return the key of a failed pod's log (`runs/<run_id>/failed-<pod_id>.log`)."""
    return f"{RUNS_PREFIX}{run_id}/{FAILED_OBJECT_PREFIX}{pod_id}{LOG_SUFFIX}"


def keep_log(log_dir: Path, run_id: str, body: bytes) -> None:
    """Keep the worker log, unless a log with the same bytes is kept already.

    Raises:
        OSError: The log could not be written (nothing partial is left under a log name).
    """
    prefix = WORKER_LOG_TEMP_PREFIX.format(run_id=run_id)
    _discard_leftovers(log_dir, prefix)
    extra = WORKER_LOG_EXTRA_NAME.format(run_id=run_id, number="*")
    kept = [worker_log_path(log_dir, run_id), *log_dir.glob(extra)]
    if any(_same_bytes(path, body) for path in kept):
        return
    publish_once(log_dir, _log_names(log_dir, run_id), body, prefix)


def publish_once(folder: Path, names: Iterable[Path], body: bytes, temp_prefix: str) -> Path | None:
    """Write the body under the first free name of `names`, whole and never over another file; return its path.

    The body goes to a temp file in the folder first (flushed to disk; the temp files a crash
    left under the same prefix are removed before), then is published (see the module
    docstring); the folder is synced after. None when every name is taken.

    Raises:
        OSError: The file could not be written (nothing partial is left under a name).
    """
    _discard_leftovers(folder, temp_prefix)
    staged = _written_temp(folder, temp_prefix, body)
    try:
        published = _publish(staged, body, names)
    except OSError:
        _discard(staged)
        raise
    _discard(staged)
    _sync(folder)
    return published


def _discard_leftovers(folder: Path, temp_prefix: str) -> None:
    """Create the folder if needed; remove the temp files a crash left under the prefix (best effort)."""
    folder.mkdir(parents=True, exist_ok=True)
    for leftover in folder.glob(f"{temp_prefix}*{WORKER_LOG_TEMP_SUFFIX}"):
        _discard(leftover)


def _same_bytes(path: Path, body: bytes) -> bool:
    return path.is_file() and path.read_bytes() == body


def _discard(path: Path) -> None:
    """Remove a temp file if it is there; a failure is only logged (the next write tries again)."""
    try:
        path.unlink(missing_ok=True)
    except OSError as error:
        logger.warning("The temp file %s could not be removed (%s)", path.name, type(error).__name__)


def _sync(log_dir: Path) -> None:
    """Make the new log's folder entry durable (POSIX; best effort where a folder cannot be synced)."""
    try:
        sync_folder(log_dir)
    except OSError as error:
        logger.warning("The log folder could not be synced (%s)", type(error).__name__)


def _written_temp(log_dir: Path, prefix: str, body: bytes) -> Path:
    """Write the body to a new temp file in the folder, flushed to disk; return its path.

    Raises:
        OSError: The write failed (the temp file is removed).
    """
    descriptor, name = tempfile.mkstemp(prefix=prefix, suffix=WORKER_LOG_TEMP_SUFFIX, dir=log_dir)
    staged = Path(name)
    try:
        _write_all(descriptor, body)
    except OSError:
        _discard(staged)
        raise
    return staged


def _write_all(descriptor: int, body: bytes) -> None:
    with os.fdopen(descriptor, "wb") as written:
        written.write(body)
        written.flush()
        os.fsync(written.fileno())


def _publish(staged: Path, body: bytes, names: Iterable[Path]) -> Path | None:
    """Publish the temp file under the first free name, never replacing a file; return it (None: all taken).

    Raises:
        OSError: Publishing failed for another reason than a taken name.
    """
    linking = True
    for target in names:
        published = _link(staged, target) if linking else None
        if published is None:
            linking = False  # no hard links on this file system
            published = _create(staged, body, target)
        if published:
            return target
    return None


def _link(staged: Path, target: Path) -> bool | None:
    """Hard-link the temp file as `target`; False when the name is taken, None without hard links."""
    try:
        os.link(staged, target)
    except FileExistsError:
        return False
    except OSError as error:
        logger.info("Hard links are not available for the worker logs (%s)", type(error).__name__)
        return None
    return True


def _create(staged: Path, body: bytes, target: Path) -> bool:
    """Publish without a hard link and without replacing; return False when the name is taken.

    Raises:
        OSError: The rename, or the exclusive create or its write, failed (nothing is left at `target`).
    """
    if sys.platform == "win32":
        try:
            staged.rename(target)  # Windows never renames over an existing file
        except FileExistsError:
            return False
        return True
    try:
        descriptor = os.open(target, WORKER_LOG_CREATE_FLAGS, WORKER_LOG_FILE_MODE)
    except FileExistsError:
        return False
    try:
        _write_all(descriptor, body)
    except OSError:
        target.unlink(missing_ok=True)
        raise
    return True


def _log_names(log_dir: Path, run_id: str) -> Iterator[Path]:
    """Yield the log names of the run in order: `worker-<run_id>.log`, then `-2`, `-3`, ..."""
    yield worker_log_path(log_dir, run_id)
    for number in itertools.count(FIRST_EXTRA_LOG_NUMBER):
        yield log_dir / WORKER_LOG_EXTRA_NAME.format(run_id=run_id, number=number)
