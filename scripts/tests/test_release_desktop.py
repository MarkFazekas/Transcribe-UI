"""The file-set check and the release notes of a desktop release (docs/ai/plans/m8.md, M8.5 tests).

The notes are compared with `golden/release-notes.md`; regenerate it with `UPDATE_SNAPSHOTS=1`.
"""

import os
from pathlib import Path
from types import MappingProxyType

import pytest
from build_ffmpeg_pins import PLATFORMS, Source
from release_desktop import expected_downloads, file_set_problems
from release_desktop_notes import NOTES_TEMPLATE, Download, NotesFacts, render_notes

# The golden release notes.
GOLDEN_NOTES = Path(__file__).resolve().parent / "golden" / "release-notes.md"
# The eight files of a release, as the build legs name them.
RELEASE_FILES = (
    "transcribe-ui-windows-x64-gui.exe",
    "transcribe-ui-windows-x64-cli.exe",
    "transcribe-ui-macos-arm64-gui.dmg",
    "transcribe-ui-macos-arm64-cli",
    "transcribe-ui-macos-x64-gui.dmg",
    "transcribe-ui-macos-x64-cli",
    "transcribe-ui-linux-x64-gui",
    "transcribe-ui-linux-x64-cli",
)
# Hex digits of a SHA-1 commit hash.
SHA1_HEX = 40
# Hex digits of a SHA-256.
SHA256_HEX = 64
# A commit hash.
SHA = "abc1234def5678abc1234def5678abc1234def56"
# A pinned FFmpeg source (not the real pin, so a version bump does not change the golden file).
FFMPEG = Source(
    name="FFmpeg",
    version="1.2",
    urls=("https://example.org/ffmpeg-1.2.tar.xz",),
    sha256="f" * SHA256_HEX,
    signing_key="0" * SHA1_HEX,
    licence="COPYING.LGPLv2.1",
)
# A pinned zlib source.
ZLIB = Source(
    name="zlib",
    version="3.4",
    urls=("https://example.org/zlib-3.4.tar.gz", "https://example.net/zlib-3.4.tar.gz"),
    sha256="e" * SHA256_HEX,
    signing_key="1" * SHA1_HEX,
    licence="LICENSE",
)


def _write_files(folder: Path, names: tuple[str, ...]) -> None:
    folder.mkdir(exist_ok=True)
    for name in names:
        (folder / name).write_bytes(name.encode())


def _facts(*, prerelease: bool) -> NotesFacts:
    downloads = [
        Download(download.name, f"{index:064x}", download.platform, download.variant)
        for index, download in enumerate(expected_downloads())
    ]
    downloads.append(Download("ffmpeg-1.2.tar.xz", FFMPEG.sha256))
    return NotesFacts(
        version="0.1.0+20261128.abc1234",
        commit=SHA,
        repository="https://github.com/owner/name",
        downloads=tuple(downloads),
        linux_packages=("libegl1", "libxcb1"),
        ffmpeg=FFMPEG,
        zlib=ZLIB,
        configure=MappingProxyType({target: ("--enable-zlib", f"--flag-of-{target}") for target in PLATFORMS}),
        prerelease=prerelease,
    )


def test_the_eight_files_are_the_build_legs_uploads() -> None:
    """The expected files are the names the build legs give their artifacts, the app before the CLI."""
    assert tuple(download.name for download in expected_downloads()) == RELEASE_FILES


def test_exactly_the_eight_files_pass(tmp_path: Path) -> None:
    """A folder with exactly the eight non-empty files has no problem."""
    _write_files(tmp_path, RELEASE_FILES)
    assert not file_set_problems(tmp_path, RELEASE_FILES)


def test_a_missing_extra_empty_or_odd_file_is_named(tmp_path: Path) -> None:
    """Each difference from the expected set is reported by name; nothing else is."""
    windows_gui, windows_cli, macos_gui, *others = RELEASE_FILES
    _write_files(tmp_path, (windows_cli, *others, "transcribe-ui-linux-arm64-cli"))
    (tmp_path / windows_cli).write_bytes(b"")
    (tmp_path / macos_gui).mkdir()
    assert file_set_problems(tmp_path, RELEASE_FILES) == [
        f"{tmp_path} lacks {windows_gui}",
        f"{tmp_path} has transcribe-ui-linux-arm64-cli, which is not a file of the release",
        f"{tmp_path / windows_cli} is empty",
        f"{tmp_path / macos_gui} is not a regular file",
    ]


def test_a_missing_folder_is_one_problem(tmp_path: Path) -> None:
    """Without the artifacts' folder there is nothing else to report."""
    missing = tmp_path / "assets"
    assert file_set_problems(missing, RELEASE_FILES) == [f"{missing} is not a folder"]


def test_release_notes_golden() -> None:
    """The notes of a pre-release: version, files with checksums, requirements, first start, licences."""
    rendered = render_notes(_facts(prerelease=True), NOTES_TEMPLATE.read_text(encoding="utf-8")).encode("utf-8")
    if os.environ.get("UPDATE_SNAPSHOTS") == "1":
        GOLDEN_NOTES.parent.mkdir(exist_ok=True)
        GOLDEN_NOTES.write_bytes(rendered)
    assert rendered == GOLDEN_NOTES.read_bytes(), "release-notes.md differs; regenerate it with UPDATE_SNAPSHOTS=1"


def test_a_full_release_has_no_pre_release_note() -> None:
    """Without the pre-release flag the notes start with the version, then the downloads."""
    rendered = render_notes(_facts(prerelease=False), NOTES_TEMPLATE.read_text(encoding="utf-8"))
    first, blank, heading = rendered.splitlines()[:3]
    assert first.startswith("Transcribe-UI 0.1.0+20261128.abc1234, built from commit [abc1234]")
    assert (blank, heading) == ("", "## Downloads")
    assert "Pre-release" not in rendered


def test_a_placeholder_without_a_value_fails() -> None:
    """A template naming a value the facts do not give is an error, not an empty spot."""
    with pytest.raises(KeyError, match="checksum"):
        render_notes(_facts(prerelease=True), "${version} ${checksum}")
