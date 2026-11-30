"""The GitHub calls of a desktop release, through the `gh` CLI (docs/ai/plans/m8.md §1 "Release", M8.5).

Used by `scripts/release_desktop.py`; implements `release_desktop_github.GitHub`. `gh` reads the
token from `GH_TOKEN`; every call has a time limit, and an answer of an unexpected shape is a
`GitHubError`, never a guess. Standard library only.
"""

import json
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from build_ffmpeg_steps import tool
from release_desktop_classes import Asset, GitHubError, Log, Release, ReleaseRequest
from release_desktop_github import check_only, publish

# Seconds a `gh api` call (or `gh release edit`) may take.
API_TIMEOUT_S = 60
# Seconds `gh release create` (uploads included: nine files, a few hundred MB) or `gh release upload` may take.
CREATE_TIMEOUT_S = 600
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
    body = fields.get("body")
    notes = body if isinstance(body, str) else ""
    return Release(release_id, _text(fields, "tag_name"), draft, assets, notes)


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
    """Return the `gh release create` command of the release (a draft, the uploads, then the publication).

    The release is marked as the latest one explicitly, rather than left to gh's and GitHub's defaults.
    """
    files = [str(path) for path in request.files]
    command = [gh, "release", "create", request.tag, *files, "--repo", repository]
    command += ["--target", request.commit, "--title", request.title]
    command += ["--notes-file", str(request.notes), "--latest"]
    return command


def edit_notes_command(gh: str, repository: str, request: ReleaseRequest) -> list[str]:
    """Return the `gh release edit` command that replaces the release's notes (nothing else changes)."""
    notes = ["--notes-file", str(request.notes)]
    return [gh, "release", "edit", request.tag, "--repo", repository, *notes]


def upload_command(gh: str, repository: str, request: ReleaseRequest, names: Sequence[str]) -> list[str]:
    """Return the `gh release upload` command of the named files of the request.

    `--clobber` replaces a file of the same name, which can only be a half-uploaded one: the
    publication uploads only files the release lacks or has not fully uploaded.
    """
    chosen = [path for path in request.files if path.name in names]
    files = [str(path) for path in chosen]
    return [gh, "release", "upload", request.tag, *files, "--repo", repository, "--clobber"]


def finished(command: Sequence[str], what: str, *, timeout_s: float, capture: bool) -> str:
    """Run a gh command; return its standard output ("" when not captured, so it shows in the log).

    Raises:
        GitHubError: It could not be started, ran past `timeout_s` (it was killed) or failed.
    """
    try:
        completed = subprocess.run(
            command,
            capture_output=capture,
            encoding="utf-8",
            timeout=timeout_s,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as error:
        msg = f"{what} did not finish: {error}"
        raise GitHubError(msg) from error
    if completed.returncode:
        stderr = (completed.stderr or "").strip()
        msg = f"{what} failed (exit {completed.returncode}): {stderr}"
        raise GitHubError(msg)
    return completed.stdout or ""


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
        finished(command, "gh release create", timeout_s=CREATE_TIMEOUT_S, capture=False)

    def edit_notes(self, request: ReleaseRequest) -> None:
        """Replace the published release's notes with the request's (its latest mark and title stay).

        Raises:
            GitHubError: gh failed or did not finish in time.
        """
        command = edit_notes_command(self.gh, self.repository, request)
        finished(command, "gh release edit", timeout_s=API_TIMEOUT_S, capture=True)

    def upload_files(self, request: ReleaseRequest, names: Sequence[str]) -> None:
        """Upload the named files to the published release with `gh release upload`, its output in the log.

        Raises:
            GitHubError: gh failed or did not finish in time (it was killed; a file may be half-uploaded).
        """
        sys.stdout.flush()
        command = upload_command(self.gh, self.repository, request, names)
        finished(command, "gh release upload", timeout_s=CREATE_TIMEOUT_S, capture=False)

    def _api(self, arguments: Sequence[str]) -> object:
        """Return the JSON answer of `gh api` (None for an empty one).

        Raises:
            GitHubError: The call failed, timed out or answered no JSON.
        """
        what = f"gh api {' '.join(arguments)}"
        command = [self.gh, "api", *arguments]
        answer = finished(command, what, timeout_s=API_TIMEOUT_S, capture=True)
        if not answer.strip():
            return None
        try:
            return json.loads(answer)
        except json.JSONDecodeError as error:
            msg = f"{what} answered no JSON: {error}"
            raise GitHubError(msg) from error


def run_on_github(repository: str, request: ReleaseRequest, *, dry_run: bool, log: Log) -> list[str]:
    """Publish the release through `gh` (with `dry_run`, only say what would be done); return the problems."""
    try:
        github = GhCli(tool("gh"), repository)
    except FileNotFoundError as error:
        return [str(error)]
    if dry_run:
        return check_only(github, request, pause=time.sleep, log=log)
    return publish(github, request, pause=time.sleep, log=log)
