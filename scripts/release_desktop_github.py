"""Publishing a desktop release on GitHub so that a re-run converges (docs/ai/plans/m8.md §1 "Release", M8.5).

Used by `scripts/release_desktop.py publish`. Each round reads the releases with the tag (drafts
included) and the tag itself, and decides:

- a published release with exactly the expected files (all uploaded), on a tag of the commit:
  done, nothing changes (a re-run or a dispatch of a released commit); drafts with the tag are
  deleted;
- no published release: every draft with the tag (left by an upload that failed or was killed
  half-way) is deleted, and the release is created again (`gh release create`: a draft, the
  uploads, then the publication, which creates the tag on the commit, or reuses a tag of the
  commit left without a release: gh deletes a release whose publication reported an error);
- a published release with another file set, a file not fully uploaded, or a tag on another
  commit: refused, nothing changes (a human looks).

A failed round (a GitHub error, a create that failed or timed out) is followed by a pause and a
new round, which starts from what GitHub then shows, so a create that succeeded on GitHub but
reported a failure is not repeated. When this run created the release, the files' SHA-256 as
GitHub reports them must equal the local ones. Standard library only.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

# Rounds that may create the release; after the last one a final round only reads the result.
CREATE_ROUNDS = 3
# Seconds to wait after each create round before reading GitHub again.
PAUSES_S = (10, 30, 60)
# The state of a release asset whose upload finished.
UPLOADED = "uploaded"
# The prefix of a SHA-256 digest in GitHub's asset description.
DIGEST_PREFIX = "sha256:"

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
    prerelease: bool


@dataclass(frozen=True)
class Done:
    """A published release with the expected files exists; the drafts with its tag are deleted."""

    release: Release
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
type Decision = Done | Create | Refuse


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


def _repeated(names: Sequence[str]) -> list[str]:
    return sorted({name for name in names if names.count(name) > 1})


def _unfinished(tag: str, asset: Asset) -> str:
    return f"the release {tag} has {asset.name} in the state {asset.state}"


def asset_problems(release: Release, expected: Sequence[str]) -> list[str]:
    """Return how a published release's files differ from the expected ones."""
    names = [asset.name for asset in release.assets]
    missing = sorted(set(expected) - set(names))
    extra = sorted(set(names) - set(expected))
    tag = release.tag
    problems = [f"the release {tag} lacks {name}" for name in missing]
    problems.extend(f"the release {tag} has {name}, which is not expected" for name in extra)
    twice = _repeated(names)
    problems.extend(f"the release {tag} has {name} twice" for name in twice)
    unfinished = [asset for asset in release.assets if asset.state != UPLOADED]
    problems.extend(_unfinished(tag, asset) for asset in unfinished)
    return problems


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
        problems.extend(asset_problems(published[0], list(request.digests)))
    if problems:
        return Refuse(tuple(problems))
    if published:
        return Done(published[0], drafts)
    return Create(drafts)


def read_and_decide(github: GitHub, request: ReleaseRequest) -> Decision:
    """Read the releases with the tag and the tag itself; return what to do.

    Raises:
        GitHubError: A GitHub call failed.
    """
    releases = github.releases(request.tag)
    return decide(releases, github.tag_commit(request.tag), request)


def digest_problems(release: Release, request: ReleaseRequest, *, created_here: bool, log: Log) -> list[str]:
    """Compare the published files' SHA-256 with the local ones.

    A difference is a problem only when this run created the release; one published by an
    earlier run keeps that run's files (a re-run builds new ones).
    """
    differing = []
    for asset in release.assets:
        if asset.digest is None:
            log(f"GitHub gives no SHA-256 of {asset.name}")
        elif asset.digest != DIGEST_PREFIX + request.digests[asset.name]:
            differing.append(asset.name)
    if not differing:
        return []
    if created_here:
        return [f"GitHub's SHA-256 of {name} differs from the uploaded file's" for name in differing]
    log(f"Published by an earlier run, with that run's build of: {', '.join(differing)}")
    return []


def describe(decision: Done | Create, tag: str) -> str:
    """Return what a round would do, for a dry run."""
    drafts = ""
    if decision.drafts:
        drafts = f"; it would delete the drafts {list(decision.drafts)}"
    if isinstance(decision, Done):
        return f"The release {tag} is already published with the expected files{drafts}"
    return f"The release {tag} would be created{drafts}"


@dataclass
class Progress:
    """What the rounds of one publication did so far."""

    # Whether a create was started (it may have succeeded on GitHub even when it reported a failure).
    created: bool = False


def run_round(
    github: GitHub, request: ReleaseRequest, progress: Progress, *, may_create: bool, log: Log
) -> list[str] | None:
    """Do one round; return the final problems (empty: published), or None when another round is needed.

    Raises:
        GitHubError: A GitHub call failed.
    """
    decision = read_and_decide(github, request)
    if isinstance(decision, Refuse):
        return list(decision.problems)
    for draft in decision.drafts:
        log(f"Deleting the draft release {draft} with the tag {request.tag}")
        github.delete_release(draft)
    if isinstance(decision, Done):
        log(f"The release {request.tag} is published with the expected files")
        return digest_problems(decision.release, request, created_here=progress.created, log=log)
    if not may_create:
        return [f"the release {request.tag} is not published after {CREATE_ROUNDS} attempts"]
    log(f"Creating the release {request.tag}")
    progress.created = True
    github.create_release(request)
    return None


def check_only(github: GitHub, request: ReleaseRequest, log: Log) -> list[str]:
    """Read GitHub and say what a publication would do, changing nothing; return the problems (a refusal).

    Raises:
        GitHubError: A GitHub call failed.
    """
    decision = read_and_decide(github, request)
    if isinstance(decision, Refuse):
        return list(decision.problems)
    log(describe(decision, request.tag))
    return []


def publish(github: GitHub, request: ReleaseRequest, *, pause: Pause, log: Log) -> list[str]:
    """Publish the release so that it ends up published with exactly the expected files; return the problems."""
    progress = Progress()
    for attempt in range(CREATE_ROUNDS + 1):
        may_create = attempt < CREATE_ROUNDS
        try:
            outcome = run_round(github, request, progress, may_create=may_create, log=log)
        except GitHubError as error:
            log(f"Round {attempt + 1} failed: {error}")
            outcome = None
        if outcome is not None:
            return outcome
        if may_create:
            pause(PAUSES_S[attempt])
    return [f"GitHub could not be read after the last attempt to publish {request.tag}"]
