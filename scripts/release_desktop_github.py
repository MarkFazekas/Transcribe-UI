"""Publishing a desktop release on GitHub so that a re-run converges (docs/ai/plans/m8.md §1 "Release", M8.5).

Used by `scripts/release_desktop.py publish`. Each round reads the releases with the tag (drafts
included) and the tag itself, and decides:

- a published release with exactly the expected files (all uploaded), on a tag of the commit,
  where GitHub's SHA-256 of every file equals the one its notes state: done, nothing changes (a
  re-run or a dispatch of a released commit keeps the files published first); drafts with the
  tag are deleted;
- no published release: every draft with the tag (left by an upload that failed or was killed
  half-way) is deleted, and the release is created again (`gh release create`: a draft, the
  uploads, then the publication, which creates the tag on the commit, or reuses a tag of the
  commit left without a release: gh deletes a release whose publication reported an error);
- a published release with another file set, a file not fully uploaded, a SHA-256 that differs
  from its notes, notes that give a file's SHA-256 twice or not at all, or a tag on another
  commit: refused, nothing changes (a human looks).

The tag's format comes from `build_desktop.py` of the released commit itself, so a run never
meets a release of its own commit under an older format of the tag.

A failed round (a GitHub error, a create that failed or timed out, or an uploaded file GitHub
gives no SHA-256 of yet, which it may fill in a little after the upload) is followed by a pause
and a new round, which starts from what GitHub then shows, so a create that succeeded on GitHub
but reported a failure is not repeated; when the last round still fails, the job fails with its
error. A dry run reads with the same rounds and pauses. Worst case
of a publication: 3 x (2 reads x 60 s + 600 s create) + 100 s of pauses + 2 x 60 s, about 40
minutes plus 60 s per draft deleted (the publish job allows 75). Standard library only.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial

from release_desktop_classes import Asset, GitHub, GitHubError, Log, Pause, Release, ReleaseRequest
from release_desktop_notes import published_checksums

# Rounds that may create the release; after the last one a final round only reads the result.
CREATE_ROUNDS = 3
# Seconds to wait after each create round before reading GitHub again.
PAUSES_S = (10, 30, 60)
# The state of a release asset whose upload finished.
UPLOADED = "uploaded"
# The prefix of a SHA-256 digest in GitHub's asset description.
DIGEST_PREFIX = "sha256:"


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


class PendingDigestError(GitHubError):
    """GitHub gives no SHA-256 of an uploaded file yet; a later round reads it again."""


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
    uploaded = [asset for asset in release.assets if asset.state == UPLOADED]
    found = [_integrity_problem(asset, stated) for asset in uploaded]
    problems.extend(problem for problem in found if problem is not None)
    return [f"the release {release.tag}: {problem}" for problem in problems]


def unverified_files(release: Release) -> list[str]:
    """Return the uploaded files GitHub gives no SHA-256 of (yet)."""
    uploaded = [asset for asset in release.assets if asset.state == UPLOADED]
    return [asset.name for asset in uploaded if asset.digest is None]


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
        problems.extend(integrity_problems(published[0]))
    if problems:
        return Refuse(tuple(problems))
    if published:
        return Done(published[0], drafts)
    return Create(drafts)


def read_and_decide(github: GitHub, request: ReleaseRequest) -> Decision:
    """Read the releases with the tag and the tag itself; return what to do.

    Raises:
        GitHubError: A GitHub call failed.
        PendingDigestError: The release is done but GitHub gives no SHA-256 of a file yet.
    """
    releases = github.releases(request.tag)
    decision = decide(releases, github.tag_commit(request.tag), request)
    if isinstance(decision, Done):
        pending = unverified_files(decision.release)
        if pending:
            msg = f"GitHub gives no SHA-256 of {', '.join(pending)} yet, so it cannot be checked against the notes"
            raise PendingDigestError(msg)
    return decision


def log_rebuilt_files(release: Release, request: ReleaseRequest, log: Log) -> None:
    """Log the files whose local build differs from the published one (a re-run builds new bytes)."""
    differing = []
    for asset in release.assets:
        local = request.digests.get(asset.name, "")
        if asset.digest != DIGEST_PREFIX + local:
            differing.append(asset.name)
    if differing:
        names = ", ".join(differing)
        log(f"Published by an earlier run; the files stay, this run's build of these differs: {names}")


def describe(decision: Done | Create, tag: str) -> str:
    """Return what a round would do, for a dry run."""
    drafts = ""
    if decision.drafts:
        drafts = f"; it would delete the drafts {list(decision.drafts)}"
    if isinstance(decision, Done):
        return f"The release {tag} is already published with the expected files{drafts}"
    return f"The release {tag} would be created{drafts}"


def run_round(github: GitHub, request: ReleaseRequest, *, may_create: bool, log: Log) -> list[str] | None:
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
        log_rebuilt_files(decision.release, request, log)
        return []
    if not may_create:
        return [f"the release {request.tag} is not published after {CREATE_ROUNDS} attempts"]
    log(f"Creating the release {request.tag}")
    github.create_release(request)
    return None


def check_round(github: GitHub, request: ReleaseRequest, *, log: Log, **_: object) -> list[str]:
    """Read GitHub and say what a publication would do, changing nothing; return the problems (a refusal).

    It takes (and ignores) the round's `may_create`, like `run_round`.

    Raises:
        GitHubError: A GitHub call failed.
    """
    decision = read_and_decide(github, request)
    if isinstance(decision, Refuse):
        return list(decision.problems)
    log(describe(decision, request.tag))
    return []


# One round, called with `may_create`: its final problems, or None for another round.
type RoundAction = Callable[..., list[str] | None]


def _rounds(action: RoundAction, tag: str, *, pause: Pause, log: Log) -> list[str]:
    """Run rounds until one gives its final problems; pause after each round that may create."""
    failure = "no round ran"
    for attempt in range(CREATE_ROUNDS + 1):
        may_create = attempt < CREATE_ROUNDS
        try:
            outcome = action(may_create=may_create)
        except GitHubError as error:
            failure = str(error)
            log(f"Round {attempt + 1} failed: {failure}")
            outcome = None
        if outcome is not None:
            return outcome
        if may_create:
            pause(PAUSES_S[attempt])
    return [f"the last round for {tag} failed: {failure}"]


def check_only(github: GitHub, request: ReleaseRequest, *, pause: Pause, log: Log) -> list[str]:
    """Say what a publication would do, changing nothing; a failed read is retried like a publication's."""
    action = partial(check_round, github, request, log=log)
    return _rounds(action, request.tag, pause=pause, log=log)


def publish(github: GitHub, request: ReleaseRequest, *, pause: Pause, log: Log) -> list[str]:
    """Publish the release so that it ends up published with exactly the expected files; return the problems."""
    action = partial(run_round, github, request, log=log)
    return _rounds(action, request.tag, pause=pause, log=log)
