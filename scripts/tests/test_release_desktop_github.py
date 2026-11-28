"""Publishing a desktop release so that re-runs converge, over a fake GitHub (docs/ai/plans/m8.md, M8.5 tests)."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

import pytest
from release_desktop_gh import create_command, parse_release, tag_target
from release_desktop_github import (
    CREATE_ROUNDS,
    PAUSES_S,
    Asset,
    Create,
    Done,
    GitHubError,
    Refuse,
    Release,
    ReleaseRequest,
    check_only,
    decide,
    publish,
)

# Hex digits of a SHA-1 commit hash.
SHA1_HEX = 40
# Hex digits of a SHA-256.
SHA256_HEX = 64
# The commit of the release.
COMMIT = "abc1234def5678abc1234def5678abc1234def56"
# Another commit.
OTHER_COMMIT = "0" * SHA1_HEX
# The tag of the release.
TAG = "desktop-20261128-abc1234"
# The FFmpeg source's file name.
SOURCE = "ffmpeg-9.1.tar.xz"
# The files of the release and their SHA-256 (two stand in for the nine).
DIGESTS = MappingProxyType({"transcribe-ui-linux-x64-cli": "a" * SHA256_HEX, SOURCE: "b" * SHA256_HEX})
# Other SHA-256 of the same files (another build).
OTHER_DIGESTS = MappingProxyType(dict.fromkeys(DIGESTS, "c" * SHA256_HEX))
# The release to publish.
REQUEST = ReleaseRequest(
    tag=TAG,
    commit=COMMIT,
    title="Transcribe-UI 0.1.0+20261128.abc1234",
    notes=Path("/release/notes.md"),
    files=tuple(Path("/release") / name for name in DIGESTS),
    digests=DIGESTS,
    prerelease=True,
)
# What a create does on the fake: publish, fail without a trace, fail leaving a draft, or
# publish and still report a failure.
PUBLISHES, FAILS, LEAVES_DRAFT, PUBLISHES_THEN_FAILS = "publishes", "fails", "leaves a draft", "publishes, then fails"
# The fake's record of a create.
CREATE = "create"
# The id the fake gives the first release it creates.
FIRST_CREATED_ID = 101


def _assets(digests: MappingProxyType[str, str]) -> tuple[Asset, ...]:
    return tuple(Asset(name, "uploaded", f"sha256:{digest}") for name, digest in digests.items())


def _published(release_id: int = 1, digests: MappingProxyType[str, str] = DIGESTS) -> Release:
    return Release(release_id, TAG, draft=False, assets=_assets(digests))


def _draft(release_id: int) -> Release:
    first = next(iter(DIGESTS))
    return Release(release_id, TAG, draft=True, assets=(Asset(first, "starter"),))


@dataclass
class FakeGitHub:
    """The releases of one repository; each create does the next of `creates`."""

    stored: list[Release] = field(default_factory=list)
    tag: str | None = None
    creates: list[str] = field(default_factory=list)
    failing_reads: int = 0
    # What GitHub reports as the SHA-256 of created files (None: the uploaded ones).
    reported_digests: MappingProxyType[str, str] | None = None
    calls: list[str] = field(default_factory=list)
    pauses: list[float] = field(default_factory=list)
    logged: list[str] = field(default_factory=list)

    def releases(self, tag: str) -> list[Release]:
        """Return the releases with the tag (after the planned read failures)."""
        if self.failing_reads:
            self.failing_reads -= 1
            msg = "HTTP 502"
            raise GitHubError(msg)
        return [release for release in self.stored if release.tag == tag]

    def tag_commit(self, tag: str) -> str | None:
        """Return the tag's commit."""
        assert tag == TAG
        return self.tag

    def delete_release(self, release_id: int) -> None:
        """Delete a release."""
        self.calls.append(f"delete {release_id}")
        self.stored = [release for release in self.stored if release.release_id != release_id]

    def create_release(self, request: ReleaseRequest) -> None:
        """Do what the next planned create does."""
        self.calls.append(CREATE)
        effect = self.creates.pop(0)
        new_id = FIRST_CREATED_ID - 1 + len(self.calls)
        if effect in {PUBLISHES, PUBLISHES_THEN_FAILS}:
            digests = self.reported_digests or MappingProxyType(dict(request.digests))
            self.stored.append(_published(new_id, digests))
            self.tag = request.commit
        if effect == LEAVES_DRAFT:
            self.stored.append(_draft(new_id))
        if effect != PUBLISHES:
            msg = f"upload failed ({effect})"
            raise GitHubError(msg)

    def publish(self) -> list[str]:
        """Publish the release on this fake; return the problems."""
        return publish(self, REQUEST, pause=self.pauses.append, log=self.logged.append)


@dataclass(frozen=True)
class Scenario:
    """What GitHub holds and does, and what a publication must then do."""

    github: FakeGitHub
    calls: tuple[str, ...]
    pauses: tuple[float, ...] = PAUSES_S[:1]
    problems: tuple[str, ...] = ()


def _keeps_failing() -> FakeGitHub:
    return FakeGitHub(creates=[FAILS for _ in range(CREATE_ROUNDS)])


def _unfinished() -> FakeGitHub:
    release = Release(1, TAG, draft=False, assets=(_assets(DIGESTS)[0], Asset(SOURCE, "open")))
    return FakeGitHub(stored=[release, _draft(9)], tag=COMMIT)


# The publication scenarios, by name (each builds a fresh fake).
SCENARIOS: Mapping[str, Callable[[], Scenario]] = MappingProxyType(
    {
        # The first run creates the release and finds it published with the expected files.
        "first run": lambda: Scenario(FakeGitHub(creates=[PUBLISHES]), (CREATE,)),
        # A draft of an upload that failed half-way is deleted, then the release is created again.
        "leftover draft": lambda: Scenario(FakeGitHub(stored=[_draft(7)], creates=[PUBLISHES]), ("delete 7", CREATE)),
        # A re-run of a released commit changes nothing (its files stay the earlier run's build).
        "re-run": lambda: Scenario(FakeGitHub(stored=[_published(digests=OTHER_DIGESTS)], tag=COMMIT), (), ()),
        # Drafts with the tag of a published release are leftovers too.
        "draft next to the release": lambda: Scenario(
            FakeGitHub(stored=[_published(), _draft(8)], tag=COMMIT), ("delete 8",), ()
        ),
        # A create that left a draft and failed is followed, after a pause, by a clean second create.
        "failed create": lambda: Scenario(
            FakeGitHub(creates=[LEAVES_DRAFT, PUBLISHES]),
            (CREATE, f"delete {FIRST_CREATED_ID}", CREATE),
            PAUSES_S[:2],
        ),
        # A create that published but reported a failure is not repeated: the next round finds it.
        "published despite an error": lambda: Scenario(FakeGitHub(creates=[PUBLISHES_THEN_FAILS]), (CREATE,)),
        # Every create fails: the job fails after the planned rounds and pauses.
        "create keeps failing": lambda: Scenario(
            _keeps_failing(),
            tuple(CREATE for _ in range(CREATE_ROUNDS)),
            PAUSES_S,
            (f"the release {TAG} is not published after {CREATE_ROUNDS} attempts",),
        ),
        # A GitHub error while reading costs a round, not the job.
        "failed read": lambda: Scenario(FakeGitHub(creates=[PUBLISHES], failing_reads=1), (CREATE,), PAUSES_S[:2]),
        # When GitHub cannot be read at all, nothing is created and the job fails.
        "unreadable": lambda: Scenario(
            FakeGitHub(failing_reads=CREATE_ROUNDS + 1),
            (),
            PAUSES_S,
            (f"GitHub could not be read after the last attempt to publish {TAG}",),
        ),
        # GitHub's SHA-256 of a file this run uploaded must equal the local one.
        "other bytes uploaded": lambda: Scenario(
            FakeGitHub(creates=[PUBLISHES], reported_digests=OTHER_DIGESTS),
            (CREATE,),
            problems=tuple(f"GitHub's SHA-256 of {name} differs from the uploaded file's" for name in DIGESTS),
        ),
        # A published release with a file not fully uploaded is refused and left alone, drafts too.
        "unfinished file": lambda: Scenario(
            _unfinished(), (), (), (f"the release {TAG} has {SOURCE} in the state open",)
        ),
    },
)


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_publication_converges(name: str) -> None:
    """Each scenario ends with the expected GitHub calls, pauses and problems."""
    scenario = SCENARIOS[name]()
    github = scenario.github
    assert tuple(github.publish()) == scenario.problems
    assert tuple(github.calls) == scenario.calls
    assert tuple(github.pauses) == scenario.pauses


def test_a_re_run_says_whose_files_stay() -> None:
    """A release published by an earlier run keeps that run's files, and the log says so."""
    github = FakeGitHub(stored=[_published(digests=OTHER_DIGESTS)], tag=COMMIT)
    assert not github.publish()
    assert any("earlier run" in line for line in github.logged)


@pytest.mark.parametrize(
    ("stored", "tag", "problem"),
    [
        ([], OTHER_COMMIT, f"the tag {TAG} points at {OTHER_COMMIT}, not at {COMMIT}"),
        ([_published(digests=MappingProxyType({"other": "a"}))], COMMIT, f"the release {TAG} lacks {SOURCE}"),
        (
            [_published(digests=MappingProxyType({"other": "a"}))],
            COMMIT,
            f"the release {TAG} has other, which is not expected",
        ),
        ([_published(), _published(2)], COMMIT, f"2 published releases have the tag {TAG}"),
    ],
)
def test_refusals(stored: list[Release], tag: str | None, problem: str) -> None:
    """A release of another file set or commit is refused."""
    decision = decide(stored, tag, REQUEST)
    assert isinstance(decision, Refuse)
    assert problem in decision.problems


def test_the_expected_release_is_done() -> None:
    """A published release of the commit with the expected files needs nothing more."""
    published = _published()
    assert decide([published], COMMIT, REQUEST) == Done(published, ())
    assert decide([], None, REQUEST) == Create(())


def test_a_dry_run_only_reads() -> None:
    """A pull request's run says what a publication would do and changes nothing."""
    github = FakeGitHub(stored=[_draft(5)])
    assert not check_only(github, REQUEST, github.logged.append)
    assert github.logged == [f"The release {TAG} would be created; it would delete the drafts [5]"]
    assert not github.calls


def test_gh_answers_are_parsed() -> None:
    """A release from GitHub's JSON, and a tag's commit among the matching refs (a prefix match)."""
    answer = {
        "id": 3,
        "tag_name": TAG,
        "draft": False,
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
    """The release is created on the commit, as a pre-release, with the notes from their file."""
    files = [str(path) for path in REQUEST.files]
    assert create_command("gh", "owner/name", REQUEST) == [
        "gh",
        "release",
        "create",
        TAG,
        *files,
        "--repo",
        "owner/name",
        "--target",
        COMMIT,
        "--title",
        REQUEST.title,
        "--notes-file",
        str(REQUEST.notes),
        "--prerelease",
    ]
