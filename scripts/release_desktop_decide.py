"""What a round of a desktop release's publication does, given what GitHub shows (docs/ai/plans/m8.md §1 "Release").

Used by `release_desktop_github.py`, which runs the rounds. A release may lack whole macOS
platforms (their build legs may not finish; architect, 2026-11-30: "macOS: partial release"),
so the request names the files a release must have (Windows, Linux, the FFmpeg source) and the
optional platforms' files. Given the releases with the tag (drafts included) and the commit the
tag points at, a round decides:

- a published release on a tag of the commit with every required file, no file of another kind,
  all uploaded, where GitHub's SHA-256 of every file equals the one its notes state: done,
  nothing changes (a re-run or a dispatch of a released commit keeps the files published
  first). When it lacks files this run has (a re-run whose macOS leg now finished), it is left
  unchanged too, with a warning: the next commit's release is complete anyway, and no run ever
  changes a published release. Drafts with the tag are deleted;
- no published release: every draft with the tag (left by an upload that failed or was killed
  half-way) is deleted, and the release is created again;
- a published release without a required file, with a file of another kind, a file not fully
  uploaded, a SHA-256 that differs from its notes, notes that give a file's SHA-256 twice or not
  at all, or a tag on another commit: refused, nothing changes (a human looks).

Standard library only.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from release_desktop_classes import Asset, Release, ReleaseRequest
from release_desktop_notes import published_checksums

# The state of a release asset whose upload finished.
UPLOADED = "uploaded"
# The prefix of a SHA-256 digest in GitHub's asset description.
DIGEST_PREFIX = "sha256:"


@dataclass(frozen=True)
class Done:
    """A published release with the expected files exists; the drafts with its tag are deleted."""

    release: Release
    drafts: tuple[int, ...]
    # Files this run built that the published release lacks; it is left unchanged.
    left_out: tuple[str, ...] = ()


@dataclass(frozen=True)
class Create:
    """No published release exists: delete the drafts with the tag, then create it."""

    drafts: tuple[int, ...]


@dataclass(frozen=True)
class Refuse:
    """What exists on GitHub is not this release; nothing is changed."""

    problems: tuple[str, ...]


# What a round does.
type Decision = Done | Create | Refuse


def _repeated(names: Sequence[str]) -> list[str]:
    return sorted({name for name in names if names.count(name) > 1})


def _unfinished(tag: str, asset: Asset) -> str:
    return f"the release {tag} has {asset.name} in the state {asset.state}"


def uploaded_assets(release: Release) -> list[Asset]:
    """Return the release's files whose upload finished."""
    return [asset for asset in release.assets if asset.state == UPLOADED]


def asset_problems(release: Release, request: ReleaseRequest) -> list[str]:
    """Return how a published release's files differ from what a release of the request may have."""
    names = [asset.name for asset in release.assets]
    optional = {name for group in request.optional for name in group}
    built = set(request.digests)
    required = built - optional
    missing = sorted(required.difference(names))
    extra = sorted(set(names) - built - optional)
    tag = release.tag
    problems = [f"the release {tag} lacks {name}" for name in missing]
    problems.extend(f"the release {tag} has {name}, which is not expected" for name in extra)
    twice = _repeated(names)
    problems.extend(f"the release {tag} has {name} twice" for name in twice)
    unfinished = [asset for asset in release.assets if asset.state != UPLOADED]
    problems.extend(_unfinished(tag, asset) for asset in unfinished)
    return problems


def files_left_out(release: Release, request: ReleaseRequest) -> tuple[str, ...]:
    """Return this run's files the published release lacks, in the request's order."""
    names = {asset.name for asset in release.assets}
    return tuple(name for name in request.digests if name not in names)


def _integrity_problem(asset: Asset, checksums: Mapping[str, str]) -> str | None:
    stated = checksums.get(asset.name)
    if stated is None:
        return f"the notes give no SHA-256 of {asset.name}"
    if asset.digest is not None and asset.digest != DIGEST_PREFIX + stated:
        return f"GitHub's SHA-256 of {asset.name} differs from the one in the notes"
    return None


def integrity_problems(release: Release) -> list[str]:
    """Return the uploaded files whose SHA-256 on GitHub differs from the one the notes state, or that they lack.

    Whoever created the release, this catches a corrupted upload: the notes were rendered from
    the files that were uploaded. A file GitHub gives no SHA-256 of yet is not judged here
    (`unverified_files`).
    """
    rows = published_checksums(release.body)
    names = [name for name, _ in rows]
    problems = [f"the notes give the SHA-256 of {name} twice" for name in _repeated(names)]
    stated = dict(rows)
    found = [_integrity_problem(asset, stated) for asset in uploaded_assets(release)]
    problems.extend(problem for problem in found if problem is not None)
    return [f"the release {release.tag}: {problem}" for problem in problems]


def unverified_files(release: Release) -> list[str]:
    """Return the uploaded files GitHub gives no SHA-256 of (yet)."""
    return [asset.name for asset in uploaded_assets(release) if asset.digest is None]


def decide(releases: Sequence[Release], tag_commit: str | None, request: ReleaseRequest) -> Decision:
    """Return what to do, given the releases with the tag and the commit the tag points at."""
    published = [release for release in releases if not release.draft]
    drafts = tuple(release.release_id for release in releases if release.draft)
    problems = []
    if tag_commit is not None and tag_commit != request.commit:
        problems.append(f"the tag {request.tag} points at {tag_commit}, not at {request.commit}")
    if len(published) > 1:
        problems.append(f"{len(published)} published releases have the tag {request.tag}")
    elif published:
        if tag_commit is None:
            problems.append(f"the published release {request.tag} has no tag")
        problems.extend(asset_problems(published[0], request))
        problems.extend(integrity_problems(published[0]))
    if problems:
        return Refuse(tuple(problems))
    if published:
        return Done(published[0], drafts, files_left_out(published[0], request))
    return Create(drafts)
