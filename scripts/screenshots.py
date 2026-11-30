"""Render the README's screenshots of the GUI (plan m8 M8.6).

Usage (from anywhere in the repo): `uv run scripts/screenshots.py [--out FOLDER]`

Runs `apps/desktop/tests/screenshots.py` through pytest: the real window, offscreen, in English
and at a fixed size, over the seeded backend and the fake clients of the end-to-end flow (fake
media tools, moto, the fake Runpod API) with a demo library; nothing reaches the network. It
writes one PNG per pictured step into FOLDER (default `docs/images`). The demo library lies in a
fixed folder, `/tmp/transcribe-ui-demo` (emptied by pytest first), so the paths the pictures show
are the same on every run and name no user: the script runs only on Linux with `/tmp` as the
temporary folder (elsewhere the temporary folder's path holds the user name). The pictures in
FOLDER are deleted first, so one the tour skipped cannot pass as a stale file. Exit code 1 when
the script refuses to run, the tour fails or a picture is missing.
"""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
# The pytest module that drives the window and writes the pictures.
TOUR = REPO_ROOT / "apps" / "desktop" / "tests" / "screenshots.py"
# Where the pictures go unless `--out` says otherwise.
DEFAULT_OUT = REPO_ROOT / "docs" / "images"
# Environment variable the tour reads the pictures' folder from.
OUT_VARIABLE = "TRANSCRIBE_UI_SCREENSHOTS"
# Folder (in the system's temporary folder) of the tour's state and demo library; the pictures show its path.
WORK_FOLDER = "transcribe-ui-demo"
# The only temporary folder the script runs with (its path is shown in the pictures).
NEUTRAL_TEMP = Path("/tmp")  # noqa: S108 -- the fixed, user-neutral base the pictures show; pytest empties the folder
# The pictures the tour writes, by file name.
PICTURES = (
    "setup-wizard.png",
    "navigation.png",
    "new-job.png",
    "step-1-files.png",
    "review.png",
    "step-4-transcription.png",
    "step-3-upload.png",
    "start.png",
    "cloud.png",
    "step-4-running.png",
    "cloud-history.png",
    "cloud-others.png",
    "cloud-machines.png",
    "job.png",
    "step-2-check-done.png",
    "download.png",
)


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """Return the command line's options."""
    parser = argparse.ArgumentParser(description="Render the README's screenshots of the GUI.")
    out_help = "folder of the pictures (default: docs/images)"
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help=out_help)
    return parser.parse_args(argv)


def tour_command(work: Path) -> list[str]:
    """Return the pytest command line of the tour, with its state in `work`."""
    options = ["-q", "-p", "no:cacheprovider", f"--basetemp={work}"]
    return [sys.executable, "-m", "pytest", str(TOUR), *options]


def tour_environment(out: Path) -> dict[str, str]:
    """Return the environment of the tour: Qt offscreen at scale 1, the pictures' folder."""
    return {**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_SCALE_FACTOR": "1", OUT_VARIABLE: str(out)}


def missing_pictures(out: Path) -> list[str]:
    """Return the pictures the folder lacks."""
    return [name for name in PICTURES if not (out / name).is_file()]


def neutral_temp() -> Path | None:
    """Return the temporary folder when it is `/tmp` on Linux, else None (its path could name the user)."""
    temp_folder = Path(tempfile.gettempdir()).resolve()
    if sys.platform != "linux" or temp_folder != NEUTRAL_TEMP:
        return None
    return temp_folder


def remove_pictures(out: Path) -> None:
    """Delete the pictures of an earlier run from the folder."""
    for name in PICTURES:
        (out / name).unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    """Render the pictures; return the exit code."""
    out = parse_arguments(argv).out.resolve()
    temp_folder = neutral_temp()
    if temp_folder is None:
        sys.stderr.write(f"Run the script on Linux with {NEUTRAL_TEMP} as the temporary folder (TMPDIR unset).\n")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    remove_pictures(out)
    command = tour_command(temp_folder / WORK_FOLDER)
    environment = tour_environment(out)
    ran = subprocess.run(command, cwd=REPO_ROOT, env=environment, check=False)
    if ran.returncode != 0:
        sys.stderr.write(f"The screenshot tour failed (pytest exit code {ran.returncode}).\n")
        return 1
    missing = missing_pictures(out)
    if missing:
        sys.stderr.write(f"The tour did not write: {', '.join(missing)}.\n")
        return 1
    for name in PICTURES:
        sys.stdout.write(f"{out / name}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
