"""The release notes of a desktop release (docs/ai/plans/m8.md §1 "Release", M8.5).

Used by `scripts/release_desktop.py`: the template `apps/desktop/packaging/release-notes.md`
filled in with the version and commit, the platforms the release lacks (macOS builds that did
not finish), the SHA-256 of every file, the system libraries of the
Linux files (`apps/desktop/packaging/linux-packages.txt`, the list `linux-floor` installs) and
the FFmpeg source with each platform's configure line (`build_ffmpeg_pins.py`). The template's
placeholders are `string.Template` ones (`${name}`); a missing value fails the rendering.
Standard library only.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from string import Template
from types import MappingProxyType

from build_desktop import REPO_ROOT, SHORT_SHA_LENGTH, Variant
from build_ffmpeg_pins import Platform, Source, system_of, uses_bundled_zlib

# The template of the release notes.
NOTES_TEMPLATE = REPO_ROOT / "apps" / "desktop" / "packaging" / "release-notes.md"
# How the notes name each platform.
PLATFORM_LABELS: Mapping[Platform, str] = MappingProxyType(
    {
        "windows-x64": "Windows x64",
        "macos-arm64": "macOS, Apple silicon",
        "macos-x64": "macOS, Intel",
        "linux-x64": "Linux x64",
    },
)
# How the notes name each OS (`system_of` of a platform).
SYSTEM_LABELS: Mapping[str, str] = MappingProxyType({"windows": "Windows", "macos": "macOS", "linux": "Linux"})
# How the notes name each variant.
VARIANT_LABELS: Mapping[Variant, str] = MappingProxyType({"gui": "app", "cli": "command line"})
# The header of the table of downloads.
DOWNLOADS_HEADER = "| File | For | SHA-256 |\n|---|---|---|"
# A row of the table of downloads, as `_download_row` writes it (stripped): the file's name and its SHA-256.
DOWNLOAD_ROW = re.compile(r"\| `(?P<name>[^`]+)` \| .* \| `(?P<sha256>[0-9a-f]{64})` \|")


@dataclass(frozen=True)
class Download:
    """A file of the release: one of the executables, or the FFmpeg source (no platform)."""

    name: str
    sha256: str
    platform: Platform | None = None
    variant: Variant | None = None

    @property
    def label(self) -> str:
        """Return what the file is for, as the table of downloads says it."""
        if self.platform is None or self.variant is None:
            return "FFmpeg source (see below)"
        label = f"{PLATFORM_LABELS[self.platform]}: {VARIANT_LABELS[self.variant]}"
        if self.name.endswith(".dmg"):
            return f"{label} (disk image)"
        return label


@dataclass(frozen=True)
class NotesFacts:
    """What the release notes state."""

    version: str
    commit: str
    # The repository's web address (`https://github.com/<owner>/<name>`).
    repository: str
    downloads: tuple[Download, ...]
    linux_packages: tuple[str, ...]
    ffmpeg: Source
    zlib: Source
    # The configure arguments of each platform's FFmpeg build, in the release's platform order.
    configure: Mapping[Platform, Sequence[str]]
    # The platforms whose files this release lacks (their build did not finish or failed).
    missing: tuple[Platform, ...] = ()


def _download_row(download: Download) -> str:
    return f"| `{download.name}` | {download.label} | `{download.sha256}` |"


def _table_start(lines: Sequence[str]) -> int | None:
    """Return the index of the first row after the downloads table's header, or None without one."""
    header = DOWNLOADS_HEADER.splitlines()
    for index in range(len(lines) - 1):
        if [lines[index], lines[index + 1]] == header:
            return index + len(header)
    return None


def published_checksums(notes: str) -> list[tuple[str, str]]:
    """Return each file's name and SHA-256 as the downloads table of rendered notes states them, in order.

    Only that table counts: its rows follow its header up to the first line that is no row. Line
    ends and spaces around a line do not matter (GitHub's web editor saves CRLF line ends); a name
    may appear twice here, which the caller refuses.
    """
    lines = [line.strip() for line in notes.splitlines()]
    start = _table_start(lines)
    if start is None:
        return []
    rows = []
    for line in lines[start:]:
        row = DOWNLOAD_ROW.fullmatch(line)
        if row is None:
            break
        rows.append((row["name"], row["sha256"]))
    return rows


def downloads_table(downloads: Sequence[Download]) -> str:
    """Return the Markdown table of the files with their SHA-256."""
    rows = [_download_row(download) for download in downloads]
    return "\n".join((DOWNLOADS_HEADER, *rows))


def _configure_block(target: Platform, arguments: Sequence[str]) -> str:
    command = " ".join(arguments)
    return f"# {PLATFORM_LABELS[target]}\n./configure {command}"


def configure_lines(configure: Mapping[Platform, Sequence[str]]) -> str:
    """Return each platform's configure command, under a comment naming the platform."""
    blocks = [_configure_block(target, arguments) for target, arguments in configure.items()]
    return "\n".join(blocks)


def _systems(platforms: Sequence[Platform]) -> str:
    """Return the OS names of the platforms, each once, in their order (`Windows and Linux`)."""
    systems = [system_of(target) for target in platforms]
    names = [SYSTEM_LABELS[system] for system in dict.fromkeys(systems)]
    if len(names) == 1:
        return names[0]
    *leading, last = names
    return f"{', '.join(leading)} and {last}"


def zlib_note(zlib: Source, platforms: Sequence[Platform]) -> str:
    """Return the paragraph on the zlib that ffmpeg and ffprobe use: built in, or the OS's."""
    bundled = [target for target in platforms if uses_bundled_zlib(target)]
    system = [target for target in platforms if not uses_bundled_zlib(target)]
    parts = []
    if bundled:
        parts.append(
            f"In the {_systems(bundled)} files, zlib {zlib.version} is linked statically into ffmpeg and ffprobe, "
            f"built from {zlib.urls[0]} (SHA-256 `{zlib.sha256}`)."
        )
    if system:
        parts.append(f"On {_systems(system)}, ffmpeg and ffprobe use the zlib of the OS.")
    return " ".join(parts)


def missing_note(missing: Sequence[Platform], repository: str) -> str:
    """Return the paragraph naming the platforms the release has no files for, after a blank line ("" for none)."""
    if not missing:
        return ""
    listed = "\n".join(f"- {PLATFORM_LABELS[target]}" for target in missing)
    paragraph = (
        "This release has no files for the systems below, since their builds did not finish or failed. "
        f"Earlier releases on the [releases page]({repository}/releases) have them: the newest one that lists "
        "their files is the latest build for that system."
    )
    return f"\n\n{paragraph}\n\n{listed}"


def render_notes(facts: NotesFacts, template: str) -> str:
    """Return the release notes: the template filled in with the facts.

    Raises:
        KeyError: The template names a value the facts do not give.
        ValueError: The template has a malformed placeholder.
    """
    placeholders = {
        "version": facts.version,
        "commit": facts.commit,
        "short_commit": facts.commit[:SHORT_SHA_LENGTH],
        "commit_url": f"{facts.repository}/commit/{facts.commit}",
        "repository": facts.repository,
        "missing_platforms": missing_note(facts.missing, facts.repository),
        "downloads": downloads_table(facts.downloads),
        "linux_packages": " ".join(facts.linux_packages),
        "ffmpeg_version": facts.ffmpeg.version,
        "ffmpeg_archive": facts.ffmpeg.archive,
        "ffmpeg_url": facts.ffmpeg.urls[0],
        "ffmpeg_sha256": facts.ffmpeg.sha256,
        "configure_lines": configure_lines(facts.configure),
        "zlib_note": zlib_note(facts.zlib, list(facts.configure)),
    }
    return Template(template).substitute(placeholders)
