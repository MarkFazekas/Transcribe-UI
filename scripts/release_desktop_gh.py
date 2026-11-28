"""The GitHub calls of a desktop release, through the `gh` CLI (docs/ai/plans/m8.md §1 "Release", M8.5).

Used by `scripts/release_desktop.py`; implements `release_desktop_github.GitHub`. `gh` reads the
token from `GH_TOKEN`; every call has a time limit, and an answer of an unexpected shape is a
`GitHubError`, never a guess. Standard library only.
"""

import json
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from release_desktop_github import Asset, GitHubError, Release, ReleaseRequest

# Seconds a `gh api` call may take.
API_TIMEOUT_S = 120
# Seconds `gh release create` may take, uploads included (nine files, a few hundred MB).
CREATE_TIMEOUT_S = 900
# Releases per page when listing.
PAGE_SIZE = 100


class UnexpectedAnswerError(GitHubError):
    """GitHub answered something of another shape than expected."""

    def __init__(self, answer: object, expected: type) -> None:
        """Name the answer and the type expected instead."""
        super().__init__(f"GitHub answered {answer!r} where a {expected.__name__} was expected")


def _mapping(answer: object) -> Mapping[str, object]:
    if not isinstance(answer, dict):
        raise UnexpectedAnswerError(answer, dict)
    return answer


def _list(answer: object) -> list[object]:
    if not isinstance(answer, list):
        raise UnexpectedAnswerError(answer, list)
    return answer


def _text(fields: Mapping[str, object], key: str) -> str:
    found = fields.get(key)
    if not isinstance(found, str):
        raise UnexpectedAnswerError(found, str)
    return found


def parse_asset(answer: object) -> Asset:
    """Return a release asset from GitHub's JSON (its digest None when GitHub gives none).

    Raises:
        GitHubError: It is not an asset.
    """
    fields = _mapping(answer)
    digest = fields.get("digest")
    if not isinstance(digest, str):
        digest = None
    return Asset(_text(fields, "name"), _text(fields, "state"), digest)


def parse_release(answer: object) -> Release:
    """Return a release from GitHub's JSON.

    Raises:
        GitHubError: It is not a release.
    """
    fields = _mapping(answer)
    release_id, draft = fields.get("id"), fields.get("draft")
    if not isinstance(release_id, int) or not isinstance(draft, bool):
        raise UnexpectedAnswerError(answer, Release)
    listed = _list(fields.get("assets"))
    assets = tuple(parse_asset(asset) for asset in listed)
    return Release(release_id, _text(fields, "tag_name"), draft, assets)


def tag_target(refs: object, tag: str) -> str | None:
    """Return the commit of the tag among GitHub's matching refs, or None when the tag is not there.

    Raises:
        GitHubError: The tag points at no commit (an annotated tag; the release makes lightweight ones).
    """
    wanted = f"refs/tags/{tag}"
    for ref in _list(refs):
        fields = _mapping(ref)
        if fields.get("ref") != wanted:
            continue
        target = _mapping(fields.get("object"))
        if target.get("type") != "commit":
            msg = f"the tag {tag} points at a {target.get('type')!r}, not at a commit"
            raise GitHubError(msg)
        return _text(target, "sha")
    return None


def create_command(gh: str, repository: str, request: ReleaseRequest) -> list[str]:
    """Return the `gh release create` command of the release (a draft, the uploads, then the publication)."""
    files = [str(path) for path in request.files]
    command = [gh, "release", "create", request.tag, *files, "--repo", repository]
    command += ["--target", request.commit, "--title", request.title]
    command += ["--notes-file", str(request.notes)]
    if request.prerelease:
        command.append("--prerelease")
    return command


@dataclass(frozen=True)
class GhCli:
    """The GitHub calls through the `gh` CLI."""

    gh: str
    # `<owner>/<name>`.
    repository: str

    def releases(self, tag: str) -> list[Release]:
        """Return every release with the tag, drafts included (the token needs `contents: write` to see drafts)."""
        listing = f"repos/{self.repository}/releases?per_page={PAGE_SIZE}"
        pages = self._api(["--paginate", "--slurp", listing])
        listed = [release for page in _list(pages) for release in _list(page)]
        found = [parse_release(release) for release in listed]
        return [release for release in found if release.tag == tag]

    def tag_commit(self, tag: str) -> str | None:
        """Return the commit the tag points at, or None when there is no such tag."""
        refs = self._api([f"repos/{self.repository}/git/matching-refs/tags/{tag}"])
        return tag_target(refs, tag)

    def delete_release(self, release_id: int) -> None:
        """Delete a release (a draft, which has no tag to delete)."""
        release = f"repos/{self.repository}/releases/{release_id}"
        self._api(["--method", "DELETE", release])

    def create_release(self, request: ReleaseRequest) -> None:
        """Create the release with `gh release create`, its output in the log.

        Raises:
            GitHubError: gh failed or did not finish in time (it was killed; a draft may be left).
        """
        sys.stdout.flush()
        command = create_command(self.gh, self.repository, request)
        try:
            completed = subprocess.run(command, timeout=CREATE_TIMEOUT_S, check=False)
        except subprocess.TimeoutExpired as error:
            msg = f"gh release create took longer than {CREATE_TIMEOUT_S} s"
            raise GitHubError(msg) from error
        if completed.returncode:
            msg = f"gh release create failed (exit {completed.returncode})"
            raise GitHubError(msg)

    def _api(self, arguments: Sequence[str]) -> object:
        """Return the JSON answer of `gh api` (None for an empty one).

        Raises:
            GitHubError: The call failed, timed out or answered no JSON.
        """
        shown = " ".join(arguments)
        command = [self.gh, "api", *arguments]
        try:
            completed = subprocess.run(
                command, capture_output=True, encoding="utf-8", timeout=API_TIMEOUT_S, check=False
            )
        except subprocess.TimeoutExpired as error:
            msg = f"gh api {shown} took longer than {API_TIMEOUT_S} s"
            raise GitHubError(msg) from error
        if completed.returncode:
            msg = f"gh api {shown} failed (exit {completed.returncode}): {completed.stderr.strip()}"
            raise GitHubError(msg)
        if not completed.stdout.strip():
            return None
        try:
            return json.loads(completed.stdout)
        except json.JSONDecodeError as error:
            msg = f"gh api {shown} answered no JSON: {error}"
            raise GitHubError(msg) from error
