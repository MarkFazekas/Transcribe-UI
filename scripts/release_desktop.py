"""Check and publish a desktop release (docs/ai/plans/m8.md §1 "Release", M8.5).

Usage, from the repository root (standard library only; `curl` on `PATH`, and `gh` with
`GH_TOKEN` for `publish`):

    uv run --no-project scripts/release_desktop.py check --assets DIR [--notes FILE]
    uv run --no-project scripts/release_desktop.py publish --assets DIR --repo OWNER/NAME [--dry-run] [--notes FILE]

Both commands release the checked-out commit: its stamped version and tag
(`scripts/build_desktop.py stamp`). They check that DIR holds exactly the eight files of a
release, `transcribe-ui-<os>-<arch>-<variant>[.exe]` and the macOS GUI's `.dmg` (the build legs'
artifacts), each a non-empty file; download the pinned FFmpeg source tarball from its first URL
and check its SHA-256 (A25: it is published with the files, as the LGPL source of the bundled
ffmpeg); and write the release notes (`release_desktop_notes.py`) to FILE (default
`build/release/notes.md`). `publish` then publishes the release, titled `Transcribe-UI
<version>`, with the nine files and the notes, as a pre-release while `PRERELEASE` is on, such
that a re-run converges (`release_desktop_github.py`); with `--dry-run` it only reads GitHub and
says what it would do.
"""

import argparse
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from build_desktop import (
    REPO_ROOT,
    Commit,
    Variant,
    asset_name,
    base_version,
    head_commit,
    release_tag,
    stamped_version,
)
from build_desktop_licences import PROJECT_URL
from build_ffmpeg_fetch import fetch, sha256_of
from build_ffmpeg_pins import FFMPEG, PLATFORMS, ZLIB, configure_arguments
from build_ffmpeg_steps import tool
from release_desktop_gh import GhCli
from release_desktop_github import GitHubError, ReleaseRequest, check_only, publish
from release_desktop_notes import NOTES_TEMPLATE, Download, NotesFacts, render_notes
from smoke_desktop_floor import linux_packages

# Whether releases are marked as pre-releases: on until the cloud path has had its real run (the
# PR that completes M7 turns it off and switches the README to `/releases/latest/download/` links).
PRERELEASE = True
# Default folder of the downloaded FFmpeg source tarball.
DEFAULT_SOURCE_DIR = REPO_ROOT / "build" / "release" / "source"
# Default file of the rendered release notes.
DEFAULT_NOTES = REPO_ROOT / "build" / "release" / "notes.md"
# The release's title before its version.
TITLE_PREFIX = "Transcribe-UI"
# The order of the variants in the notes' table of files.
NOTES_VARIANTS: tuple[Variant, ...] = ("gui", "cli")


@dataclass(frozen=True)
class Folders:
    """Where the release's files are read from and written to (absolute paths)."""

    # The eight executables (the build legs' artifacts).
    assets: Path
    # The downloaded FFmpeg source tarball.
    source: Path
    # The rendered release notes (a file).
    notes: Path


def expected_downloads() -> list[Download]:
    """Return the release's executables in the order the notes list them (no checksums yet)."""
    return [
        Download(asset_name(variant, target), "", target, variant) for target in PLATFORMS for variant in NOTES_VARIANTS
    ]


def _file_problem(path: Path) -> str | None:
    """Return what is wrong with a file of the release (None: a non-empty regular file)."""
    if path.is_symlink() or not path.is_file():
        return f"{path} is not a regular file"
    if not path.stat().st_size:
        return f"{path} is empty"
    return None


def file_set_problems(folder: Path, expected: Sequence[str]) -> list[str]:
    """Return how the folder differs from exactly the expected files, each a non-empty regular file."""
    if not folder.is_dir():
        return [f"{folder} is not a folder"]
    present = {path.name: path for path in folder.iterdir()}
    missing = [name for name in expected if name not in present]
    extra = sorted(set(present) - set(expected))
    problems = [f"{folder} lacks {name}" for name in missing]
    problems.extend(f"{folder} has {name}, which is not a file of the release" for name in extra)
    found = [_file_problem(present[name]) for name in expected if name in present]
    problems.extend(problem for problem in found if problem is not None)
    return problems


def _with_checksum(download: Download, assets: Path) -> Download:
    return replace(download, sha256=sha256_of(assets / download.name))


def checked_downloads(assets: Path, source_dir: Path) -> list[Download]:
    """Return the release's files with their SHA-256: the eight executables, then the FFmpeg source.

    Raises:
        RuntimeError: A file is missing, extra or empty, or the FFmpeg source could not be fetched.
        OSError: A file could not be read.
    """
    downloads = expected_downloads()
    problems = file_set_problems(assets, [download.name for download in downloads])
    if problems:
        raise RuntimeError("\n".join(problems))
    # Only the canonical URL (A25), checked against the pinned SHA-256.
    canonical = replace(FFMPEG, urls=FFMPEG.urls[:1])
    source = fetch(canonical, source_dir).archive
    checked = [_with_checksum(download, assets) for download in downloads]
    return [*checked, Download(source.name, FFMPEG.sha256)]


def notes_facts(version: str, commit: Commit, downloads: Sequence[Download]) -> NotesFacts:
    """Return what the notes of the release state."""
    return NotesFacts(
        version=version,
        commit=commit.sha,
        repository=PROJECT_URL,
        downloads=tuple(downloads),
        linux_packages=tuple(linux_packages()),
        ffmpeg=FFMPEG,
        zlib=ZLIB,
        configure={target: configure_arguments(target) for target in PLATFORMS},
        prerelease=PRERELEASE,
    )


def prepare(folders: Folders, commit: Commit) -> ReleaseRequest:
    """Check the files, fetch the FFmpeg source and write the notes; return the release to publish.

    Raises:
        RuntimeError: A file is missing, extra or empty, or the FFmpeg source could not be fetched.
        OSError: A file could not be read or written.
    """
    downloads = checked_downloads(folders.assets, folders.source)
    version = stamped_version(base_version(), commit)
    template = NOTES_TEMPLATE.read_text(encoding="utf-8")
    notes = render_notes(notes_facts(version, commit, downloads), template)
    folders.notes.parent.mkdir(parents=True, exist_ok=True)
    folders.notes.write_text(notes, encoding="utf-8")
    *executables, source = downloads
    files = [folders.assets / download.name for download in executables]
    return ReleaseRequest(
        tag=release_tag(commit),
        commit=commit.sha,
        title=f"{TITLE_PREFIX} {version}",
        notes=folders.notes,
        files=(*files, folders.source / source.name),
        digests={download.name: download.sha256 for download in downloads},
        prerelease=PRERELEASE,
    )


def _log(message: str) -> None:
    sys.stdout.write(f"{message}\n")
    sys.stdout.flush()


def _github(repository: str, request: ReleaseRequest, *, dry_run: bool) -> list[str]:
    try:
        github = GhCli(tool("gh"), repository)
    except FileNotFoundError as error:
        return [str(error)]
    if not dry_run:
        return publish(github, request, pause=time.sleep, log=_log)
    try:
        return check_only(github, request, _log)
    except GitHubError as error:
        return [str(error)]


def parse_arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description="Check and publish a desktop release.")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check the files and write the release notes")
    publish_command = commands.add_parser("publish", help="check, then publish the release on GitHub")
    for command in (check, publish_command):
        command.add_argument("--assets", type=Path, required=True, help="folder of the eight files")
        command.add_argument("--notes", type=Path, default=DEFAULT_NOTES, help="where the release notes are written")
        source_help = "folder of the downloaded FFmpeg source"
        command.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR, help=source_help)
    publish_command.add_argument("--repo", required=True, help="the repository, OWNER/NAME")
    publish_command.add_argument("--dry-run", action="store_true", help="only read GitHub and say what would be done")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command; return the exit code."""
    args = parse_arguments(argv)
    assets, source = args.assets.resolve(), args.source_dir.resolve()
    folders = Folders(assets, source, args.notes.resolve())
    try:
        request = prepare(folders, head_commit())
    except (RuntimeError, OSError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    count = len(request.files)
    _log(f"{request.title}: {count} files checked, the notes are in {request.notes}")
    if args.command == "check":
        return 0
    problems = _github(args.repo, request, dry_run=args.dry_run)
    for problem in problems:
        sys.stderr.write(f"{problem}\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
