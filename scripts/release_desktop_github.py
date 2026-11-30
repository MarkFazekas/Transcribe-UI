"""Publishing a desktop release on GitHub so that a re-run converges (docs/ai/plans/m8.md §1 "Release", M8.5).

Used by `scripts/release_desktop.py publish`. Each round reads the releases with the tag (drafts
included) and the tag itself, and does what `release_desktop_decide.py` decides: nothing (the
release is published; files this run has that it lacks are only named in a warning), create the
release after deleting the drafts with the tag, or refuse (a human looks). A create is
`gh release create`: a draft, the uploads, then the publication, which creates the tag on the
commit, or reuses a tag of the commit left without a release (gh deletes a release whose
publication reported an error). A published release is never changed.

The tag's format comes from `build_desktop.py` of the released commit itself, so a run never
meets a release of its own commit under an older format of the tag.

A failed round (a GitHub error, a create that failed or timed out, or an uploaded file GitHub
gives no SHA-256 of yet, which it may fill in a little after the upload) is followed by a pause
and a new round, which starts from what GitHub then shows, so a create that succeeded on GitHub
but reported a failure is not repeated; when the last round still fails, the job fails with its
error. A dry run reads with the same rounds and pauses. Worst case of a publication: 3 x (2
reads x 60 s + 600 s create) + 100 s of pauses + 2 x 60 s, about 40 minutes plus 60 s per draft
deleted (the publish job allows 75). Standard library only.
"""

from collections.abc import Callable
from functools import partial

from release_desktop_classes import GitHub, GitHubError, Log, Pause, Release, ReleaseRequest
from release_desktop_decide import DIGEST_PREFIX, Create, Decision, Done, Refuse, decide, unverified_files

# Rounds that may create the release; after the last one a final round only reads the result.
CREATE_ROUNDS = 3
# Seconds to wait after each create round before reading GitHub again.
PAUSES_S = (10, 30, 60)


class PendingDigestError(GitHubError):
    """GitHub gives no SHA-256 of an uploaded file yet; a later round reads it again."""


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
        local = request.digests.get(asset.name)
        if local is not None and asset.digest != DIGEST_PREFIX + local:
            differing.append(asset.name)
    if differing:
        names = ", ".join(differing)
        log(f"Published by an earlier run; the files stay, this run's build of these differs: {names}")


def left_out_warning(decision: Done) -> str:
    """Return the warning about files this run built that the published release lacks."""
    names = ", ".join(decision.left_out)
    return f"This run built {names}; the published release is left unchanged"


def describe(decision: Done | Create, tag: str) -> str:
    """Return what a round would do, for a dry run."""
    drafts = ""
    if decision.drafts:
        drafts = f"; it would delete the drafts {list(decision.drafts)}"
    if isinstance(decision, Done):
        left_out = f". {left_out_warning(decision)}" if decision.left_out else ""
        return f"The release {tag} is already published with the expected files{drafts}{left_out}"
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
        if decision.left_out:
            log(f"::warning::{left_out_warning(decision)}")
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
