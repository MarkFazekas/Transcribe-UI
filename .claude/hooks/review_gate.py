#!/usr/bin/env python3
"""Claude Code hook: require a sub-agent code review before a turn that changed files ends.

Modes:
    start  - UserPromptSubmit: record a baseline of every repository the session has visited.
    stop   - Stop: if the repository at the session's cwd has content this turn changed and
             that change-set was not reviewed yet, ask Claude to run the `code-reviewer`
             sub-agent before finishing.

A baseline is kept per repository root (the worktree top-level), so moving the cwd between
worktrees never compares one worktree against another's HEAD. It holds HEAD and a content
digest of every uncommitted or untracked file. At `stop`, a candidate path (changed between the
baseline HEAD and HEAD, uncommitted or untracked) counts only when its content differs from
the baseline digest and from `origin/main` (a path missing both now and on `origin/main`
matches too), so a pull, a squash-merged branch or a worktree switch adds nothing already on
`origin/main`. A root without a baseline at `stop` gets one and no request, since what this
turn changed there is unknown. Known gap: a worktree created or entered during a turn and
edited in that same turn is therefore not reviewed. The counted paths and their digests form
the fingerprint that keeps one change-set from being asked about twice. State lives in a
private directory under the OS temp dir keyed by session id, so the repo is never dirtied.
Stdlib only, so it runs without the project environment. Any unexpected failure lets Claude
stop normally; with the environment variable `REVIEW_GATE_DEBUG` set (the tests set it), the
failure is raised instead.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

MAX_LISTED_PATHS = 50
# Files above this size are fingerprinted by size and mtime instead of content.
MAX_HASHED_FILE_BYTES = 5 * 1024 * 1024
UNSAFE_ID_CHARS = re.compile(r"[^A-Za-z0-9_-]")
STATE_DIR_MODE = 0o700
# Remote default branch whose content counts as already merged and reviewed.
MAIN_REF = "origin/main"
# Digest of a path that does not exist in the working tree.
MISSING_DIGEST = "<missing>"
# Object id of an existing path git cannot hash (a symlink, a folder); equals no real id.
NON_FILE_ID = "<not a file>"
# Environment variable that makes the hook raise its failures instead of swallowing them.
DEBUG_ENV = "REVIEW_GATE_DEBUG"


def _git(cwd: str, *args: str, stdin: str | None = None) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=cwd,
        input=stdin,
        capture_output=True,
        check=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return completed.stdout


class _Repo:
    """Minimal read-only view of the git worktree containing `cwd`; git runs at its root."""

    def __init__(self, cwd: str) -> None:
        self.root = Path(_git(cwd, "rev-parse", "--show-toplevel").strip())
        self.key = str(self.root)

    def head(self) -> str:
        return self._git("rev-parse", "--verify", "--quiet", "HEAD").strip()

    def dirty_paths(self) -> set[str]:
        """List uncommitted and untracked paths (relative to the root)."""
        working = self._git("diff", "--name-only", "--no-renames", "-z", "HEAD")
        untracked = self._git("ls-files", "--others", "--exclude-standard", "-z")
        names = set(working.split("\0"))
        names.update(untracked.split("\0"))
        names.discard("")
        return names

    def changed_paths(self, base_head: str) -> set[str]:
        """List paths changed since `base_head` plus uncommitted and untracked ones."""
        committed = self._git("diff", "--name-only", "--no-renames", "-z", base_head, "HEAD")
        names = self.dirty_paths()
        names.update(committed.split("\0"))
        names.discard("")
        return names

    def main_blobs(self) -> dict[str, str] | None:
        """Map every file path on `origin/main` to its object id; None without `origin/main`."""
        try:
            listing = self._git("ls-tree", "-r", "-z", "--full-tree", MAIN_REF)
        except subprocess.CalledProcessError:
            return None
        blobs: dict[str, str] = {}
        for entry in listing.split("\0"):
            meta, separator, name = entry.partition("\t")
            if separator:
                blobs[name] = meta.split()[-1]
        return blobs

    def blob_ids(self, paths: list[str]) -> list[str]:
        """Return the object id git would store for each file (filters applied).

        When git cannot hash them (e.g. a file vanished meanwhile), every file gets `NON_FILE_ID`,
        so they all count instead of the review being skipped.
        """
        if not paths:
            return []
        lines = "".join(f"{path}\n" for path in paths)
        try:
            return self._git("hash-object", "--stdin-paths", stdin=lines).split()
        except subprocess.CalledProcessError:
            return [NON_FILE_ID for _ in paths]

    def _git(self, *args: str, stdin: str | None = None) -> str:
        return _git(self.key, *args, stdin=stdin)


def _file_token(file_path: Path) -> bytes:
    """Return the file content, or its size and mtime when the file is too large to hash."""
    file_stat = file_path.stat()
    if file_stat.st_size > MAX_HASHED_FILE_BYTES:
        return f"{file_stat.st_size}:{file_stat.st_mtime_ns}".encode()
    return file_path.read_bytes()


def _digest(repo: _Repo, path: str) -> str:
    try:
        token = _file_token(repo.root / path)
    except OSError:
        return MISSING_DIGEST
    return hashlib.sha256(token).hexdigest()


def _is_hashable(repo: _Repo, path: str) -> bool:
    """Tell whether `git hash-object --stdin-paths` takes the path as is: a plain file, one line.

    A path starting with a double quote would be unquoted as a C string, so it is left out.
    """
    file_path = repo.root / path
    plain_name = "\n" not in path and not path.startswith('"')
    return plain_name and file_path.is_file() and not file_path.is_symlink()


def _non_file_id(file_path: Path) -> str | None:
    """Stand in for the object id of a path git cannot hash: None when it does not exist."""
    if file_path.exists() or file_path.is_symlink():
        return NON_FILE_ID
    return None


def _without_main_content(repo: _Repo, paths: list[str]) -> list[str]:
    """Drop the paths whose working-tree content equals their `origin/main` version."""
    blobs = repo.main_blobs()
    if blobs is None:
        return paths
    files = [path for path in paths if _is_hashable(repo, path)]
    current: dict[str, str | None] = dict(zip(files, repo.blob_ids(files), strict=True))
    for other in set(paths).difference(files):
        current[other] = _non_file_id(repo.root / other)
    return [path for path in paths if blobs.get(path) != current[path]]


def _baseline(repo: _Repo) -> dict[str, Any]:
    """Return HEAD and the digests of the uncommitted and untracked files."""
    dirty = sorted(repo.dirty_paths())
    digests = {path: _digest(repo, path) for path in dirty}
    return {"base_head": repo.head(), "digests": digests}


def _fingerprint(digests: dict[str, str]) -> str:
    digest = hashlib.sha256()
    for path, path_digest in sorted(digests.items()):
        digest.update(f"{path}\0{path_digest}\0".encode())
    return digest.hexdigest()


def _state_file(session_id: str) -> Path:
    directory = Path(tempfile.gettempdir()) / "claude-review-gate"
    directory.mkdir(mode=STATE_DIR_MODE, exist_ok=True)
    safe_id = UNSAFE_ID_CHARS.sub("_", session_id) or "default"
    return directory / f"{safe_id}.json"


def _load_roots(state_file: Path) -> dict[str, Any]:
    """Return the stored baselines keyed by repository root."""
    try:
        loaded = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    roots = loaded.get("roots") if isinstance(loaded, dict) else None
    return roots if isinstance(roots, dict) else {}


def _save_roots(state_file: Path, roots: dict[str, Any]) -> None:
    temp_file = state_file.with_suffix(".tmp")
    temp_file.write_text(json.dumps({"roots": roots}), encoding="utf-8")
    temp_file.replace(state_file)


def _review_instruction(paths: list[str]) -> str:
    shown_paths = paths[:MAX_LISTED_PATHS]
    listed = "\n".join(f"- {path}" for path in shown_paths)
    hidden_count = len(paths) - MAX_LISTED_PATHS
    more = ""
    if hidden_count > 0:
        more = f"\n(+{hidden_count} more)"
    return (
        "Files changed this turn. Before finishing, get an independent review:\n"
        "1. Use the Agent tool with subagent_type `code-reviewer`. In the prompt, list the "
        "changed files below, say what the change was meant to do, and paste `git diff` for "
        "modified tracked files (the reviewer has no shell).\n"
        "2. Address every high/medium finding (fix it, or briefly justify why not).\n"
        "3. Then give the final answer with a one-line review summary. "
        "Do not run the review again after fixing.\n\n"
        f"Changed files since the turn started:\n{listed}{more}"
    )


def _cwd(hook_input: dict[str, Any]) -> str:
    default = os.environ.get("CLAUDE_PROJECT_DIR", ".")
    return str(hook_input.get("cwd") or default)


def _refreshed(roots: dict[str, Any], repo: _Repo) -> dict[str, Any]:
    """Return new baselines for the current root and every stored one that still exists."""
    fresh = {repo.key: _baseline(repo)}
    for root in roots.keys() - {repo.key}:
        # A stored root that is no repository any more (a removed worktree) is dropped.
        with contextlib.suppress(OSError, subprocess.CalledProcessError):
            fresh[root] = _baseline(_Repo(root))
    return fresh


def _stored_baseline(roots: dict[str, Any], repo: _Repo) -> dict[str, Any]:
    """Return the stored baseline of the repository, or an empty one when there is none."""
    baseline = roots.get(repo.key)
    if isinstance(baseline, dict) and isinstance(baseline.get("base_head"), str):
        return baseline
    return {}


def _turn_digests(repo: _Repo, baseline: dict[str, Any]) -> dict[str, str]:
    """Return the digests of the paths this turn changed whose content `origin/main` lacks."""
    base_digests = baseline.get("digests")
    if not isinstance(base_digests, dict):
        base_digests = {}
    candidates = sorted(repo.changed_paths(baseline["base_head"]))
    digests = {path: _digest(repo, path) for path in candidates}
    changed: list[str] = []
    for candidate, candidate_digest in digests.items():
        if candidate_digest != base_digests.get(candidate):
            changed.append(candidate)
    if not changed:
        return {}
    return {path: digests[path] for path in _without_main_content(repo, changed)}


def _run(mode: str, hook_input: dict[str, Any]) -> str | None:
    """Update the session state and return the review instruction when one is due."""
    if mode != "start" and hook_input.get("stop_hook_active"):
        return None
    repo = _Repo(_cwd(hook_input))
    state_file = _state_file(str(hook_input.get("session_id", "")))
    roots = _load_roots(state_file)
    if mode == "start":
        _save_roots(state_file, _refreshed(roots, repo))
        return None

    baseline = _stored_baseline(roots, repo)
    if not baseline:
        roots[repo.key] = _baseline(repo)
        _save_roots(state_file, roots)
        return None
    digests = _turn_digests(repo, baseline)
    fingerprint = _fingerprint(digests)
    if not digests or fingerprint == baseline.get("reviewed"):
        return None
    baseline["reviewed"] = fingerprint
    _save_roots(state_file, roots)
    return _review_instruction(list(digests))


def _read_hook_input() -> dict[str, Any]:
    hook_input = json.load(sys.stdin)
    return hook_input if isinstance(hook_input, dict) else {}


def main() -> int:
    """Run the hook in the mode given as the first CLI argument; never fail the session."""
    mode = "stop"
    if len(sys.argv) > 1:
        mode = sys.argv[1]
    try:
        instruction = _run(mode, _read_hook_input())
    except (OSError, ValueError, subprocess.CalledProcessError):
        if os.environ.get(DEBUG_ENV):
            raise
        return 0
    if instruction:
        context = {"hookEventName": "Stop", "additionalContext": instruction}
        print(json.dumps({"hookSpecificOutput": context}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
