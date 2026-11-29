"""Run lint, typecheck and tests for every workspace member in parallel.

Usage (from anywhere in the repo):
`uv run scripts/check.py [--fix] [--only {lint,test}] [--slowest] [--serial] [--split N/M] [target ...]`

Targets (the repo tooling and each workspace member) run at the same time; the steps of one
target run one after the other, and each target's output is printed as one block when it
finishes, with each step's time. A failed step prints its output. `--fix` formats and applies
safe ruff fixes first. `--only lint` runs ruff, flake8, mypy and the catalog check, `--only
test` only pytest (default: both). The desktop and worker tests run on pytest-xdist workers;
when one call runs both, each gets at most half of the CPUs; `--serial` runs them without workers.
pytest reports the slowest tests; a failed run shows them in its output, and `--slowest` prints
them for a passing run too and, in GitHub Actions, appends them to the job summary. `--split
N/M` runs only shard N of M of each selected suite (pytest-split, by the durations file in the
suite's folder). Exit code 1 if any step failed.
"""

import argparse
import io
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from pathlib import Path

from check_xdist import PARALLEL_ARGS, PARALLEL_TARGETS, xdist_args

REPO_ROOT = Path(__file__).resolve().parent.parent
MEMBER_PARENTS = ("packages", "apps")
TOOLING_PATHS = (".claude/hooks", "scripts")
# Tests of the repo tooling (the build and smoke scripts' pure parts).
TOOLING_TESTS = "scripts/tests"
# Folder of a member with files that are no package but are typed too (the desktop's PyInstaller hooks).
EXTRA_TYPED_FOLDER = "packaging"
# Targets whose tests use Qt (pytest-qt is disabled for the others).
QT_TARGETS = frozenset(("desktop",))
# pytest-split's durations file, in a target's test folder (docs/ai/tooling.md has the refresh).
DURATIONS_FILE = ".test_durations"
# Targets with translation catalogs, checked by `scripts/catalogs.py check`.
CATALOG_TARGETS = frozenset(("desktop",))
# The catalog check (current files, complete Hungarian texts).
CATALOG_CHECK = str(REPO_ROOT / "scripts" / "catalogs.py")
# Targets whose lint part also runs actionlint on the workflows (`.github/workflows`).
ACTIONLINT_TARGETS = frozenset(("tooling",))
# actionlint and the shellcheck it runs on `run:` scripts, installed next to this interpreter by
# the `lint-ci` group (`actionlint-py`, `shellcheck-py`).
ACTIONLINT = str(Path(sys.executable).with_name("actionlint"))
SHELLCHECK = str(Path(sys.executable).with_name("shellcheck"))
# Targets with `sys.platform` branches: mypy checks only the branch of the platform it checks for.
PLATFORM_TARGETS = frozenset(("desktop", "tooling"))
# `sys.platform` values mypy checks those targets for (the desktop app ships on all three).
MYPY_PLATFORMS = ("linux", "win32", "darwin")
# How many of the slowest test phases pytest reports.
SLOWEST_TESTS = 10
# Title of the pytest step, whose slowest tests `--slowest` reports.
PYTEST_TITLE = "pytest"
# The durations report of pytest: its separator line, then one line per test phase
# (duration, phase, test id); the hidden-durations note or the summary line ends it.
DURATIONS_REPORT = re.compile(r"^=+ slowest \d+ durations =+\n((?:[\d.]+s +[a-z]+ +\S.*\n?)*)", re.MULTILINE)
# Environment variable naming the job summary file of a GitHub Actions step.
STEP_SUMMARY_VARIABLE = "GITHUB_STEP_SUMMARY"
# Indent of the slowest tests under their step's line.
SLOWEST_INDENT = "      "
# `--split N/M`: ASCII digits only (`str.isdigit` also accepts "²", which `int` refuses).
SPLIT_TEXT = re.compile(r"([0-9]+)/([0-9]+)")


@dataclass(frozen=True)
class Split:
    """One shard of a test suite (pytest-split's `--group` of `--splits`)."""

    group: int
    splits: int

    @classmethod
    def parse(cls, text: str) -> "Split":
        """Parse `N/M` (shard N of M, 1 <= N <= M) for `--split`."""
        match = SPLIT_TEXT.fullmatch(text)
        if match is not None:
            group, splits = map(int, match.groups())
            shard = cls(group, splits)
            if 1 <= shard.group <= shard.splits:
                return shard
        message = f"expected N/M with 1 <= N <= M, got {text!r}"
        raise argparse.ArgumentTypeError(message)

    def pytest_args(self, tests: str) -> tuple[str, ...]:
        """Return pytest-split's options for this shard of the suite in `tests`."""
        shard = ("--splits", str(self.splits), "--group", str(self.group))
        return (*shard, "--durations-path", f"{tests}/{DURATIONS_FILE}")


class Part(StrEnum):
    """A part of a target's steps, selectable with `--only`."""

    LINT = "lint"
    TEST = "test"


@dataclass(frozen=True)
class Target:
    """A group of paths checked together."""

    name: str
    lint_paths: tuple[str, ...]
    type_paths: tuple[str, ...]
    test_path: str | None


@dataclass(frozen=True)
class Step:
    """One tool run of a target."""

    title: str
    argv: tuple[str, ...]


@dataclass(frozen=True)
class StepOutcome:
    """Outcome of one step."""

    title: str
    returncode: int
    output: str
    elapsed_s: float


@dataclass(frozen=True)
class TargetOutcome:
    """Outcome of every step of one target."""

    target: Target
    steps: tuple[StepOutcome, ...]
    elapsed_s: float


def discover_targets() -> list[Target]:
    """Return the repo tooling plus every workspace member."""
    member_parents = [REPO_ROOT / parent for parent in MEMBER_PARENTS]
    manifests = sorted(path for folder in member_parents for path in folder.glob("*/pyproject.toml"))
    members = [_member_target(manifest.parent) for manifest in manifests]
    return [Target("tooling", TOOLING_PATHS, TOOLING_PATHS, TOOLING_TESTS), *members]


def _member_target(member_dir: Path) -> Target:
    relative = member_dir.relative_to(REPO_ROOT).as_posix()
    tests = f"{relative}/tests"
    typed = [f"{relative}/src"]
    if (member_dir / EXTRA_TYPED_FOLDER).is_dir():
        typed.append(f"{relative}/{EXTRA_TYPED_FOLDER}")
    if (REPO_ROOT / tests).is_dir():
        return Target(member_dir.name, (relative,), (*typed, tests), tests)
    return Target(member_dir.name, (relative,), tuple(typed), None)


def _tool(title: str, module: str, *args: str) -> Step:
    return Step(title, (sys.executable, "-m", module, *args))


def build_steps(
    target: Target,
    *,
    fix: bool,
    parts: frozenset[Part],
    split: Split | None = None,
    xdist: tuple[str, ...] = PARALLEL_ARGS,
) -> list[Step]:
    """Return the steps of one target's selected parts, in order.

    `split` runs one shard of the tests; `xdist` are the workers of a parallel target's tests.
    """
    steps = lint_steps(target, fix=fix) if Part.LINT in parts else []
    tests = target.test_path
    if Part.TEST in parts and tests is not None:
        # pytest-qt imports QtGui/QtWidgets when pytest starts; only the GUI's target has the
        # system libraries Qt loads (CI installs them for the desktop leg only).
        plugins = () if target.name in QT_TARGETS else ("-p", "no:pytest-qt")
        durations = f"--durations={SLOWEST_TESTS}"
        parallel = xdist if target.name in PARALLEL_TARGETS else ()
        shard = () if split is None else split.pytest_args(tests)
        pytest_args = ("-q", durations, *parallel, *plugins, *shard, tests)
        steps.append(_tool(PYTEST_TITLE, "pytest", *pytest_args))
    return steps


def lint_steps(target: Target, *, fix: bool) -> list[Step]:
    """Return the format, lint, typecheck and catalog steps of one target, in order."""
    lint = target.lint_paths
    steps = []
    if fix:
        steps.append(_tool("ruff format", "ruff", "format", *lint))
        steps.append(_tool("ruff fix", "ruff", "check", "--fix", *lint))
    steps.extend(
        (
            _tool("ruff format --check", "ruff", "format", "--check", *lint),
            _tool("ruff check", "ruff", "check", *lint),
            _tool("flake8", "flake8", *lint),
            *mypy_steps(target),
        ),
    )
    if target.name in CATALOG_TARGETS:
        steps.append(Step("catalogs", (sys.executable, CATALOG_CHECK, "check")))
    if target.name in ACTIONLINT_TARGETS:
        steps.append(Step("actionlint", (ACTIONLINT, "-shellcheck", SHELLCHECK)))
    return steps


def mypy_steps(target: Target) -> list[Step]:
    """Return the mypy runs of one target: one per platform if its code branches on it."""
    # Separate mypy cache per target and platform: the targets run in parallel, and a cache
    # written for another platform would be invalidated.
    cache = f".mypy_cache/{target.name}"
    if target.name not in PLATFORM_TARGETS:
        return [_tool("mypy", "mypy", "--cache-dir", cache, *target.type_paths)]
    return [
        _tool(
            f"mypy ({platform})",
            "mypy",
            "--platform",
            platform,
            "--cache-dir",
            f"{cache}-{platform}",
            *target.type_paths,
        )
        for platform in MYPY_PLATFORMS
    ]


def run_target(
    target: Target,
    *,
    fix: bool,
    parts: frozenset[Part],
    split: Split | None,
    xdist: tuple[str, ...],
) -> TargetOutcome:
    """Run every selected step of a target, in order, and collect the outcomes."""
    started = time.monotonic()
    steps = build_steps(target, fix=fix, parts=parts, split=split, xdist=xdist)
    outcomes = tuple(_run_step(step) for step in steps)
    return TargetOutcome(target, outcomes, time.monotonic() - started)


def _run_step(step: Step) -> StepOutcome:
    started = time.monotonic()
    try:
        completed = subprocess.run(
            step.argv,
            cwd=REPO_ROOT,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as error:
        message = f"could not run {step.title}: {error}"
        return StepOutcome(step.title, -1, message, time.monotonic() - started)
    output = f"{completed.stdout}{completed.stderr}"
    return StepOutcome(step.title, completed.returncode, output, time.monotonic() - started)


def slowest_tests(step: StepOutcome) -> list[str]:
    """Return the lines of the durations report in a pytest step's output (empty if none)."""
    if step.title != PYTEST_TITLE:
        return []
    found = DURATIONS_REPORT.search(step.output)
    return found.group(1).splitlines() if found else []


def report(outcome: TargetOutcome, *, slowest: bool) -> bool:
    """Print one target's block; return True if every step passed.

    With `slowest`, a passing pytest step's slowest tests are printed too and appended to the
    GitHub Actions job summary when there is one.
    """
    passed = all(step.returncode == 0 for step in outcome.steps)
    status = "ok" if passed else "FAILED"
    name = outcome.target.name
    sys.stdout.write(f"=== {name}: {status} ({outcome.elapsed_s:.1f} s)\n")
    for step in outcome.steps:
        sys.stdout.write(_step_block(step, slowest=slowest))
        if slowest:
            _write_step_summary(name, step)
    sys.stdout.flush()
    return passed


def _step_block(step: StepOutcome, *, slowest: bool) -> str:
    mark = "ok" if step.returncode == 0 else f"exit {step.returncode}"
    block = f"  - {step.title}: {mark} ({step.elapsed_s:.1f} s)\n"
    if step.returncode:
        return f"{block}{step.output.rstrip()}\n"
    if not slowest:
        return block
    durations = (f"{SLOWEST_INDENT}{line}\n" for line in slowest_tests(step))
    return "".join((block, *durations))


def _write_step_summary(name: str, step: StepOutcome) -> None:
    """Append a pytest step's slowest tests and its time (which shows a shard's balance) to the job summary."""
    summary_file = os.environ.get(STEP_SUMMARY_VARIABLE)
    durations = slowest_tests(step)
    if not summary_file or not durations:
        return
    listing = "\n".join(durations)
    heading = f"### Slowest tests: {name} ({sys.platform}; pytest step {step.elapsed_s:.0f} s)"
    with Path(summary_file).open("a", encoding="utf-8") as stream:
        stream.write(f"{heading}\n\n```text\n{listing}\n```\n\n")


def parse_arguments() -> argparse.Namespace:
    """Parse the command line; `parts` holds the selected parts."""
    parser = argparse.ArgumentParser(description="Run lint, typecheck and tests in parallel.")
    parser.add_argument("--fix", action="store_true", help="format and apply safe ruff fixes first")
    parser.add_argument("--only", type=Part, choices=tuple(Part), help="run only this part (default: both)")
    parser.add_argument(
        "--slowest",
        action="store_true",
        help="print the slowest tests of a passing run too (and add them to the GitHub job summary)",
    )
    parser.add_argument(
        "--split",
        type=Split.parse,
        metavar="N/M",
        help="run only shard N of M of each selected test suite (pytest-split, by recorded durations)",
    )
    parser.add_argument(
        "--serial",
        action="store_true",
        help="run the desktop and worker tests without pytest-xdist workers (slower; one process to debug)",
    )
    parser.add_argument("targets", nargs="*", help="limit to these targets (default: all)")
    args = parser.parse_args()
    if args.only is None:
        args.parts = frozenset(Part)
    elif args.fix and args.only == Part.TEST:
        parser.error("--fix applies to the lint part; it cannot be combined with --only test")
    else:
        args.parts = frozenset((args.only,))
    targets: list[str] = args.targets
    one_suite = args.only == Part.TEST and len(targets) == 1
    if args.split is not None and not one_suite:
        parser.error("--split runs one shard of one suite: it needs --only test and exactly one target")
    return args


def main() -> int:
    """Parse arguments, run the targets in parallel and report."""
    args = parse_arguments()
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    discovered = discover_targets()
    selected = set(args.targets)
    unknown = selected - {target.name for target in discovered}
    if unknown:
        sys.stderr.write(f"unknown targets: {', '.join(sorted(unknown))}\n")
        return 2
    targets = [target for target in discovered if target.name in selected or not selected]
    run = partial(
        run_target,
        fix=args.fix,
        parts=args.parts,
        split=args.split,
        xdist=xdist_args([target.name for target in targets], serial=args.serial),
    )
    show = partial(report, slowest=args.slowest)
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        futures = [pool.submit(run, target) for target in targets]
        passed = [show(future.result()) for future in as_completed(futures)]
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(main())
