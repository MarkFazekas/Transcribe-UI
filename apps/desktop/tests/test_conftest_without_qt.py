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
WITHOUT_QT = "no:pytest-qt"
# A shell line continuation: a backslash ending a line, then the next line's indent.
CONTINUATION = re.compile(r"\\\n\s*")
# A desktop test module such a command line names.
DESKTOP_TEST_MODULE = re.compile(r"apps/desktop/tests/(test_\w+)\.py")


def release_modules(workflow: str | None = None) -> list[str]:
    """Return what the workflow's Qt-free pytest runs import: `conftest` and the test modules they name.

    `workflow` is the workflow's text (the release workflow when None).

    A command continued over several lines (a backslash at a line's end) is read as one line; each
    command that runs without Qt must name a desktop test module.
    """
    joined = CONTINUATION.sub(" ", RELEASE_WORKFLOW.read_text(encoding="utf-8") if workflow is None else workflow)
    commands = [line for line in joined.splitlines() if WITHOUT_QT in line]
    named = {command: DESKTOP_TEST_MODULE.findall(command) for command in commands}
    assert named, "the release workflow runs no pytest without Qt"
    assert [command for command, modules in named.items() if not modules] == []
    return ["conftest", *(module for modules in named.values() for module in modules)]


def test_a_continued_command_names_its_modules() -> None:
    """A command continued over lines is read as one; a line without `no:pytest-qt` names nothing."""
    backslash = "\\"
    lines = [
        f"run: uv run pytest -p no:pytest-qt {backslash}",
        f"  apps/desktop/tests/test_media.py {backslash}",
        "  apps/desktop/tests/test_probe.py",
        "run: uv run pytest apps/desktop/tests/test_gui_other.py",
    ]
    workflow = "\n".join(lines)
    assert release_modules(workflow) == ["conftest", "test_media", "test_probe"]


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
