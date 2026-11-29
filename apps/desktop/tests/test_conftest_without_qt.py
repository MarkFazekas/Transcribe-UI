"""The desktop tests' `conftest.py` loads without Qt (plan m8 M8.12).

The release workflow runs the media tests on the built ffmpeg with `-p no:pytest-qt` on a runner
without Qt's system libraries (`release-desktop.yml`, "Desktop media tests on the built ffmpeg"),
so `conftest.py` and the support modules it imports must not import PySide6, shiboken6 or
pytest-qt: a GUI fixture belongs in a GUI test module (`support/step_window.py`).
"""

import subprocess
import sys
from pathlib import Path

# The desktop tests' folder, whose `conftest.py` is imported.
TESTS_DIR = Path(__file__).resolve().parent
# Seconds the import may take.
SUBPROCESS_TIMEOUT_S = 120
# The modules a Qt-free import must not reach: blocked, so reaching one fails the import.
BLOCKED = ("PySide6", "shiboken6", "pytestqt")


def test_conftest_imports_no_qt() -> None:
    """With PySide6, shiboken6 and pytest-qt blocked, `conftest.py` and its support modules still import."""
    lines = [
        "import sys",
        f"sys.path.insert(0, {str(TESTS_DIR)!r})",
        *(f"sys.modules[{name!r}] = None" for name in BLOCKED),
        "import conftest",
    ]
    completed = subprocess.run(  # noqa: S603 -- the test interpreter on a fixed script
        [sys.executable, "-c", "\n".join(lines)],
        capture_output=True,
        timeout=SUBPROCESS_TIMEOUT_S,
        check=False,
        cwd=TESTS_DIR,
    )
    assert completed.returncode == 0, completed.stderr
