"""The GitHub calls of a desktop release through `gh`, with `subprocess.run` faked (docs/ai/plans/m8.md, M8.5 tests)."""

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from types import MappingProxyType

import pytest
from release_desktop_classes import Asset, GitHubError, Release, ReleaseRequest
from release_desktop_gh import (
    API_TIMEOUT_S,
    CREATE_TIMEOUT_S,
    GhCli,
    create_command,
    edit_notes_command,
    parse_release,
    tag_target,
    upload_command,
)

# The commit of the release.
COMMIT = "abc1234def5678abc1234def5678abc1234def56"
# Another commit.
OTHER_COMMIT = "0123456789012345678901234567890123456789"
# The tag of the release.
TAG = "desktop-20261128-120509-abc1234"
# The repository.
REPOSITORY = "owner/name"
# The gh executable.
GH = "gh"
# The release to publish (two files stand in for the nine).
REQUEST = ReleaseRequest(
    tag=TAG,
    commit=COMMIT,
    title="Transcribe-UI 0.1.0+20261128.120509.abc1234",
    notes=Path("/release/notes.md"),
    files=(Path("/release/transcribe-ui-linux-x64-cli"), Path("/release/ffmpeg-9.1.tar.xz")),
    digests=MappingProxyType({}),
)


def _release(release_id: int, tag: str) -> dict[str, object]:
    return {"id": release_id, "tag_name": tag, "draft": False, "body": f"notes {release_id}", "assets": []}


class FakeRun:
    """Stands in for `subprocess.run`: records the commands and answers or raises as told."""

    def __init__(self, *, stdout: str = "", returncode: int = 0, error: Exception | None = None) -> None:
        """Answer with `stdout` and `returncode`, or raise `error`."""
        self.stdout = stdout
        self.returncode = returncode
        self.error = error
        self.commands: list[list[str]] = []
        self.timeouts: list[object] = []

    def __call__(self, command: Sequence[str], *, timeout: float, **_: object) -> subprocess.CompletedProcess[str]:
        """Record the command and its time limit; answer or raise."""
        self.commands.append(list(command))
        self.timeouts.append(timeout)
        if self.error is not None:
            raise self.error
        return subprocess.CompletedProcess(command, self.returncode, self.stdout, "HTTP 502: Bad Gateway")


def _gh(monkeypatch: pytest.MonkeyPatch, fake: FakeRun) -> GhCli:
    monkeypatch.setattr("subprocess.run", fake)
    return GhCli(GH, REPOSITORY)


def test_releases_of_every_page_with_the_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    """`--paginate --slurp` gives a list of pages; only the releases with the tag are kept, with their notes."""
    pages = [[_release(1, TAG), _release(2, "desktop-other")], [_release(3, TAG)]]
    fake = FakeRun(stdout=json.dumps(pages))
    found = _gh(monkeypatch, fake).releases(TAG)
    expected = [Release(number, TAG, draft=False, assets=(), body=f"notes {number}") for number in (1, 3)]
    assert found == expected
    assert fake.commands == [[GH, "api", "--paginate", "--slurp", f"repos/{REPOSITORY}/releases?per_page=100"]]


@pytest.mark.parametrize(
    ("fake", "message"),
    [
        (FakeRun(error=subprocess.TimeoutExpired("gh", API_TIMEOUT_S)), "did not finish"),
        (FakeRun(error=FileNotFoundError("gh")), "did not finish"),
        (FakeRun(returncode=1), r"failed \(exit 1\): HTTP 502"),
        (FakeRun(stdout="<html>"), "answered no JSON"),
    ],
)
def test_failed_calls_are_github_errors(monkeypatch: pytest.MonkeyPatch, fake: FakeRun, message: str) -> None:
    """A timeout, a gh that cannot start, a failed call or an answer that is no JSON is a `GitHubError`."""
    with pytest.raises(GitHubError, match=message):
        _gh(monkeypatch, fake).tag_commit(TAG)
    assert fake.timeouts == [API_TIMEOUT_S]


@pytest.mark.parametrize(
    ("fake", "message"),
    [
        (FakeRun(error=subprocess.TimeoutExpired("gh", CREATE_TIMEOUT_S)), "gh release create did not finish"),
        (FakeRun(returncode=1), r"gh release create failed \(exit 1\)"),
    ],
)
def test_a_failed_create_is_a_github_error(monkeypatch: pytest.MonkeyPatch, fake: FakeRun, message: str) -> None:
    """A create that fails or runs past its time limit is a `GitHubError`; the limit is the create's own."""
    with pytest.raises(GitHubError, match=message):
        _gh(monkeypatch, fake).create_release(REQUEST)
    assert fake.commands == [create_command(GH, REPOSITORY, REQUEST)]
    assert fake.timeouts == [CREATE_TIMEOUT_S]


def test_an_empty_answer_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """A DELETE answers nothing, which is no error."""
    fake = FakeRun(stdout="")
    _gh(monkeypatch, fake).delete_release(7)
    assert fake.commands == [[GH, "api", "--method", "DELETE", f"repos/{REPOSITORY}/releases/7"]]


def test_gh_answers_are_parsed() -> None:
    """A release from GitHub's JSON (no notes: empty), and a tag's commit among the matching refs (a prefix match)."""
    answer = {
        "id": 3,
        "tag_name": TAG,
        "draft": False,
        "body": None,
        "assets": [{"name": "a", "state": "uploaded", "digest": "sha256:00"}, {"name": "b", "state": "open"}],
    }
    assets = (Asset("a", "uploaded", "sha256:00"), Asset("b", "open"))
    assert parse_release(answer) == Release(3, TAG, draft=False, assets=assets)
    refs = [
        {"ref": f"refs/tags/{TAG}-2", "object": {"type": "commit", "sha": OTHER_COMMIT}},
        {"ref": f"refs/tags/{TAG}", "object": {"type": "commit", "sha": COMMIT}},
    ]
    assert tag_target(refs, TAG) == COMMIT
    assert tag_target(refs[:1], TAG) is None


def test_unexpected_gh_answers_are_errors() -> None:
    """An annotated tag or a release without its fields is an error, never a guess."""
    annotated = [{"ref": f"refs/tags/{TAG}", "object": {"type": "tag", "sha": COMMIT}}]
    with pytest.raises(GitHubError, match="not at a commit"):
        tag_target(annotated, TAG)
    with pytest.raises(GitHubError, match="where a Release was expected"):
        parse_release({"id": "3", "tag_name": TAG, "draft": False, "assets": []})


def test_the_create_command() -> None:
    """The release is created on the commit, marked as the latest release, with the notes from their file."""
    files = [str(path) for path in REQUEST.files]
    assert create_command(GH, REPOSITORY, REQUEST) == [
        GH,
        "release",
        "create",
        TAG,
        *files,
        "--repo",
        REPOSITORY,
        "--target",
        COMMIT,
        "--title",
        REQUEST.title,
        "--notes-file",
        str(REQUEST.notes),
        "--latest",
    ]


def test_adding_files_edits_the_notes_then_uploads(monkeypatch: pytest.MonkeyPatch) -> None:
    """The notes are replaced (nothing else: no latest flag), then only the named files uploaded, replacing a half one."""
    fake = FakeRun()
    gh = _gh(monkeypatch, fake)
    gh.edit_notes(REQUEST)
    gh.upload_files(REQUEST, ["ffmpeg-9.1.tar.xz"])
    edit = [GH, "release", "edit", TAG, "--repo", REPOSITORY, "--notes-file", str(REQUEST.notes)]
    upload = [GH, "release", "upload", TAG, "/release/ffmpeg-9.1.tar.xz", "--repo", REPOSITORY, "--clobber"]
    assert fake.commands == [edit, upload]
    assert (
        edit_notes_command(GH, REPOSITORY, REQUEST),
        upload_command(GH, REPOSITORY, REQUEST, ["ffmpeg-9.1.tar.xz"]),
    ) == (
        edit,
        upload,
    )
    assert fake.timeouts == [API_TIMEOUT_S, CREATE_TIMEOUT_S]


def test_a_failed_upload_is_a_github_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """An upload that fails is a `GitHubError`, which costs the publication a round."""
    with pytest.raises(GitHubError, match=r"gh release upload failed \(exit 1\)"):
        _gh(monkeypatch, FakeRun(returncode=1)).upload_files(REQUEST, ["transcribe-ui-linux-x64-cli"])
