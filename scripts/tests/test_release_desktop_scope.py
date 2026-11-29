"""Which changed paths make `release-desktop.yml` build: the `scope` job and the push `paths:` list.

The `decide` step's script and its `relevant` function are read from the workflow and run with
bash: `relevant` over a table of paths, each with what a pull request and a push to `main` must do,
and the whole step in a small git repository whose last commit changes one file. The table covers
every data pattern of the PyInstaller hook and every script in `scripts/`, so a new one fails here
until it is classified. The push list is matched with GitHub's rules (patterns in order, `!`
excludes, `*` within a folder, `**` across folders), so the two lists of the workflow are checked
against the same table.
"""

import ast
import itertools
import os
import re
import shutil
import subprocess
import textwrap
from collections.abc import Sequence
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
# The workflow under test.
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release-desktop.yml"
# The PyInstaller hook whose data patterns the scope must cover.
HOOK = REPO_ROOT / "apps" / "desktop" / "packaging" / "hooks" / "hook-transcribe_ui.py"
# The repository's scripts folder.
SCRIPTS = REPO_ROOT / "scripts"
# The desktop package's source folder, as a changed path names it.
PACKAGE = "apps/desktop/src/transcribe_ui"
# Encoding of the workflow, the hook and the text bash and git read and write.
ENCODING = "utf-8"
# The first line of the `decide` step and the line that opens its script.
STEP_START = "      - id: decide"
RUN_START = "        run: |"
# Indentation of the script's lines in the workflow.
RUN_INDENT = " " * 10
# The lines that open and close `relevant` in the script.
FUNCTION_START = "relevant() {"
FUNCTION_END = "}"
# The lines that open the push trigger and its paths list.
PUSH_START = "  push:"
PATHS_START = "    paths:"
# A list entry of the push paths, and the prefix of a negated pattern.
ENTRY_PREFIX = "- "
NEGATION = "!"
# Reads paths from stdin and answers `yes` or `no` for each, after `relevant` is defined.
RELEVANT_LOOP = 'while IFS= read -r path; do if relevant "$path"; then echo yes; else echo no; fi; done\n'
# A changed path that builds nowhere (the file of the first commit in the step test).
UNRELATED = "docs/notes.md"
# Seconds a bash run may take.
BASH_TIMEOUT_S = 30
# Scripts no release build runs: their changes build nothing.
NOT_PACKAGING_SCRIPTS = frozenset(
    (
        "build_icon.py",
        "build_icon_formats.py",
        "build_qt_attributions.py",
        "catalogs.py",
        "check.py",
        "check_xdist.py",
        "screenshots.py",
        "smoke_fixtures.py",
        "smoke_worker_image.py",
    )
)


class Row(NamedTuple):
    """A changed path and whether it builds in a pull request (`scope`) and in a push to main (`paths:`)."""

    path: str
    pull_request: bool
    push: bool


# One sample path per data pattern of the hook (`DATA_INCLUDES`, `GUI_DATA_INCLUDES`).
HOOK_DATA = MappingProxyType(
    {
        # Taken by pattern, so a catalog change cannot break the bundle (`ci` checks the catalogs).
        "locale/**/*.mo": Row(f"{PACKAGE}/locale/hu/LC_MESSAGES/transcribe_ui.mo", pull_request=False, push=True),
        "state/migrations": Row(f"{PACKAGE}/state/migrations/versions/0099_new.py", pull_request=True, push=True),
        "gui/icons/*.png": Row(f"{PACKAGE}/gui/icons/transcribe-ui-16.png", pull_request=True, push=True),
    }
)
# Paths besides the hook's data and the scripts.
PATHS = (
    Row("pyproject.toml", pull_request=True, push=True),
    Row("apps/desktop/pyproject.toml", pull_request=True, push=True),
    Row("packages/contracts/pyproject.toml", pull_request=True, push=True),
    # A new member's manifest (a new member can join the bundle).
    Row("packages/newmember/pyproject.toml", pull_request=True, push=True),
    Row("uv.lock", pull_request=True, push=True),
    Row(".python-version", pull_request=True, push=True),
    Row(".github/workflows/release-desktop.yml", pull_request=True, push=True),
    Row("apps/desktop/packaging/hooks/hook-transcribe_ui.py", pull_request=True, push=True),
    Row("apps/desktop/packaging/entry_gui.py", pull_request=True, push=True),
    Row("apps/desktop/packaging/licences/packages/libX11.txt", pull_request=True, push=True),
    Row("apps/desktop/packaging/release-notes.md", pull_request=True, push=True),
    Row(f"{PACKAGE}/state/migrations/env.py", pull_request=True, push=True),
    Row(f"{PACKAGE}/cli/main.py", pull_request=True, push=True),
    Row(f"{PACKAGE}/gui/main.py", pull_request=True, push=True),
    Row(f"{PACKAGE}/media/tools.py", pull_request=True, push=True),
    Row(f"{PACKAGE}/constants.py", pull_request=True, push=True),
    Row(f"{PACKAGE}/api/info.py", pull_request=True, push=True),
    Row(f"{PACKAGE}/gui/smoke.py", pull_request=True, push=True),
    Row(f"{PACKAGE}/gui/settings/restart.py", pull_request=True, push=True),
    Row(f"{PACKAGE}/gui/icon.py", pull_request=True, push=True),
    Row(f"{PACKAGE}/state/upgrade.py", pull_request=True, push=True),
    Row("apps/desktop/tests/test_media_ffmpeg.py", pull_request=True, push=True),
    Row("apps/desktop/tests/test_batches_ffprobe.py", pull_request=True, push=True),
    Row("apps/desktop/tests/support/media.py", pull_request=True, push=True),
    Row("apps/desktop/tests/conftest.py", pull_request=True, push=True),
    Row("apps/desktop/tests/fixtures/zlib_subtitles.mkv", pull_request=True, push=True),
    # Bundled, but a change cannot break the packaging while `ci` passes.
    Row(f"{PACKAGE}/gui/app.py", pull_request=False, push=True),
    Row(f"{PACKAGE}/state/models.py", pull_request=False, push=True),
    Row(f"{PACKAGE}/locale/hu/LC_MESSAGES/transcribe_ui.po", pull_request=False, push=True),
    Row("packages/contracts/src/transcribe_contracts/classes.py", pull_request=False, push=True),
    # Not in a release.
    Row("apps/desktop/tests/test_gui_shell.py", pull_request=False, push=False),
    Row("apps/desktop/tests/support/fakes.py", pull_request=False, push=False),
    Row("apps/worker/pyproject.toml", pull_request=False, push=False),
    Row("scripts/tests/test_release_desktop.py", pull_request=False, push=False),
    Row(".github/workflows/ci.yml", pull_request=False, push=False),
    Row("README.md", pull_request=False, push=False),
    Row("docs/cli.md", pull_request=False, push=False),
    Row(UNRELATED, pull_request=False, push=False),
)


def _workflow_lines() -> list[str]:
    return WORKFLOW.read_text(encoding=ENCODING).splitlines()


def decide_script() -> str:
    """Return the `decide` step's script without its indentation, as the runner gets it."""
    lines = _workflow_lines()
    run = lines.index(RUN_START, lines.index(STEP_START))
    body: list[str] = []
    for line in itertools.islice(lines, run + 1, None):
        if line.strip() and not line.startswith(RUN_INDENT):
            break
        body.append(line)
    script = textwrap.dedent("\n".join(body))
    return f"{script}\n"


def relevant_function() -> str:
    """Return the definition of `relevant` from the `decide` step's script."""
    lines = decide_script().splitlines()
    start = lines.index(FUNCTION_START)
    end = lines.index(FUNCTION_END, start)
    function = "\n".join(itertools.islice(lines, start, end + 1))
    return f"{function}\n"


def push_patterns() -> list[str]:
    """Return the push trigger's `paths:` patterns in order, quotes removed."""
    lines = _workflow_lines()
    start = lines.index(PATHS_START, lines.index(PUSH_START))
    patterns: list[str] = []
    for line in itertools.islice(lines, start + 1, None):
        entry = line.strip()
        if entry.startswith("#"):
            continue
        if not entry.startswith(ENTRY_PREFIX):
            break
        patterns.append(entry.removeprefix(ENTRY_PREFIX).strip('"'))
    return patterns


def _glob(pattern: str) -> re.Pattern[str]:
    """Return a regular expression of a GitHub filter pattern (`**` any path, `*` within a folder)."""
    parts = re.split(r"(\*\*|\*)", pattern)
    translated = {"**": ".*", "*": "[^/]*"}
    return re.compile("".join(translated.get(part, re.escape(part)) for part in parts))


def push_builds(path: str, patterns: Sequence[str]) -> bool:
    """Return whether GitHub's push filter starts the workflow for the path: the last matching pattern decides."""
    builds = False
    for pattern in patterns:
        if _glob(pattern.removeprefix(NEGATION)).fullmatch(path):
            builds = not pattern.startswith(NEGATION)
    return builds


def _bash() -> str:
    found = shutil.which("bash")
    assert found is not None, "the scope tests need bash"
    return found


def pull_request_builds(paths: Sequence[str]) -> list[bool]:
    """Return `relevant`'s answer for each path, run with bash as the workflow defines it."""
    completed = subprocess.run(
        [_bash(), "-e", "-c", f"{relevant_function()}{RELEVANT_LOOP}"],
        input="".join(f"{path}\n" for path in paths),
        env=clean_environment(),
        capture_output=True,
        text=True,
        encoding=ENCODING,
        timeout=BASH_TIMEOUT_S,
        check=True,
    )
    return [answer == "yes" for answer in completed.stdout.splitlines()]


def hook_data_patterns() -> set[str]:
    """Return the hook's data patterns (`DATA_INCLUDES` and `GUI_DATA_INCLUDES`), read without running it."""
    patterns: set[str] = set()
    for node in ast.parse(HOOK.read_text(encoding=ENCODING)).body:
        if not isinstance(node, ast.Assign):
            continue
        names = {target.id for target in node.targets if isinstance(target, ast.Name)}
        if names & {"DATA_INCLUDES", "GUI_DATA_INCLUDES"}:
            patterns.update(ast.literal_eval(node.value))
    return patterns


def script_rows() -> list[Row]:
    """Return a row per script in `scripts/`: it builds unless it is listed as no packaging script."""
    rows: list[Row] = []
    for script in sorted(SCRIPTS.glob("*.py")):
        builds = script.name not in NOT_PACKAGING_SCRIPTS
        rows.append(Row(f"scripts/{script.name}", pull_request=builds, push=builds))
    return rows


def all_rows() -> list[Row]:
    """Return the whole table: the hook's data, the scripts and the other paths."""
    return [*HOOK_DATA.values(), *script_rows(), *PATHS]


def test_every_hook_data_pattern_has_a_row() -> None:
    """A new data pattern of the hook must get a row (and, if it can break the bundle, a `relevant` pattern)."""
    assert hook_data_patterns() == set(HOOK_DATA)


def test_the_script_exceptions_exist() -> None:
    """Every script listed as no packaging script is in `scripts/`, so the list cannot go stale."""
    names = {script.name for script in SCRIPTS.glob("*.py")}
    assert not NOT_PACKAGING_SCRIPTS - names


def test_pull_request_scope() -> None:
    """`relevant` answers each row's pull request column."""
    rows = all_rows()
    answers = pull_request_builds([row.path for row in rows])
    wrong = [row for row, builds in zip(rows, answers, strict=True) if builds != row.pull_request]
    assert not wrong


def test_push_paths() -> None:
    """GitHub's push filter answers each row's push column."""
    patterns = push_patterns()
    wrong = [row for row in all_rows() if push_builds(row.path, patterns) != row.push]
    assert not wrong


def test_push_covers_pull_request() -> None:
    """The two lists agree: a change that builds in a pull request also builds on main."""
    uncovered = [row for row in all_rows() if row.pull_request and not row.push]
    assert not uncovered


def clean_environment() -> dict[str, str]:
    """Return this process's environment without any `GIT_*` variable, and without user or system git config.

    Every subprocess of these tests runs with it. A git hook running the tests sets `GIT_DIR`,
    `GIT_INDEX_FILE` or `GIT_WORK_TREE`, which would point the temporary repository's git commands
    at the real one. Without the config files the defaults of git apply (`core.quotePath` among
    them).
    """
    environment = {name: setting for name, setting in os.environ.items() if not name.startswith("GIT_")}
    return {**environment, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def _git(repo: Path, *arguments: str) -> None:
    git = shutil.which("git")
    assert git is not None, "the scope tests need git"
    # A fixed identity; the commit is not signed.
    environment = clean_environment()
    subprocess.run(
        [git, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *arguments],
        cwd=repo,
        env=environment,
        capture_output=True,
        timeout=BASH_TIMEOUT_S,
        check=True,
    )


def _commit(repo: Path, path: str) -> None:
    changed = repo / path
    changed.parent.mkdir(parents=True, exist_ok=True)
    changed.write_text(f"{path}\n", encoding=ENCODING)
    _git(repo, "add", "--all")
    _git(repo, "commit", "--quiet", "--no-gpg-sign", "--message", path)


@pytest.mark.parametrize(
    ("event", "forced", "changed", "builds"),
    [
        # A non-ASCII name, which git quotes unless core.quotePath is off.
        ("pull_request", "false", "apps/desktop/packaging/licences/packages/Ünïcödé.txt", "true"),
        ("pull_request", "false", f"{PACKAGE}/state/upgrade.py", "true"),
        ("pull_request", "false", f"{PACKAGE}/gui/app.py", "false"),
        ("pull_request", "true", f"{PACKAGE}/gui/app.py", "true"),
        ("push", "false", f"{PACKAGE}/gui/app.py", "true"),
    ],
)
def test_the_decide_step(tmp_path: Path, event: str, forced: str, changed: str, builds: str) -> None:
    """The whole step on a repository whose HEAD changes one file against HEAD^1, as the test merge does."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "--quiet")
    _commit(repo, UNRELATED)
    _commit(repo, changed)
    output = tmp_path / "output"
    environment = {
        **clean_environment(),
        "EVENT": event,
        "FORCED": forced,
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    # The step sets no `shell:`, so the runner runs it with `bash -e` (a failing pipe stage does
    # not fail it); so does this.
    subprocess.run(
        [_bash(), "-e", "-c", decide_script()],
        cwd=repo,
        env=environment,
        capture_output=True,
        timeout=BASH_TIMEOUT_S,
        check=True,
    )
    assert output.read_text(encoding=ENCODING) == f"build={builds}\n"
