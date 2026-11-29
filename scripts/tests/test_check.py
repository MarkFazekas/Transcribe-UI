"""The check runner: the steps of `--only lint` / `--only test` and the slowest-tests report."""

from check import (
    MYPY_PLATFORMS,
    PARALLEL_ARGS,
    PYTEST_TITLE,
    Part,
    StepOutcome,
    Target,
    build_steps,
    slowest_tests,
)

# A target with sources, tests and `sys.platform` branches.
DESKTOP = Target("desktop", ("apps/desktop",), ("apps/desktop/src",), "apps/desktop/tests")
# A target without platform branches.
WORKER = Target("worker", ("apps/worker",), ("apps/worker/src",), "apps/worker/tests")
# A target whose tests run serially.
CONTRACTS = Target("contracts", ("packages/contracts",), ("packages/contracts/src",), "packages/contracts/tests")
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


def test_only_lint_and_only_test_split_the_steps() -> None:
    """`--only lint` has every step but pytest, `--only test` only pytest; together the default."""
    lint = [step.title for step in build_steps(DESKTOP, fix=False, parts=frozenset((Part.LINT,)))]
    test = [step.title for step in build_steps(DESKTOP, fix=False, parts=frozenset((Part.TEST,)))]
    both = [step.title for step in build_steps(DESKTOP, fix=False, parts=frozenset(Part))]

    assert PYTEST_TITLE not in lint
    assert "catalogs" in lint
    assert test == [PYTEST_TITLE]
    assert both == [*lint, *test]


def test_only_the_long_suites_run_on_xdist_workers() -> None:
    """The desktop and worker tests run on pytest-xdist workers; the short contracts suite runs serially."""
    test_only = frozenset((Part.TEST,))
    commands = [
        " ".join(build_steps(target, fix=False, parts=test_only)[0].argv) for target in (DESKTOP, WORKER, CONTRACTS)
    ]

    assert [" ".join(PARALLEL_ARGS) in command for command in commands] == [True, True, False]
    assert all("--durations=10" in command for command in commands)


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
