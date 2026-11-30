"""The check runner's command line, exit codes and report (`scripts/check.py`).

The steps themselves are replaced by recorded outcomes; only the slowest-tests parser reads the
output of a real pytest run.
"""

import argparse
import subprocess
import sys
from pathlib import Path

import check
import check_xdist
import pytest

# Two targets standing in for the discovered ones.
PASSING = check.Target("passing", ("passing",), ("passing/src",), "passing/tests")
FAILING = check.Target("failing", ("failing",), ("failing/src",), "failing/tests")
# A passing pytest step's output with its durations report.
PYTEST_OUTPUT = """... [100%]
============================= slowest 1 durations ==============================
2.00s call     passing/tests/test_a.py::test_slow
3 passed in 2.10s
"""
# The time of a pytest step in the outcomes above.
PYTEST_S = 42.0
# Seconds the generated slow test sleeps: above the 5 ms `--durations-min` of pytest.
SLOW_TEST_SLEEP_S = 0.05
# Seconds the real pytest run may take.
PYTEST_TIMEOUT_S = 120
# The exit code of argparse for a usage error.
USAGE_ERROR = 2
# The target a split CI leg runs, and the arguments of its second shard.
DESKTOP_NAME = "desktop"
SPLIT_LEG = ("--split", "2/2", "--only", "test", DESKTOP_NAME)


def _arguments(monkeypatch: pytest.MonkeyPatch, *argv: str) -> argparse.Namespace:
    monkeypatch.setattr(sys, "argv", ["check.py", *argv])
    return check.parse_arguments()


@pytest.mark.parametrize(
    "argv",
    [
        ("--fix", "--only", "test"),
        ("--split", "1/2", "desktop"),
        ("--split", "1/2", "--only", "lint", "desktop"),
        ("--split", "1/2", "--only", "test"),
        ("--split", "1/2", "--only", "test", "desktop", "worker"),
    ],
)
def test_contradicting_options_are_refused(monkeypatch: pytest.MonkeyPatch, argv: tuple[str, ...]) -> None:
    """`--fix` needs the lint part; `--split` needs `--only test` and exactly one target."""
    with pytest.raises(SystemExit) as exited:
        _arguments(monkeypatch, *argv)
    assert exited.value.code == USAGE_ERROR


def test_split_runs_one_shard_of_one_suite(monkeypatch: pytest.MonkeyPatch) -> None:
    """`--split N/M --only test <target>` is what a split CI leg runs."""
    args = _arguments(monkeypatch, *SPLIT_LEG)
    assert (args.split, args.parts) == (check.Split(2, 2), frozenset((check.Part.TEST,)))


class RecordedOptions:
    """Stands in for `run_target`: records the options of each call; every step passes."""

    def __init__(self) -> None:
        """Start without calls."""
        self.received: list[dict[str, object]] = []

    def __call__(self, target: check.Target, **options: object) -> check.TargetOutcome:
        """Record the options and pass."""
        self.received.append(options)
        return _outcome(target, 0)


# A target whose tests run on xdist workers unless `--serial` is given.
DESKTOP = check.Target(DESKTOP_NAME, (DESKTOP_NAME,), ("desktop/src",), "desktop/tests")


@pytest.mark.parametrize(("serial", "xdist"), [((), check_xdist.PARALLEL_ARGS), (("--serial",), ())])
def test_a_split_leg_reaches_its_target(
    monkeypatch: pytest.MonkeyPatch, serial: tuple[str, ...], xdist: tuple[str, ...]
) -> None:
    """`--split` reaches `run_target` with the shard; `--serial` with it runs the shard without xdist workers."""
    recorded = RecordedOptions()
    monkeypatch.setattr(check, "discover_targets", lambda: [DESKTOP])
    monkeypatch.setattr(check, "run_target", recorded)
    monkeypatch.setattr(sys, "argv", ["check.py", *serial, *SPLIT_LEG])
    assert check.main() == 0
    assert [(options["split"], options["xdist"]) for options in recorded.received] == [(check.Split(2, 2), xdist)]


def _outcome(target: check.Target, returncode: int) -> check.TargetOutcome:
    step = check.StepOutcome(check.PYTEST_TITLE, returncode, PYTEST_OUTPUT, PYTEST_S)
    return check.TargetOutcome(target, (step,), PYTEST_S)


def _recorded(target: check.Target, **_options: object) -> check.TargetOutcome:
    """Stands in for `run_target`: the failing target's pytest step fails."""
    return _outcome(target, 1 if target is FAILING else 0)


@pytest.mark.parametrize(
    ("argv", "status"),
    [((), 1), (("passing",), 0), (("failing",), 1), (("passing", "unknown"), 2)],
)
def test_the_exit_code(monkeypatch: pytest.MonkeyPatch, argv: tuple[str, ...], status: int) -> None:
    """0 when every selected target passed, 1 when one failed, 2 for an unknown target (nothing runs)."""
    monkeypatch.setattr(check, "discover_targets", lambda: [PASSING, FAILING])
    monkeypatch.setattr(check, "run_target", _recorded)
    monkeypatch.setattr(sys, "argv", ["check.py", *argv])
    assert check.main() == status


def test_slowest_prints_and_summarises_a_passing_run(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """`--slowest`: the slowest tests under the step, and in the job summary with the step's time."""
    summary = tmp_path / "summary.md"
    monkeypatch.setenv(check.STEP_SUMMARY_VARIABLE, str(summary))
    assert check.report(_outcome(PASSING, 0), slowest=True)
    printed = capsys.readouterr().out
    written = summary.read_text(encoding="utf-8")
    assert "      2.00s call     passing/tests/test_a.py::test_slow\n" in printed
    assert written.startswith(f"### Slowest tests: passing ({sys.platform}; pytest step 42 s)\n")
    assert "2.00s call     passing/tests/test_a.py::test_slow" in written


def test_without_slowest_a_passing_run_is_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without `--slowest` a passing step prints only its line, and no summary is written."""
    monkeypatch.delenv(check.STEP_SUMMARY_VARIABLE, raising=False)
    assert check.report(_outcome(PASSING, 0), slowest=False)
    assert capsys.readouterr().out.splitlines()[1:] == [f"  - {check.PYTEST_TITLE}: ok (42.0 s)"]


def test_slowest_tests_of_a_real_pytest_run(tmp_path: Path) -> None:
    """The parser reads what the installed pytest prints for `--durations`."""
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_sample.py").write_text(
        f"import time\n\ndef test_slow():\n    time.sleep({SLOW_TEST_SLEEP_S})\n\ndef test_fast():\n    pass\n",
        encoding="utf-8",
    )
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--durations=10", "-p", "no:pytest-qt", "-p", "no:randomly", "."],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=PYTEST_TIMEOUT_S,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout
    lines = check.slowest_tests(check.StepOutcome(check.PYTEST_TITLE, 0, completed.stdout, PYTEST_S))
    # Other phases may pass the 5 ms floor too on a loaded machine; the slow call must be there.
    assert any(line.endswith(" call     test_sample.py::test_slow") for line in lines), lines
