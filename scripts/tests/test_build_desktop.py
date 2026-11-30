"""The pure parts of `scripts/build_desktop.py` (docs/ai/plans/m8.md, M8.1 tests)."""

from datetime import datetime, timedelta, timezone
from itertools import pairwise
from pathlib import Path

import pytest
from build_desktop import (
    HOOKS_DIR,
    PACKAGING_DIR,
    WINDOWS_ICON,
    BuildPaths,
    Commit,
    asset_name,
    numeric_version,
    pyinstaller_arguments,
    release_tag,
    stamped_version,
    windows_version_resource,
)
from build_desktop_app import APP_ICON
from build_platform import platform_tag

# A commit hash.
SHA = "abc1234def5678abc1234def5678abc1234def56"
# Late on 28 November in UTC, already 29 November in Budapest (UTC+1).
LATE_UTC = datetime.fromisoformat("2026-11-28T23:30:07+00:00")
# Early on the same UTC day.
EARLY_UTC = datetime.fromisoformat("2026-11-28T00:36:00+00:00")
# The same moment as Budapest's local time.
BUDAPEST = timezone(timedelta(hours=1))


def _local_parts(version: str) -> tuple[int, int]:
    """Return the date and time of a stamped version's local segment as numbers, as PEP 440 compares them."""
    day, time_of_day, _sha = version.partition("+")[2].split(".")
    return int(day), int(time_of_day)


def _paths() -> BuildPaths:
    return BuildPaths(Path("/out/dist"), Path("/out/work/cli"), Path("/out/ffmpeg"))


def test_stamp_and_tag_use_the_utc_commit_time() -> None:
    """The date and time are the committer's in UTC, whatever zone they were recorded in; the hash is shortened."""
    commit = Commit(SHA, LATE_UTC.astimezone(BUDAPEST))
    assert stamped_version("0.1.0", commit) == "0.1.0+20261128.233007.abc1234"
    assert release_tag(commit) == "desktop-20261128-233007-abc1234"


def test_tags_and_versions_of_one_day_sort_by_time() -> None:
    """A later commit's tag and stamped version sort after an earlier one's, whatever the hashes.

    GitHub lists one day's releases by tag; the version's local segment compares the time first, too.
    """
    early = Commit("f" * len(SHA), EARLY_UTC)
    late = Commit(SHA, LATE_UTC)
    assert release_tag(early) < release_tag(late)
    assert release_tag(early) == "desktop-20261128-003600-fffffff"
    early_version = stamped_version("0.1.0", early)
    late_version = stamped_version("0.1.0", late)
    assert early_version == "0.1.0+20261128.003600.fffffff"
    assert early_version < late_version
    # PEP 440 compares the local segment part by part, numbers as numbers: the time before the hash.
    assert _local_parts(early_version) < _local_parts(late_version)


@pytest.mark.parametrize(
    ("system", "machine", "tag"),
    [
        ("win32", "AMD64", "windows-x64"),
        ("darwin", "arm64", "macos-arm64"),
        ("darwin", "x86_64", "macos-x64"),
        ("linux", "x86_64", "linux-x64"),
    ],
)
def test_platform_tags_of_the_four_builds(system: str, machine: str, tag: str) -> None:
    """Each of the four release platforms has its tag."""
    assert platform_tag(system, machine) == tag


def test_unknown_platform_is_refused() -> None:
    """A platform the release does not build for is an error, not a made-up name."""
    with pytest.raises(ValueError, match="no release build"):
        platform_tag("freebsd14", "amd64")


def test_asset_names() -> None:
    """The published names: `.exe` on Windows, the macOS GUI's disk image `.dmg` (A23), nothing else elsewhere."""
    tags = ("windows-x64", "linux-x64", "macos-arm64", "macos-x64")
    names = [asset_name(variant, tag) for tag in tags for variant in ("cli", "gui")]
    assert names == [
        "transcribe-ui-windows-x64-cli.exe",
        "transcribe-ui-windows-x64-gui.exe",
        "transcribe-ui-linux-x64-cli",
        "transcribe-ui-linux-x64-gui",
        "transcribe-ui-macos-arm64-cli",
        "transcribe-ui-macos-arm64-gui.dmg",
        "transcribe-ui-macos-x64-cli",
        "transcribe-ui-macos-x64-gui.dmg",
    ]


def test_cli_arguments_leave_qt_out() -> None:
    """The CLI: one-file console build without Qt or the GUI package, stamped, with the hooks and ffmpeg."""
    arguments = pyinstaller_arguments("cli", "linux-x64", _paths())
    assert arguments == [
        "--noconfirm",
        "--clean",
        "--onefile",
        "--noupx",
        "--name",
        "transcribe-ui-linux-x64-cli",
        "--distpath",
        "/out/dist",
        "--workpath",
        "/out/work/cli/build",
        "--specpath",
        "/out/work/cli",
        "--additional-hooks-dir",
        str(HOOKS_DIR),
        "--copy-metadata",
        "transcribe-ui",
        "--copy-metadata",
        "keyring",
        "--collect-submodules",
        "keyring.backends",
        "--add-data",
        "/out/work/cli/version.txt:transcribe_ui",
        "--add-binary",
        "/out/ffmpeg/ffmpeg:.",
        "--add-binary",
        "/out/ffmpeg/ffprobe:.",
        "--exclude-module",
        "PySide6",
        "--exclude-module",
        "shiboken6",
        "--exclude-module",
        "transcribe_ui.gui",
        "--console",
        str(PACKAGING_DIR / "entry_cli.py"),
    ]


def test_gui_arguments_per_platform() -> None:
    """The GUI is windowed with a version resource and the app icon on Windows and a console-mode binary on Linux."""
    windows = pyinstaller_arguments("gui", "windows-x64", _paths())
    linux = pyinstaller_arguments("gui", "linux-x64", _paths())
    assert windows[-7:] == [
        "PySide6.QtNetwork",
        "--windowed",
        "--version-file",
        "/out/work/cli/version-resource.txt",
        "--icon",
        str(WINDOWS_ICON),
        str(PACKAGING_DIR / "entry_gui.py"),
    ]
    assert linux[-6:] == [
        "--exclude-module",
        "PySide6.QtTest",
        "--exclude-module",
        "PySide6.QtNetwork",
        "--console",
        str(PACKAGING_DIR / "entry_gui.py"),
    ]
    assert not {"--version-file", "--icon"} & set(linux)
    assert all("--onefile" in arguments for arguments in (windows, linux))
    assert "/out/ffmpeg/ffprobe.exe:." in windows


def test_macos_gui_is_a_onedir_app() -> None:
    """On macOS the GUI is a windowed onedir build named `Transcribe-UI` (the `.app`), written to the work folder.

    The disk image made from it goes to `dist`; the app's icon is the committed `.icns` (Q36).
    """
    arguments = pyinstaller_arguments("gui", "macos-arm64", _paths())
    assert arguments[:8] == [
        "--noconfirm",
        "--clean",
        "--onedir",
        "--noupx",
        "--name",
        "Transcribe-UI",
        "--distpath",
        "/out/work/cli/app",
    ]
    assert arguments[-4:] == ["--windowed", "--icon", str(APP_ICON), str(PACKAGING_DIR / "entry_gui.py")]
    assert "--version-file" not in arguments
    assert all(icon.is_file() for icon in (APP_ICON, WINDOWS_ICON))
    # ffmpeg and ffprobe go to the bundle's root, which in the app is `Contents/Frameworks`.
    pairs = list(pairwise(arguments))
    assert {("--add-binary", "/out/ffmpeg/ffmpeg:."), ("--add-binary", "/out/ffmpeg/ffprobe:.")} <= set(pairs)


def test_macos_cli_stays_one_file() -> None:
    """The macOS CLI is still a one-file console binary in `dist`, named like the other platforms' files."""
    arguments = pyinstaller_arguments("cli", "macos-x64", _paths())
    assert arguments[2:8] == [
        "--onefile",
        "--noupx",
        "--name",
        "transcribe-ui-macos-x64-cli",
        "--distpath",
        "/out/dist",
    ]
    assert "--console" in arguments


def test_numeric_version_pads_the_release_segment() -> None:
    """A Windows file version has four numbers, taken from the release segment of the base version."""
    assert [numeric_version(base) for base in ("0.1.0", "1.2", "2.0.0rc1", "1.2.3.4.5")] == [
        (0, 1, 0, 0),
        (1, 2, 0, 0),
        (2, 0, 0, 0),
        (1, 2, 3, 4),
    ]


def test_windows_version_resource_describes_the_file() -> None:
    """The resource is a PyInstaller version file with the variant's description and both versions."""
    resource = windows_version_resource("cli", "0.1.0", "0.1.0+20261128.120509.abc1234", "windows-x64")
    assert "filevers=(0, 1, 0, 0)" in resource
    assert "StringStruct('FileDescription', 'Transcribe-UI command line')" in resource
    assert "StringStruct('ProductVersion', '0.1.0+20261128.120509.abc1234')" in resource
    assert "StringStruct('OriginalFilename', 'transcribe-ui-windows-x64-cli.exe')" in resource


def test_the_build_output_must_have_its_kind(tmp_path: Path) -> None:
    """A one-file build must leave a file, the macOS app a folder; anything else fails the build."""
    paths = BuildPaths(tmp_path / "dist", tmp_path / "work", tmp_path / "ffmpeg")
    (tmp_path / "dist" / "transcribe-ui-linux-x64-gui").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="did not write the executable file"):
        paths.written("transcribe-ui-linux-x64-gui", app=False)
    (paths.app_dist).mkdir(parents=True)
    (paths.app_dist / "Transcribe-UI.app").write_bytes(b"not a folder")
    with pytest.raises(RuntimeError, match="did not write the app folder"):
        paths.written("ignored", app=True)
    (tmp_path / "dist" / "transcribe-ui-linux-x64-cli").write_bytes(b"executable")
    assert paths.written("transcribe-ui-linux-x64-cli", app=False) == tmp_path / "dist" / "transcribe-ui-linux-x64-cli"
