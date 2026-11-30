"""The real Windows long-path switch and a write past MAX_PATH (architecture §3.5 "Long paths").

Windows only: the tests are defined only there (the module they test exists only there, so mypy
checks them only for Windows). The CI's Windows desktop leg switches long paths on before pytest
starts, so the long write runs there; elsewhere it is skipped when this process cannot use long
paths. Nothing here runs `reg.exe` elevated: that would ask for administrator rights.
"""

import sys
from pathlib import Path

import pytest

from transcribe_ui.long_paths.constants import REG_PROGRAM
from transcribe_ui.placement.constants import WINDOWS_MAX_PATH_LENGTH
from transcribe_ui.placement.writer import place_file

# A folder name of 100 characters; three of them put a target past MAX_PATH below any folder.
LONG_FOLDER = "d" * 100
# The subtitle written, then the one that replaces it.
FIRST = b"1\n00:00:00,000 --> 00:00:01,000\nEgy\n"
SECOND = b"1\n00:00:00,000 --> 00:00:01,000\nKetto\n"

if sys.platform == "win32":
    from transcribe_ui.long_paths.windows import WindowsLongPaths, process_long_paths, system_program

    def test_the_real_switch_answers_a_windows_state() -> None:
        """The registry and ntdll are read without an error, and `reg.exe` is in the system folder."""
        assert WindowsLongPaths().state() in {"enabled", "needs_restart", "disabled"}
        assert Path(system_program(REG_PROGRAM)).is_file()

    def test_a_target_past_max_path_is_written(tmp_path: Path) -> None:
        """With long paths in use, a subtitle past MAX_PATH is placed and replaced (temp file, rename, cleanup)."""
        if not process_long_paths():
            pytest.skip("this process cannot use long paths (the switch is off)")
        target = tmp_path / LONG_FOLDER / LONG_FOLDER / LONG_FOLDER / "movie.hu.srt"
        assert len(str(target)) > WINDOWS_MAX_PATH_LENGTH
        placed = place_file(target, FIRST, overwrite=False, next_to_media=False)
        replaced = place_file(target, SECOND, overwrite=True, next_to_media=False)
        assert (placed, replaced) == ("place", "overwrite")
        assert target.read_bytes() == SECOND
        assert [path.name for path in target.parent.iterdir()] == [target.name]
