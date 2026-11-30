"""The release, its files and the GitHub calls of a desktop release (docs/ai/plans/m8.md §1 "Release", M8.5).

Shared by `scripts/release_desktop.py`, `release_desktop_decide.py` (the publication's decisions),
`release_desktop_github.py` (its rounds) and `release_desktop_gh.py` (the calls through the `gh`
CLI). Standard library only.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

# Where a round logs what it does.
type Log = Callable[[str], None]
# How a round waits (`time.sleep`).
type Pause = Callable[[float], None]


class GitHubError(Exception):
    """A GitHub call failed or answered something unexpected."""


@dataclass(frozen=True)
class Asset:
    """A file of a release on GitHub."""

    name: str
    state: str
    # GitHub's `sha256:<hex>`, or None when it gives none.
    digest: str | None = None


@dataclass(frozen=True)
class Release:
    """A release on GitHub."""

    release_id: int
    tag: str
    draft: bool
    assets: tuple[Asset, ...]
    # The release notes ("" when there are none).
    body: str = ""


@dataclass(frozen=True)
class ReleaseRequest:
    """The release to publish."""

    tag: str
    commit: str
    title: str
    notes: Path
    files: tuple[Path, ...]
    # SHA-256 of each file by its name.
    digests: Mapping[str, str]
    # The file names of each platform a release may lack as a whole (macOS), whether `files` has
    # them or not; every other file of `files` is one a published release must have.
    optional: tuple[tuple[str, ...], ...] = ()


class GitHub(Protocol):
    """The GitHub calls of a publication."""

    def releases(self, tag: str) -> list[Release]:
        """Return every release with the tag, drafts included."""

    def tag_commit(self, tag: str) -> str | None:
        """Return the commit the tag points at, or None when there is no such tag."""

    def delete_release(self, release_id: int) -> None:
        """Delete a release (a draft)."""

    def create_release(self, request: ReleaseRequest) -> None:
        """Create and publish the release with its files."""

    def edit_notes(self, request: ReleaseRequest) -> None:
        """Replace the notes of the published release with the request's."""

    def upload_files(self, request: ReleaseRequest, names: Sequence[str]) -> None:
        """Upload the named files of the request to the published release, replacing any of the same name."""
