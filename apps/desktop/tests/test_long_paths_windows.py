"""The real Windows long-path switch and a write past MAX_PATH (architecture §3.5 "Long paths").

Windows only: the tests are defined only there (the module they test exists only there, so mypy
checks them only for Windows). The CI's Windows desktop leg switches long paths on before pytest
starts and sets `REQUIRE_LONG_PATHS=1`: then the switch must be in use and the long write must
run. Without that variable (a local run) the write is skipped when this process cannot use long
paths. Nothing here runs `reg.exe` elevated: that would ask for administrator rights.
"""

import os
import sys
from pathlib import Path

import pytest

from transcribe_ui.long_paths.constants import REG_PROGRAM
from transcribe_ui.placement.constants import WINDOWS_MAX_PATH_LENGTH
from transcribe_ui.placement.writer import place_file

if sys.platform == "win32":
    from transcribe_ui.long_paths.windows import WindowsLongPaths, process_long_paths, system_program

    # A folder name of 100 characters; three of them put a target past MAX_PATH below any folder.
    LONG_FOLDER = "d" * 100
    # The subtitle written, then the one that replaces it.
    FIRST = b"1\n00:00:00,000 --> 00:00:01,000\nEgy\n"
    SECOND = b"1\n00:00:00,000 --> 00:00:01,000\nKetto\n"
    # Set (to 1) where long paths must be in use: the CI leg that switched them on.
    REQUIRED = os.environ.get("REQUIRE_LONG_PATHS") == "1"

    def test_the_real_switch_answers_a_windows_state() -> None:
        """The registry and ntdll are read without an error (`enabled` where required); `reg.exe` is found."""
        expected = {"enabled"} if REQUIRED else {"enabled", "needs_restart", "disabled"}
        assert WindowsLongPaths().state() in expected
        assert Path(system_program(REG_PROGRAM)).is_file()

    def test_a_target_past_max_path_is_written(tmp_path: Path) -> None:
        """With long paths in use, a subtitle past MAX_PATH is placed and replaced (temp file, rename, cleanup)."""
        in_use = process_long_paths()
        if not in_use and not REQUIRED:
            pytest.skip("this process cannot use long paths (the switch is off)")
        assert in_use
        target = tmp_path / LONG_FOLDER / LONG_FOLDER / LONG_FOLDER / "movie.hu.srt"
        assert len(str(target)) > WINDOWS_MAX_PATH_LENGTH
        placed = place_file(target, FIRST, overwrite=False, next_to_media=False)
        replaced = place_file(target, SECOND, overwrite=True, next_to_media=False)
        assert (placed, replaced) == ("place", "overwrite")
        assert target.read_bytes() == SECOND
        assert [path.name for path in target.parent.iterdir()] == [target.name]
