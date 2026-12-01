"""The Stop hook's review requests (`.claude/hooks/review_gate.py`) on real git repositories.

Each test clones a bare "origin", runs the hook as Claude Code does (JSON on stdin, the mode
as argument) and reads the review request from its output. A squash merge is simulated by
committing the branch's content on `main` again.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

# The hook under test, run as a script like Claude Code runs it.
HOOK = Path(__file__).resolve().parents[2] / ".claude" / "hooks" / "review_gate.py"
# Seconds one hook or git run may take.
RUN_TIMEOUT_S = 30
# The session the hook keys its state by.
SESSION_ID = "test-session"
# The file every test repository starts with.
KEPT = "kept.py"
# The end of a request listing only the given file.
LISTED_ONLY = "Changed files since the turn started:\n- {}"


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate git from the user's config (no signing) and the hook's state from other runs."""
    for name in os.environ:
        if name.startswith("GIT_"):
            monkeypatch.delenv(name)
    git_config = tmp_path / "gitconfig"
    git_config.write_text(
        "[user]\n\tname = Test\n\temail = test@example.com\n[commit]\n\tgpgsign = false\n",
        encoding="utf-8",
    )
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(git_config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("TMPDIR", str(state_dir))
    # The hook raises its failures, so a missing request is never a swallowed error.
    monkeypatch.setenv("REVIEW_GATE_DEBUG", "1")


def _git(cwd: Path, *args: str) -> str:
    git = shutil.which("git")
    assert git is not None, "the hook tests need git"
    completed = subprocess.run(
        [git, *args],
        cwd=cwd,
        capture_output=True,
        check=True,
        text=True,
        timeout=RUN_TIMEOUT_S,
    )
    return completed.stdout


def _write(file_path: Path, text: str) -> None:
    file_path.write_text(text, encoding="utf-8")


def _commit(repo: Path, message: str, files: dict[str, str | None]) -> None:
    """Write (or, for None, delete) the files and commit them."""
    for name, text in files.items():
        if text is None:
            _git(repo, "rm", name)
        else:
            _write(repo / name, text)
            _git(repo, "add", name)
    _git(repo, "commit", "-m", message)


def _hook(mode: str, cwd: Path, *, stop_hook_active: bool = False) -> str | None:
    """Run the hook and return the review request it made, if any."""
    hook_input = {"session_id": SESSION_ID, "cwd": str(cwd), "stop_hook_active": stop_hook_active}
    completed = subprocess.run(
        [sys.executable, str(HOOK), mode],
        input=json.dumps(hook_input),
        capture_output=True,
        check=True,
        text=True,
        timeout=RUN_TIMEOUT_S,
    )
    if not completed.stdout.strip():
        return None
    return str(json.loads(completed.stdout)["hookSpecificOutput"]["additionalContext"])


def _start(cwd: Path) -> None:
    assert _hook("start", cwd) is None


def _stop(cwd: Path, *, stop_hook_active: bool = False) -> str | None:
    return _hook("stop", cwd, stop_hook_active=stop_hook_active)


def _asked(cwd: Path) -> str:
    """Stop, which must make a review request, and return it."""
    request = _stop(cwd)
    assert request is not None
    return request


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    """A clone of a bare origin whose `main` holds `kept.py` and `gone.py`."""
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", "--initial-branch=main", str(origin))
    work = tmp_path / "work"
    _git(tmp_path, "clone", str(origin), str(work))
    _commit(work, "initial", {KEPT: "kept\n", "gone.py": "gone\n"})
    _git(work, "push", "origin", "main")
    return work


def _squash_merged_branch(clone: Path) -> None:
    """Make branch `feature` and land the same content on `origin/main` as a squash merge."""
    _git(clone, "switch", "-c", "feature")
    _commit(clone, "feature", {"feature.py": "feature\n", "gone.py": None})
    _git(clone, "switch", "main")
    landed = clone.parent / "landed"
    _git(clone, "worktree", "add", "--detach", str(landed), "main")
    _commit(landed, "feature (#1)", {"feature.py": "feature\n", "gone.py": None})
    _git(landed, "push", "origin", "HEAD:main")
    _git(clone, "worktree", "remove", str(landed))
    _git(clone, "fetch", "origin")


def test_squash_merged_content_is_not_asked(clone: Path) -> None:
    """Checking out a squash-merged branch lists only what `origin/main` does not have."""
    _squash_merged_branch(clone)
    _start(clone)
    _git(clone, "switch", "feature")
    assert _stop(clone) is None

    _write(clone / "new.py", "new\n")
    request = _asked(clone)
    assert request.endswith(LISTED_ONLY.format("new.py"))
    assert _stop(clone) is None, "the same change-set is asked once"


def test_each_worktree_has_its_own_baseline(clone: Path, tmp_path: Path) -> None:
    """A worktree first seen at `stop` gets a baseline instead of a request."""
    worktree = tmp_path / "worktree"
    _git(clone, "worktree", "add", "-b", "feature", str(worktree))
    _commit(worktree, "feature", {"feature.py": "feature\n"})
    _start(clone)
    assert _stop(worktree) is None
    assert _stop(clone) is None

    _start(clone)
    _write(worktree / KEPT, "changed\n")
    request = _asked(worktree)
    assert request.endswith(LISTED_ONLY.format(KEPT))
    assert _stop(clone) is None


def test_a_committed_change_is_asked_once(clone: Path) -> None:
    """A change committed this turn is asked about once; the stop after the review is not."""
    _start(clone)
    _commit(clone, "change", {KEPT: "changed\n"})
    assert _stop(clone, stop_hook_active=True) is None
    request = _asked(clone)
    assert request.endswith(LISTED_ONLY.format(KEPT))
    assert _stop(clone) is None


def test_a_rename_lists_the_deleted_path_too(clone: Path) -> None:
    """The old path of a rename is deleted while `origin/main` still has it, so it counts."""
    _start(clone)
    _git(clone, "mv", KEPT, "moved.py")
    request = _asked(clone)
    assert request.endswith("\n- kept.py\n- moved.py")


def test_a_repository_without_origin_is_asked(tmp_path: Path) -> None:
    """Without `origin/main` every change of the turn counts."""
    repo = tmp_path / "local"
    _git(tmp_path, "init", "--initial-branch=main", str(repo))
    _commit(repo, "initial", {KEPT: "kept\n"})
    _start(repo)
    _write(repo / KEPT, "changed\n")
    request = _asked(repo)
    assert request.endswith(LISTED_ONLY.format(KEPT))


def test_unusual_paths_are_listed_as_they_are(clone: Path) -> None:
    """A space, non-ASCII letters or a leading double quote (git would unquote it) are kept."""
    names = sorted(("új fájl.py", '"quoted.py'))
    _start(clone)
    for name in names:
        _write(clone / name, "new\n")
    request = _asked(clone)
    assert request.endswith("".join(f"\n- {name}" for name in names))
