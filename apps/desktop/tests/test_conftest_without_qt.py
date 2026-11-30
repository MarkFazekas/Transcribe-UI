"""The desktop tests' `conftest.py` and the release's test modules load without Qt (plan m8 M8.12).

The release workflow runs the media tests on the built ffmpeg with `-p no:pytest-qt` on a runner
without Qt's system libraries (`release-desktop.yml`, "Desktop media tests on the built ffmpeg"),
so `conftest.py`, those test modules and the support modules they import must not import
PySide6, shiboken6 or pytest-qt: a GUI fixture belongs in a GUI test module
(`support/step_window.py`). The test modules are read from the workflow's `-p no:pytest-qt`
command lines, so a module added there is checked too.
"""

import re
import subprocess
import sys
from pathlib import Path

# The desktop tests' folder, whose `conftest.py` is imported.
TESTS_DIR = Path(__file__).resolve().parent
# Seconds the import may take.
SUBPROCESS_TIMEOUT_S = 120
# The modules a Qt-free import must not reach: blocked, so reaching one fails the import.
BLOCKED = ("PySide6", "shiboken6", "pytestqt")
# The release workflow, whose media test step runs desktop test modules without Qt.
RELEASE_WORKFLOW = TESTS_DIR.parents[2] / ".github" / "workflows" / "release-desktop.yml"
# What marks a pytest command line of the workflow that runs without Qt.
WITHOUT_QT = "pytest -p no:pytest-qt"
# A desktop test module such a command line names.
DESKTOP_TEST_MODULE = re.compile(r"apps/desktop/tests/(test_\w+)\.py")


def release_modules() -> list[str]:
    """Return what the workflow's Qt-free pytest runs import: `conftest` and the test modules they name."""
    lines = RELEASE_WORKFLOW.read_text(encoding="utf-8").splitlines()
    commands = [line for line in lines if WITHOUT_QT in line]
    named = [module for command in commands for module in DESKTOP_TEST_MODULE.findall(command)]
    assert named, "the release workflow runs no desktop test module without Qt"
    return ["conftest", *named]


def test_the_release_tests_import_no_qt() -> None:
    """With PySide6, shiboken6 and pytest-qt blocked, `conftest.py` and the release's test modules still import."""
    lines = [
        "import sys",
        f"sys.path.insert(0, {str(TESTS_DIR)!r})",
        *(f"sys.modules[{name!r}] = None" for name in BLOCKED),
        *(f"import {module}" for module in release_modules()),
    ]
    completed = subprocess.run(  # noqa: S603 -- the test interpreter on a fixed script
        [sys.executable, "-c", "\n".join(lines)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=SUBPROCESS_TIMEOUT_S,
        check=False,
        cwd=TESTS_DIR,
    )
    assert completed.returncode == 0, completed.stderr
