"""Generated media trees for the discovery tests: empty files with fixed mtimes (plan m5 §3 M5.3)."""

import os
import shutil
from collections.abc import Iterable
from pathlib import Path

from filelock import FileLock

# mtime of every generated file (27 November 2026, 12:00 UTC), so golden files match on every OS.
FIXED_MTIME_NS = 1_795_780_800_000_000_000
# Suffix of the file that marks a shared tree complete.
DONE_SUFFIX = ".done"
# Suffix of the lock file of a shared tree.
LOCK_SUFFIX = ".lock"
# How long a process waits for another one to build a shared tree, in seconds (8 s serially; slower under load).
SHARED_BUILD_WAIT_S = 600


def build_tree(root: Path, files: Iterable[str]) -> None:
    """Create each `/`-separated relative path under the root as an empty file with the fixed mtime."""
    for relative in files:
        path = root.joinpath(*relative.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        os.utime(path, ns=(FIXED_MTIME_NS, FIXED_MTIME_NS))


def build_shared_tree(root: Path, files: Iterable[str]) -> Path:
    """Build the tree at `root` once for every process of a test run (pytest-xdist workers); return `root`.

    Under an OS file lock (filelock; released by the OS when its holder dies): the first holder
    finds no done mark, removes what a crashed builder left, builds the tree and marks it done; the
    others wait for the lock and find the mark. The tree is read-only for the tests that use it.
    """
    done = root.with_name(f"{root.name}{DONE_SUFFIX}")
    with FileLock(root.with_name(f"{root.name}{LOCK_SUFFIX}"), timeout=SHARED_BUILD_WAIT_S):
        if not done.exists():
            shutil.rmtree(root, ignore_errors=True)
            build_tree(root, files)
            done.touch()
    return root
