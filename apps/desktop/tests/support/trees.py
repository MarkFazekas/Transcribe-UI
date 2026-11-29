"""Generated media trees for the discovery tests: empty files with fixed mtimes (plan m5 §3 M5.3)."""

import os
import time
from collections.abc import Iterable
from pathlib import Path

# mtime of every generated file (27 November 2026, 12:00 UTC), so golden files match on every OS.
FIXED_MTIME_NS = 1_795_780_800_000_000_000
# Suffix of the file that marks a shared tree complete.
DONE_SUFFIX = ".done"
# How long a process waits for another one to build a shared tree, in seconds (8 s serially; slower under load).
SHARED_BUILD_WAIT_S = 600
# How often a waiting process looks for the done mark, in seconds.
SHARED_POLL_S = 0.1


def build_tree(root: Path, files: Iterable[str]) -> None:
    """Create each `/`-separated relative path under the root as an empty file with the fixed mtime."""
    for relative in files:
        path = root.joinpath(*relative.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        os.utime(path, ns=(FIXED_MTIME_NS, FIXED_MTIME_NS))


def build_shared_tree(root: Path, files: Iterable[str]) -> Path:
    """Build the tree at `root` once for every process of a test run (pytest-xdist workers); return `root`.

    The process that creates `root` (an atomic claim) builds the tree and then marks it done; the
    others wait for the mark. The tree is read-only for the tests that use it.
    """
    done = root.with_name(f"{root.name}{DONE_SUFFIX}")
    try:
        root.mkdir(parents=True)
    except FileExistsError:
        deadline = time.monotonic() + SHARED_BUILD_WAIT_S
        while not done.exists():
            assert time.monotonic() < deadline, f"{root} was not built within {SHARED_BUILD_WAIT_S} s"
            time.sleep(SHARED_POLL_S)
        return root
    build_tree(root, files)
    done.touch()
    return root
