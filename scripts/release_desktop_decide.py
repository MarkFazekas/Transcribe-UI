"""What a round of a desktop release's publication does, given what GitHub shows (docs/ai/plans/m8.md §1 "Release").

Used by `release_desktop_github.py`, which runs the rounds. A release may lack whole macOS
platforms (their build legs may never get a runner; architect, 2026-11-30: "macOS: partial
release"), so the request names the files a release must have (Windows, Linux, the FFmpeg
source) and the optional platforms' files. Given the releases with the tag (drafts included)
and the commit the tag points at, a round decides:

- a published release on a tag of the commit with every required file and no file of another
  kind (all uploaded, each optional platform complete or absent), where GitHub's SHA-256 of
  every file equals the one its notes state:
  - with every file this run has: done, nothing changes (a re-run or a dispatch of a released
    commit keeps the files published first; the files of a platform this run lacks stay);
  - lacking files of an optional platform this run has, while every published file is this
    run's (the same SHA-256: a re-run of only the failed jobs reuses the other legs' files):
    extend it (the notes replaced by this run's, which state every published file and the new
    ones, then the new files uploaded, replacing a half-uploaded one);
  - lacking them while its files are of another build (a full re-run builds new bytes): done,
    nothing changes, with a warning, since this run's notes would not match its files;
  drafts with the tag are deleted;
- no published release: every draft with the tag (left by an upload that failed or was killed
  half-way) is deleted, and the release is created again;
- a published release without a required file, with a file of another kind, a file not fully
  uploaded (except one this run uploads again), part of a platform this run lacks, a SHA-256
  that differs from its notes, notes that give a file's SHA-256 twice or not at all, or a tag
  on another commit: refused, nothing changes (a human looks).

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
    # Files of this run the release lacks but cannot get: its other files are of another build.
    left_out: tuple[str, ...] = ()


@dataclass(frozen=True)
class Extend:
    """A published release of this run's build lacks files of an optional platform this run has: add them."""

    release: Release
    files: tuple[str, ...]
    drafts: tuple[int, ...]


@dataclass(frozen=True)
class Create:
    """No published release exists: delete the drafts with the tag, then create it."""

    drafts: tuple[int, ...]


@dataclass(frozen=True)
class Refuse:
    """What exists on GitHub is not this release; nothing is changed."""

    problems: tuple[str, ...]


# What a round does.
type Decision = Done | Extend | Create | Refuse


def _repeated(names: Sequence[str]) -> list[str]:
    return sorted({name for name in names if names.count(name) > 1})


def uploaded_assets(release: Release) -> list[Asset]:
    """Return the release's files whose upload finished."""
    return [asset for asset in release.assets if asset.state == UPLOADED]


def _optional_names(request: ReleaseRequest) -> set[str]:
    return {name for group in request.optional for name in group}


def _file_set_problems(release: Release, request: ReleaseRequest) -> list[str]:
    """Return the required files the release lacks, the files of another kind it has, and those it has twice."""
    names = [asset.name for asset in release.assets]
    optional = _optional_names(request)
    built = set(request.digests)
    required = built - optional
    missing = sorted(required.difference(names))
    extra = sorted(set(names) - built - optional)
    problems = [f"the release {release.tag} lacks {name}" for name in missing]
    problems.extend(f"the release {release.tag} has {name}, which is not expected" for name in extra)
    twice = _repeated(names)
    problems.extend(f"the release {release.tag} has {name} twice" for name in twice)
    return problems


def _unfinished_problems(release: Release, request: ReleaseRequest) -> list[str]:
    """Return the files not fully uploaded, except those of an optional platform this run uploads again."""
    again = set(request.digests) & _optional_names(request)
    pending = [asset for asset in release.assets if asset.state != UPLOADED]
    kept = [asset for asset in pending if asset.name not in again]
    return [_unfinished(release.tag, asset) for asset in kept]


def _unfinished(tag: str, asset: Asset) -> str:
    return f"the release {tag} has {asset.name} in the state {asset.state}"


def _partial_platforms(release: Release, request: ReleaseRequest) -> list[str]:
    """Return the optional platforms this run lacks of which the release has some files, but not all."""
    names = {asset.name for asset in release.assets}
    built = set(request.digests)
    problems = []
    for group in request.optional:
        present = [name for name in group if name in names]
        whole = len(present) == len(group)
        if present and not whole and not built.intersection(group):
            listed = ", ".join(present)
            problems.append(f"the release {release.tag} has {listed} without the rest of its platform")
    return problems


def asset_problems(release: Release, request: ReleaseRequest) -> list[str]:
    """Return how a published release's files differ from what a release of the request may have."""
    return [
        *_file_set_problems(release, request),
        *_unfinished_problems(release, request),
        *_partial_platforms(release, request),
    ]


def files_to_add(release: Release, request: ReleaseRequest) -> tuple[str, ...]:
    """Return this run's files the release lacks or has not fully uploaded, in the request's order."""
    uploaded = {asset.name for asset in uploaded_assets(release)}
    return tuple(name for name in request.digests if name not in uploaded)


def _is_local(asset: Asset, digests: Mapping[str, str]) -> bool:
    """Return whether GitHub's SHA-256 of the file is the one of this run's file of that name."""
    local = digests.get(asset.name)
    return local is not None and asset.digest == DIGEST_PREFIX + local


def same_build(release: Release, request: ReleaseRequest) -> bool:
    """Return whether every uploaded file of the release is this run's file, by GitHub's SHA-256."""
    return all(_is_local(asset, request.digests) for asset in uploaded_assets(release))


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


def _published_decision(release: Release, drafts: tuple[int, ...], request: ReleaseRequest) -> Done | Extend:
    adding = files_to_add(release, request)
    if not adding:
        return Done(release, drafts)
    if same_build(release, request):
        return Extend(release, adding, drafts)
    return Done(release, drafts, left_out=adding)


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
        return _published_decision(published[0], drafts, request)
    return Create(drafts)
