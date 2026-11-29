"""The check runner: the steps of `--only lint` / `--only test`, the xdist workers, `--split` and the slowest-tests report."""

import argparse
import sys

import pytest
from check import (
    MYPY_PLATFORMS,
    PYTEST_TITLE,
    SLOWEST_TESTS,
    Part,
    Split,
    StepOutcome,
    Target,
    build_steps,
    discover_targets,
    slowest_tests,
)
from check_xdist import PARALLEL_ARGS, xdist_args

# A target with sources, tests and `sys.platform` branches.
DESKTOP = Target("desktop", ("apps/desktop",), ("apps/desktop/src",), "apps/desktop/tests")
# A target without platform branches.
WORKER = Target("worker", ("apps/worker",), ("apps/worker/src",), "apps/worker/tests")
# The end of a passing pytest run with `--durations=2`.
PYTEST_OUTPUT = """........ [100%]
============================= slowest 2 durations ==============================
3.10s call     apps/desktop/tests/test_a.py::test_slow
0.50s setup    apps/desktop/tests/test_b.py::test_fixture

(5 durations < 0.005s hidden.  Use -vv to show these durations.)
8 passed in 3.71s
"""
# What pytest prints after the durations when it hides some (absent when it hides none).
HIDDEN_NOTE = "\n(5 durations < 0.005s hidden.  Use -vv to show these durations.)\n"
# Run time of a step (not looked at by the report under test).
ELAPSED_S = 1.0
# The test part only.
TEST_ONLY = frozenset((Part.TEST,))
# Processors of the machine in the worker-share test.
PROCESSORS = 8


def test_only_lint_and_only_test_split_the_steps() -> None:
    """`--only lint` has every step but pytest, `--only test` only pytest; together the default."""
    lint = [step.title for step in build_steps(DESKTOP, fix=False, parts=frozenset((Part.LINT,)))]
    test = [step.title for step in build_steps(DESKTOP, fix=False, parts=frozenset((Part.TEST,)))]
    both = [step.title for step in build_steps(DESKTOP, fix=False, parts=frozenset(Part))]

    assert PYTEST_TITLE not in lint
    assert "catalogs" in lint
    assert test == [PYTEST_TITLE]
    assert both == [*lint, *test]


def _pytest_argv(name: str, xdist: tuple[str, ...] = PARALLEL_ARGS) -> tuple[str, ...]:
    """Return the pytest step's command line of the repo's target `name`."""
    target = next(found for found in discover_targets() if found.name == name)
    return build_steps(target, fix=False, parts=TEST_ONLY, xdist=xdist)[0].argv


def test_only_the_long_suites_run_on_xdist_workers() -> None:
    """The desktop and worker tests run on pytest-xdist workers; the short contracts and tooling suites run serially."""
    pytest_module = (sys.executable, "-m", "pytest", "-q", f"--durations={SLOWEST_TESTS}")
    no_qt = ("-p", "no:pytest-qt")

    assert _pytest_argv("desktop") == (*pytest_module, *PARALLEL_ARGS, "apps/desktop/tests")
    assert _pytest_argv("worker") == (*pytest_module, *PARALLEL_ARGS, *no_qt, "apps/worker/tests")
    assert _pytest_argv("contracts") == (*pytest_module, *no_qt, "packages/contracts/tests")
    assert _pytest_argv("tooling") == (*pytest_module, *no_qt, "scripts/tests")
    assert _pytest_argv("desktop", xdist=()) == (*pytest_module, "apps/desktop/tests")


def test_parallel_suites_share_the_processors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Desktop and worker tests run at the same time get half of the processors each; one alone gets them all."""
    monkeypatch.setattr("os.process_cpu_count", lambda: PROCESSORS)
    everything = [target.name for target in discover_targets()]

    assert xdist_args(everything, serial=False) == (*PARALLEL_ARGS, "--maxprocesses", str(PROCESSORS // 2))
    assert xdist_args(["desktop", "contracts", "tooling"], serial=False) == PARALLEL_ARGS
    assert not xdist_args(everything, serial=True)


def test_split_runs_one_shard_by_the_durations_file() -> None:
    """`--split 2/3` passes pytest-split's group, splits and the durations file in the test folder."""
    whole = build_steps(DESKTOP, fix=False, parts=TEST_ONLY)[0].argv
    shard = build_steps(DESKTOP, fix=False, parts=TEST_ONLY, split=Split.parse("2/3"))[0].argv

    assert "--splits" not in whole
    assert shard[-1] == whole[-1] == "apps/desktop/tests"
    assert " --splits 3 --group 2 --durations-path apps/desktop/tests/.test_durations " in " ".join(shard)


@pytest.mark.parametrize("text", ["2", "0/2", "3/2", "a/2", "1/", "-1/2", "²/2", "1/²"])
def test_split_must_be_a_shard_of_its_splits(text: str) -> None:
    """Only `N/M` with 1 <= N <= M is a shard."""
    with pytest.raises(argparse.ArgumentTypeError, match="expected N/M"):
        Split.parse(text)


def test_split_parses_group_and_splits() -> None:
    """`1/2` is the first of two shards."""
    assert Split.parse("1/2") == Split(1, 2)


def test_mypy_platforms_only_where_code_branches() -> None:
    """A target with `sys.platform` branches gets one mypy run per platform, each with its cache."""
    desktop = [step for step in build_steps(DESKTOP, fix=False, parts=frozenset((Part.LINT,))) if "mypy" in step.title]
    worker = [step.title for step in build_steps(WORKER, fix=False, parts=frozenset((Part.LINT,)))]

    assert [step.argv[step.argv.index("--platform") + 1] for step in desktop] == list(MYPY_PLATFORMS)
    assert len({step.argv[step.argv.index("--cache-dir") + 1] for step in desktop}) == len(MYPY_PLATFORMS)
    assert worker.count("mypy") == 1


def test_slowest_tests_are_read_from_the_pytest_output() -> None:
    """Only the duration lines of a pytest step are reported; none without a durations report."""
    passed = StepOutcome(PYTEST_TITLE, 0, PYTEST_OUTPUT, ELAPSED_S)
    other = StepOutcome("flake8", 0, PYTEST_OUTPUT, ELAPSED_S)

    assert slowest_tests(passed) == [
        "3.10s call     apps/desktop/tests/test_a.py::test_slow",
        "0.50s setup    apps/desktop/tests/test_b.py::test_fixture",
    ]
    assert not slowest_tests(other)
    assert slowest_tests(StepOutcome(PYTEST_TITLE, 0, PYTEST_OUTPUT.replace(HIDDEN_NOTE, ""), ELAPSED_S)) == [
        "3.10s call     apps/desktop/tests/test_a.py::test_slow",
        "0.50s setup    apps/desktop/tests/test_b.py::test_fixture",
    ]
    assert not slowest_tests(StepOutcome(PYTEST_TITLE, 0, "8 passed in 0.10s\n", ELAPSED_S))
