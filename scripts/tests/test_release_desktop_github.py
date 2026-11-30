"""Publishing a desktop release so that re-runs converge, over a fake GitHub (docs/ai/plans/m8.md, M8.5 tests)."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from types import MappingProxyType

import pytest
from release_desktop_classes import Asset, GitHubError, Release, ReleaseRequest
from release_desktop_decide import Create, Done, Extend, Refuse, decide
from release_desktop_github import CREATE_ROUNDS, PAUSES_S, check_only, publish
from release_desktop_notes import Download, downloads_table

# Hex digits of a SHA-1 commit hash.
SHA1_HEX = 40
# Hex digits of a SHA-256.
SHA256_HEX = 64
# The commit of the release.
COMMIT = "abc1234def5678abc1234def5678abc1234def56"
# Another commit.
OTHER_COMMIT = "0" * SHA1_HEX
# The tag of the release.
TAG = "desktop-20261128-120509-abc1234"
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
    title="Transcribe-UI 0.1.0+20261128.120509.abc1234",
    notes=Path("/release/notes.md"),
    files=tuple(Path("/release") / name for name in DIGESTS),
    digests=DIGESTS,
)
# The files of a platform a release may lack (macOS, Apple silicon).
MACOS = ("transcribe-ui-macos-arm64-gui.dmg", "transcribe-ui-macos-arm64-cli")
# The release's files with those of the optional platform.
FULL_DIGESTS = MappingProxyType({**DIGESTS, MACOS[0]: "d" * SHA256_HEX, MACOS[1]: "e" * SHA256_HEX})
# A run whose macOS leg delivered nothing: the release may lack the platform.
PARTIAL = replace(REQUEST, optional=(MACOS,))
# A run with the macOS files too (a re-run of the failed leg).
FULL = replace(PARTIAL, files=tuple(Path("/release") / name for name in FULL_DIGESTS), digests=FULL_DIGESTS)
# What a create does on the fake: publish; fail without a trace; fail leaving a draft; publish
# and still report a failure; or leave the tag without a release and fail (gh deletes a release
# whose publication reported an error).
PUBLISHES, FAILS, LEAVES_DRAFT, PUBLISHES_THEN_FAILS = "publishes", "fails", "leaves a draft", "publishes, then fails"
# See above.
LEAVES_TAG = "leaves the tag"
# The fake's record of a create.
CREATE = "create"
# The fake's record of a replacement of the notes.
EDIT_NOTES = "edit notes"
# The fake's record of an upload of the macOS files.
UPLOAD_MACOS = f"upload {', '.join(MACOS)}"
# What an upload does on the fake: upload every file, or leave the first one half-uploaded and fail.
UPLOADS, HALF_UPLOADS = "uploads", "half uploads"
# The id the fake gives the first release it creates.
FIRST_CREATED_ID = 101


def _notes(digests: Mapping[str, str]) -> str:
    """Return release notes whose table of downloads states the SHA-256."""
    rows = [Download(name, digest) for name, digest in digests.items()]
    return f"Transcribe-UI\n\n{downloads_table(rows)}\n"


def _published(
    release_id: int = 1,
    digests: Mapping[str, str] = DIGESTS,
    stated: Mapping[str, str] | None = None,
) -> Release:
    """Return a published release whose files have `digests` and whose notes state `stated` (default: the same)."""
    assets = tuple(Asset(name, "uploaded", f"sha256:{digest}") for name, digest in digests.items())
    return Release(release_id, TAG, draft=False, assets=assets, body=_notes(digests if stated is None else stated))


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
    # Reads of the release that still show no SHA-256 of its files (GitHub fills them in a little later).
    pending_reads: int = 0
    # What GitHub reports as the SHA-256 of created files (None: the uploaded ones).
    reported_digests: Mapping[str, str] | None = None
    # What each upload does (`UPLOADS`, `HALF_UPLOADS` or `FAILS`).
    uploads: list[str] = field(default_factory=list)
    request: ReleaseRequest = REQUEST
    calls: list[str] = field(default_factory=list)
    pauses: list[float] = field(default_factory=list)
    logged: list[str] = field(default_factory=list)

    def releases(self, tag: str) -> list[Release]:
        """Return the releases with the tag (after the planned read failures)."""
        if self.failing_reads:
            self.failing_reads -= 1
            msg = "HTTP 502"
            raise GitHubError(msg)
        found = [release for release in self.stored if release.tag == tag]
        if found and self.pending_reads:
            self.pending_reads -= 1
            return [_without_digests(release) for release in found]
        return found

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
            reported = self.reported_digests or request.digests
            self.stored.append(_published(new_id, reported, request.digests))
        if effect in {PUBLISHES, PUBLISHES_THEN_FAILS, LEAVES_TAG}:
            self.tag = request.commit
        if effect == LEAVES_DRAFT:
            self.stored.append(_draft(new_id))
        if effect != PUBLISHES:
            msg = f"upload failed ({effect})"
            raise GitHubError(msg)

    def edit_notes(self, request: ReleaseRequest) -> None:
        """Give the published release notes stating the request's files."""
        self.calls.append(EDIT_NOTES)
        self._replace_published(lambda release: replace(release, body=_notes(request.digests)))

    def upload_files(self, request: ReleaseRequest, names: Sequence[str]) -> None:
        """Do what the next planned upload does: each named file replaces any of the same name."""
        self.calls.append(f"upload {', '.join(names)}")
        effect = self.uploads.pop(0)
        if effect == FAILS:
            msg = "upload failed"
            raise GitHubError(msg)
        states = {names[0]: "open"} if effect == HALF_UPLOADS else dict.fromkeys(names, "uploaded")
        added = tuple(Asset(name, state, f"sha256:{request.digests[name]}") for name, state in states.items())
        self._replace_published(partial(_with_assets, added=added))
        if effect == HALF_UPLOADS:
            msg = "upload killed"
            raise GitHubError(msg)

    def publish(self) -> list[str]:
        """Publish the release on this fake; return the problems."""
        return publish(self, self.request, pause=self.pauses.append, log=self.logged.append)

    def check(self) -> list[str]:
        """Run a dry run on this fake; return the problems."""
        return check_only(self, self.request, pause=self.pauses.append, log=self.logged.append)

    def published_files(self) -> dict[str, str | None]:
        """Return the published release's files and GitHub's SHA-256 of each."""
        published = [release for release in self.stored if not release.draft]
        assert len(published) == 1
        return {asset.name: asset.digest for asset in published[0].assets}

    def _replace_published(self, change: Callable[[Release], Release]) -> None:
        self.stored = [release if release.draft else change(release) for release in self.stored]


def _with_assets(release: Release, added: tuple[Asset, ...]) -> Release:
    """Return the release with the added files, each replacing any of the same name."""
    names = {asset.name for asset in added}
    kept = tuple(asset for asset in release.assets if asset.name not in names)
    return replace(release, assets=(*kept, *added))


@dataclass(frozen=True)
class Scenario:
    """What GitHub holds and does, and what a publication must then do."""

    github: FakeGitHub
    calls: tuple[str, ...]
    pauses: tuple[float, ...] = PAUSES_S[:1]
    problems: tuple[str, ...] = ()


def _differs(name: str) -> str:
    return f"the release {TAG}: GitHub's SHA-256 of {name} differs from the one in the notes"


def _keeps_failing() -> Scenario:
    return Scenario(
        FakeGitHub(creates=[FAILS for _ in range(CREATE_ROUNDS)]),
        tuple(CREATE for _ in range(CREATE_ROUNDS)),
        PAUSES_S,
        (f"the release {TAG} is not published after {CREATE_ROUNDS} attempts",),
    )


def _unfinished() -> Scenario:
    first, _ = _published().assets
    release = Release(1, TAG, draft=False, assets=(first, Asset(SOURCE, "open")), body=_notes(DIGESTS))
    github = FakeGitHub(stored=[release, _draft(9)], tag=COMMIT)
    return Scenario(github, (), (), (f"the release {TAG} has {SOURCE} in the state open",))


def _without_digests(release: Release) -> Release:
    assets = tuple(Asset(asset.name, asset.state) for asset in release.assets)
    return Release(release.release_id, release.tag, release.draft, assets, release.body)


def _unverifiable() -> Scenario:
    github = FakeGitHub(stored=[_without_digests(_published())], tag=COMMIT)
    names = ", ".join(DIGESTS)
    problem = f"the last round for {TAG} failed: GitHub gives no SHA-256 of {names} yet, so it cannot be checked against the notes"
    return Scenario(github, (), PAUSES_S, (problem,))


def _partial_release(uploads: list[str]) -> FakeGitHub:
    """Return GitHub with the release published without the macOS files, and a run that has them."""
    return FakeGitHub(stored=[_published()], tag=COMMIT, uploads=uploads, request=FULL)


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
        # A tag of the commit without a release (an earlier publication's error) is reused.
        "tag without a release": lambda: Scenario(FakeGitHub(tag=COMMIT, creates=[PUBLISHES]), (CREATE,)),
        # A publication error that leaves the tag is followed by a create on that tag.
        "publication error leaves the tag": lambda: Scenario(
            FakeGitHub(creates=[LEAVES_TAG, PUBLISHES]), (CREATE, CREATE), PAUSES_S[:2]
        ),
        # Every create fails: the job fails after the planned rounds and pauses.
        "create keeps failing": _keeps_failing,
        # A GitHub error while reading costs a round, not the job.
        "failed read": lambda: Scenario(FakeGitHub(creates=[PUBLISHES], failing_reads=1), (CREATE,), PAUSES_S[:2]),
        # When GitHub cannot be read at all, nothing is created and the job fails.
        "unreadable": lambda: Scenario(
            FakeGitHub(failing_reads=CREATE_ROUNDS + 1),
            (),
            PAUSES_S,
            (f"the last round for {TAG} failed: HTTP 502",),
        ),
        # A file whose bytes on GitHub differ from the notes (a corrupted upload) fails the run that uploaded it ...
        "other bytes uploaded": lambda: Scenario(
            FakeGitHub(creates=[PUBLISHES], reported_digests=OTHER_DIGESTS),
            (CREATE,),
            problems=tuple(_differs(name) for name in DIGESTS),
        ),
        # ... and every later run (a re-run of failed jobs, a dispatch), without a change.
        "corrupted earlier upload": lambda: Scenario(
            FakeGitHub(stored=[_published(digests=OTHER_DIGESTS, stated=DIGESTS)], tag=COMMIT),
            (),
            (),
            tuple(_differs(name) for name in DIGESTS),
        ),
        # A SHA-256 GitHub fills in a little after the upload costs a round, not the job ...
        "SHA-256 filled in later": lambda: Scenario(
            FakeGitHub(creates=[PUBLISHES], pending_reads=1), (CREATE,), PAUSES_S[:2]
        ),
        # ... but a file GitHub never gives a SHA-256 of cannot be verified: the job fails, nothing changes.
        "no SHA-256 from GitHub": _unverifiable,
        # A published release with a file not fully uploaded is refused and left alone, drafts too.
        "unfinished file": _unfinished,
        # A run whose macOS leg delivered nothing publishes the release without that platform.
        "release without a platform": lambda: Scenario(FakeGitHub(creates=[PUBLISHES], request=PARTIAL), (CREATE,)),
        # A re-run of the failed leg (the other files the same) adds the platform, after notes that state it.
        "re-run adds the platform": lambda: Scenario(_partial_release(uploads=[UPLOADS]), (EDIT_NOTES, UPLOAD_MACOS)),
        # A failed upload costs a round: the notes (already this run's) and the upload are done again ...
        "failed upload": lambda: Scenario(
            _partial_release(uploads=[FAILS, UPLOADS]),
            (EDIT_NOTES, UPLOAD_MACOS, EDIT_NOTES, UPLOAD_MACOS),
            PAUSES_S[:2],
        ),
        # ... and a half-uploaded file is uploaded again with the one still missing.
        "half-uploaded file": lambda: Scenario(
            _partial_release(uploads=[HALF_UPLOADS, UPLOADS]),
            (EDIT_NOTES, UPLOAD_MACOS, EDIT_NOTES, UPLOAD_MACOS),
            PAUSES_S[:2],
        ),
        # Uploads that keep failing fail the job after the planned rounds.
        "upload keeps failing": lambda: Scenario(
            _partial_release(uploads=[FAILS for _ in range(CREATE_ROUNDS)]),
            tuple(call for _ in range(CREATE_ROUNDS) for call in (EDIT_NOTES, UPLOAD_MACOS)),
            PAUSES_S,
            (f"the release {TAG} still lacks {', '.join(MACOS)} after {CREATE_ROUNDS} attempts",),
        ),
        # A full re-run built other bytes, which its notes would state: the release stays as it is.
        "full re-run cannot add": lambda: Scenario(
            FakeGitHub(stored=[_published(digests=OTHER_DIGESTS)], tag=COMMIT, request=FULL), (), ()
        ),
        # A re-run that lacks a platform the release has keeps the release as it is.
        "re-run without the platform": lambda: Scenario(
            FakeGitHub(stored=[_published(digests=FULL_DIGESTS)], tag=COMMIT, request=PARTIAL), (), ()
        ),
        # A tag on another commit is refused; a draft with it is left alone.
        "tag on another commit": lambda: Scenario(
            FakeGitHub(stored=[_draft(6)], tag=OTHER_COMMIT),
            (),
            (),
            (f"the tag {TAG} points at {OTHER_COMMIT}, not at {COMMIT}",),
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
    """A release published by an earlier run keeps that run's files, and the log says this build differs."""
    github = FakeGitHub(stored=[_published(digests=OTHER_DIGESTS)], tag=COMMIT)
    assert not github.publish()
    assert any(line.startswith("Published by an earlier run") for line in github.logged)


def _twice() -> Release:
    """Return a release whose notes give the source's SHA-256 a second time, another one, in the table."""
    release = _published()
    extra = downloads_table([Download(SOURCE, "d" * SHA256_HEX)]).splitlines()[-1]
    return Release(release.release_id, TAG, draft=False, assets=release.assets, body=f"{release.body}{extra}\n")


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
        ([_published(stated={})], COMMIT, f"the release {TAG}: the notes give no SHA-256 of {SOURCE}"),
        ([_twice()], COMMIT, f"the release {TAG}: the notes give the SHA-256 of {SOURCE} twice"),
    ],
)
def test_refusals(stored: list[Release], tag: str | None, problem: str) -> None:
    """A release of another file set, commit or content is refused."""
    decision = decide(stored, tag, REQUEST)
    assert isinstance(decision, Refuse)
    assert problem in decision.problems


def test_the_expected_release_is_done() -> None:
    """A published release of the commit with the expected, verified files needs nothing more."""
    published = _published()
    assert decide([published], COMMIT, REQUEST) == Done(published, ())
    assert decide([], None, REQUEST) == Create(())


def test_a_dry_run_only_reads() -> None:
    """A pull request's run says what a publication would do and changes nothing."""
    github = FakeGitHub(stored=[_draft(5)])
    assert not github.check()
    assert github.logged == [f"The release {TAG} would be created; it would delete the drafts [5]"]
    assert not github.calls


def test_a_dry_run_retries_a_failed_read() -> None:
    """A transient GitHub error in the dry run costs a pause, like in a publication."""
    github = FakeGitHub(failing_reads=1)
    assert not github.check()
    assert github.pauses == list(PAUSES_S[:1])
    assert github.logged[-1] == f"The release {TAG} would be created"
    assert not github.calls


def test_a_dry_run_reports_a_corrupted_release() -> None:
    """The pull request's or main's dry run already fails on a release whose files differ from its notes."""
    github = FakeGitHub(stored=[_published(digests=OTHER_DIGESTS, stated=DIGESTS)], tag=COMMIT)
    assert github.check() == [_differs(name) for name in DIGESTS]
    assert not github.calls
    assert not github.pauses


def test_an_added_platform_is_verified() -> None:
    """After the re-run of the failed leg the release has every file, each SHA-256 as its notes state."""
    github = _partial_release(uploads=[UPLOADS])
    assert not github.publish()
    assert github.published_files() == {name: f"sha256:{digest}" for name, digest in FULL_DIGESTS.items()}
    assert decide(github.stored, COMMIT, FULL) == Done(github.stored[0], ())


def test_a_full_re_run_warns_what_it_cannot_add() -> None:
    """A release of another build keeps lacking the platform; the log says why, as a warning annotation."""
    github = FakeGitHub(stored=[_published(digests=OTHER_DIGESTS)], tag=COMMIT, request=FULL)
    assert not github.publish()
    warnings = [line for line in github.logged if line.startswith("::warning::")]
    assert len(warnings) == 1
    assert ", ".join(MACOS) in warnings[0]


def test_a_dry_run_says_what_it_would_add() -> None:
    """The dry run of a re-run that has the missing platform names its files and changes nothing."""
    github = _partial_release(uploads=[])
    assert not github.check()
    assert github.logged == [f"The release {TAG} would get this run's notes, then {', '.join(MACOS)}"]
    assert not github.calls


@pytest.mark.parametrize(
    ("stored", "run", "problem"),
    [
        # Only part of a platform this run lacks: neither completed nor ignored.
        (
            _with_assets(_published(), (Asset(MACOS[0], "uploaded", f"sha256:{FULL_DIGESTS[MACOS[0]]}"),)),
            PARTIAL,
            f"the release {TAG} has {MACOS[0]} without the rest of its platform",
        ),
        # A required file is never optional.
        (
            _published(digests=MappingProxyType({SOURCE: DIGESTS[SOURCE]})),
            FULL,
            f"the release {TAG} lacks transcribe-ui-linux-x64-cli",
        ),
        # Only a file this run uploads again may be half-uploaded.
        (
            _with_assets(_published(), (Asset(MACOS[0], "open"),)),
            PARTIAL,
            f"the release {TAG} has {MACOS[0]} in the state open",
        ),
    ],
)
def test_partial_release_refusals(stored: Release, run: ReleaseRequest, problem: str) -> None:
    """A release whose platforms are not whole, or that lacks a required file, is refused."""
    decision = decide([stored], COMMIT, run)
    assert isinstance(decision, Refuse)
    assert problem in decision.problems


def test_a_partial_release_gets_the_missing_files() -> None:
    """A published release of this run's build that lacks the optional platform gets its files."""
    published = _published()
    assert decide([published], COMMIT, FULL) == Extend(published, MACOS, ())
