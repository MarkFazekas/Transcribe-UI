"""Editing the selection of a batch in review (requirements Q38): back to the files, the decisions kept.

The flow goldens (`test_batches_flow.py`) record an edit in review through the CLI and the
backend; these tests look at what the edit keeps, drops and adds, the choices after the next
check (also of changed, unprobed and problem files), the confirmation, an edit while the check
runs (`batch_busy`), and the refusals once the upload has started (also the write transaction's
own phase check, as defence in depth).
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import update

from support.batch_backend import REVIEW, Document, error_of, ids_of, media_of, probes_of, run, run_ok, start
from support.batches import (
    EPISODE,
    FILM,
    FILM_PROBE,
    FILM_SECONDS,
    FIRST_BATCH_ID,
    MEDIA_ROOT,
    PODCAST,
    SILENT,
    batch_request,
    composition,
    extract,
    media_dir,
    seed_uploading_batch,
    transcribe,
)
from support.blocking_media import blocking_leg, review_running
from support.parity import Leg
from transcribe_ui.batches import editing
from transcribe_ui.batches.composition import compose
from transcribe_ui.media.classes import ProbeResult
from transcribe_ui.state.models import BatchRow

# Target languages of these tests.
EN = "en"
HU = "hu"
DE = "de"
# The kind of a job that transcribes an audio track.
TRANSCRIBE = "transcribe"
# The kind of a job that extracts an embedded subtitle.
EXTRACT = "extract"
# The mode of a job not done carefully.
NORMAL = "normal"
# Content written over the film to change its size and mtime.
CHANGED = b"changed"
# The films' folder, the podcast and the episode as selection paths.
MOVIES = f"{MEDIA_ROOT}/Movies"
FILM_PATH = f"{MOVIES}/{FILM}"
SILENT_PATH = f"{MOVIES}/{SILENT}"
PODCAST_PATH = f"{MEDIA_ROOT}/Audio/{PODCAST}"
EPISODE_PATH = f"{MEDIA_ROOT}/Audio/{EPISODE}"
# The `get_batch` request of the first batch.
GET = batch_request("get_batch")
# A job as these tests compare it: language, kind, track, stream, mode.
type JobShape = tuple[str, str, int | None, int | None, str]
# A file's name and its jobs.
type FileJobs = tuple[str, tuple[JobShape, ...]]


def _edit(*languages: str, paths: tuple[str, ...], **fields: object) -> str:
    return json.dumps(
        {"action": "edit_batch", "batch_id": FIRST_BATCH_ID, **composition(*languages, paths=paths, **fields)}
    )


def _jobs(detail: Document) -> dict[str, tuple[JobShape, ...]]:
    """Return file name -> its jobs, from a `BatchDetail`."""
    return {
        entry["name"]: tuple(
            (job["language"], job["kind"], job["track_index"], job["stream_index"], job["mode"])
            for job in entry["jobs"]
        )
        for entry in _entries(detail)
    }


def _detail(leg: Leg, document: str) -> Document:
    """Send a request that must succeed; return the `BatchDetail` of its response."""
    detail: Document = run_ok(leg, document)["batch"]
    return detail


def _entries(detail: Document) -> list[Document]:
    """Return the items of a `BatchDetail`."""
    found: list[Document] = detail["items"]
    return found


def _phases(detail: Document) -> tuple[str, set[str]]:
    """Return the batch's phase and its items' phases, from a `BatchDetail`."""
    return detail["summary"]["phase"], {entry["phase"] for entry in _entries(detail)}


def _reviewed_film(leg: Leg) -> dict[str, str]:
    """Start a review of the films and the podcast, resolve two of the film's jobs; return file name -> item id."""
    start(leg, EN, HU, paths=(MOVIES, PODCAST_PATH))
    run_ok(leg, REVIEW)
    before = ids_of(leg)
    film = before[FILM]
    # The film's English from its text subtitle, its Hungarian from the English track (not the pre-selection).
    run_ok(leg, batch_request("resolve_review", choices=[extract(film, EN, 0), transcribe(film, HU, 1)]))
    return before


def _edited(leg: Leg) -> Document:
    """Edit the reviewed batch: the podcast out, the episode in, the film careful with German, the silent video Hungarian only."""
    own = [{"path": FILM_PATH, "languages": [EN, HU, DE]}, {"path": SILENT_PATH, "languages": [HU]}]
    document = _edit(
        EN,
        HU,
        paths=(MOVIES, EPISODE_PATH),
        item_languages=own,
        careful_paths=[FILM_PATH],
        confirm_existing_languages=True,
    )
    return _detail(leg, document)


# The film's jobs after the edit: the resolved choices kept, German pre-selected from the stored probe
# (the default track), all careful now.
FILM_JOBS: tuple[JobShape, ...] = (
    (DE, TRANSCRIBE, 1, None, "careful"),
    (EN, EXTRACT, None, 0, "careful"),
    (HU, TRANSCRIBE, 1, None, "careful"),
)
# The other files' jobs after the edit, in scan order: the new episode's jobs pending, the silent
# video's Hungarian extraction kept (its English dropped).
OTHER_JOBS: tuple[FileJobs, ...] = (
    (EPISODE, ((EN, TRANSCRIBE, None, None, NORMAL), (HU, TRANSCRIBE, None, None, NORMAL))),
    (SILENT, ((HU, EXTRACT, None, 0, NORMAL),)),
)


def test_edit_in_review_keeps_the_decisions(batch_leg: Leg) -> None:
    """Kept files keep their ids and choices (in the new mode); dropped files and languages go; new ones are added."""
    before = _reviewed_film(batch_leg)
    detail = _edited(batch_leg)
    after = ids_of(batch_leg)
    jobs = _jobs(detail)
    flow = (detail["summary"]["stage"], detail["summary"]["actions"])
    assert (_phases(detail), flow) == (
        ("composing", {"composing"}),
        ("files", ["edit_batch", "start_review", "delete_batch"]),
    )
    kept = {name: after.pop(name) for name in (FILM, SILENT)}
    assert (kept, list(after), after[EPISODE] in before.values()) == (
        {FILM: before[FILM], SILENT: before[SILENT]},
        [EPISODE],
        False,
    )
    assert (jobs.pop(FILM), tuple(jobs.items())) == (FILM_JOBS, OTHER_JOBS)


def test_next_check_keeps_the_choices(batch_leg: Leg) -> None:
    """After the edit, starting the review and checking again keeps the kept files' choices (they probe the same)."""
    _reviewed_film(batch_leg)
    _edited(batch_leg)
    run_ok(batch_leg, batch_request("start_review"))
    review = run_ok(batch_leg, REVIEW)["review"]
    detail = _detail(batch_leg, GET)
    assert (review["complete"], review["items_unresolved"]) == (True, 0)
    assert _jobs(detail)[FILM] == FILM_JOBS
    assert _phases(detail) == ("reviewing", {"reviewed"})


def test_existing_languages_are_confirmed_in_review(batch_leg: Leg) -> None:
    """An edit in review asks to confirm jobs for existing subtitles first; nothing changes until confirmed."""
    start(batch_leg, EN, HU)
    before = ids_of(batch_leg)
    asked = run(batch_leg, _edit(EN, HU, paths=(MEDIA_ROOT,)))
    assert asked.status == "needs_confirmation", asked
    codes = [confirmation.code for confirmation in asked.confirmations]
    phases = _phases(_detail(batch_leg, GET))
    assert (codes, phases[0], ids_of(batch_leg)) == (["existing_languages"], "reviewing", before)


def test_edit_refused_once_uploading(batch_leg: Leg) -> None:
    """A batch whose upload has started cannot change its selection; nothing changes."""
    seed_uploading_batch(batch_leg.ports.state, batch_leg.root)
    before = run_ok(batch_leg, GET)
    refused = run(batch_leg, _edit(EN, paths=(MEDIA_ROOT,), confirm_existing_languages=True))
    code, details = error_of(refused)
    assert (code, details["phase"], details["allowed"]) == ("wrong_phase", "uploading", ["composing", "reviewing"])
    assert run_ok(batch_leg, GET) == before


@dataclass(frozen=True)
class MovingOn:
    """`compose` that moves the batch to `uploading` behind the batch lock's back once it has scanned.

    No request can do that in-process (the upload holds the same batch lock); this stands for a
    bug that would, so the write transaction's own phase check is tested.
    """

    leg: Leg
    compose: Callable[..., object]

    def __call__(self, *arguments: object) -> object:
        """Compose, then move the batch on."""
        composed = self.compose(*arguments)
        with self.leg.ports.state.session() as session:
            moved = update(BatchRow).where(BatchRow.batch_id == FIRST_BATCH_ID).values(phase="uploading")
            session.execute(moved)
        return composed


def test_write_checks_the_phase_again(batch_leg: Leg, monkeypatch: pytest.MonkeyPatch) -> None:
    """Defence in depth: a batch that left the review after the scan is refused with `wrong_phase`, nothing changed."""
    _reviewed_film(batch_leg)
    before = _entries(_detail(batch_leg, GET))
    monkeypatch.setattr(editing, compose.__name__, MovingOn(batch_leg, compose))
    refused = run(batch_leg, _edit(EN, paths=(MOVIES,), confirm_existing_languages=True))
    code, details = error_of(refused)
    after = _detail(batch_leg, GET)
    assert (code, details["phase"]) == ("wrong_phase", "uploading")
    assert (after["summary"]["phase"], _entries(after)) == ("uploading", before)


def test_dropped_last_jobs_make_room_for_new_ones(batch_leg: Leg) -> None:
    """New jobs may reuse the ids of the jobs the edit deleted (SQLite reuses the highest rowid) without a clash."""
    start(batch_leg, EN, HU, paths=(PODCAST_PATH, MOVIES))
    run_ok(batch_leg, REVIEW)
    # The silent video was selected last, so its jobs have the highest ids; the film drops its Hungarian.
    own = [{"path": FILM_PATH, "languages": [EN]}]
    edited = _edit(
        EN, HU, paths=(f"{MEDIA_ROOT}/Audio", FILM_PATH), item_languages=own, confirm_existing_languages=True
    )
    detail = _detail(batch_leg, edited)
    names = [entry["name"] for entry in _entries(detail)]
    assert (names, [job[0] for job in _jobs(detail)[FILM]]) == ([EPISODE, PODCAST, FILM], [EN])


def test_edit_while_the_check_runs_is_busy(tmp_path: Path) -> None:
    """An edit while the check probes (holding the batch lock) gets `batch_busy`; items, jobs and phase stay."""
    with blocking_leg(tmp_path / "leg") as (leg, media):
        start(leg, EN, HU, paths=(MOVIES,))
        with review_running(leg, media) as finished:
            before = _detail(leg, GET)
            refused = run(leg, _edit(EN, paths=(MOVIES,), confirm_existing_languages=True))
            after = _detail(leg, GET)
            outcome = finished()
    assert (error_of(refused)[0], after) == ("batch_busy", before)
    assert (_phases(before)[0], [response.status for response in outcome]) == ("reviewing", ["ok"])


def _film_file(leg: Leg) -> Path:
    return media_dir(leg.root) / "Movies" / FILM


def _check_again(leg: Leg) -> Document:
    """Start the review and check the files again; return the batch's `BatchDetail`."""
    run_ok(leg, batch_request("start_review"))
    run_ok(leg, REVIEW)
    return _detail(leg, GET)


# The film's jobs as the review pre-selects them (English and Hungarian, normal mode).
FILM_PRESELECTED: tuple[JobShape, ...] = (
    (EN, TRANSCRIBE, 1, None, NORMAL),
    (HU, TRANSCRIBE, 0, None, NORMAL),
)
# The film's jobs as `_reviewed_film` resolved them.
FILM_RESOLVED: tuple[JobShape, ...] = (
    (EN, EXTRACT, None, 0, NORMAL),
    (HU, TRANSCRIBE, 1, None, NORMAL),
)
# The film probing differently: one second longer.
LONGER_FILM = FILM_PROBE.model_copy(update={"duration_s": FILM_SECONDS + 1})


@pytest.mark.parametrize(
    ("probe", "expected"),
    [(FILM_PROBE, FILM_RESOLVED), (LONGER_FILM, FILM_PRESELECTED)],
    ids=["probes-the-same", "probes-differently"],
)
def test_changed_kept_file(batch_leg: Leg, probe: ProbeResult, expected: tuple[JobShape, ...]) -> None:
    """A kept file whose size and mtime changed keeps its choices if it probes the same, else is pre-selected again."""
    _reviewed_film(batch_leg)
    _film_file(batch_leg).write_bytes(CHANGED)
    media = media_of(batch_leg)
    media.probes = {**media.probes, FILM: probe}
    _detail(batch_leg, _edit(EN, HU, paths=(MOVIES,), confirm_existing_languages=True))
    after = _check_again(batch_leg)
    assert (_jobs(after)[FILM], probes_of(batch_leg).count(f"probe {FILM}")) == (expected, 2)


def test_kept_file_not_probed_yet_gets_a_new_language(batch_leg: Leg) -> None:
    """A kept file not probed yet gets the new language's job pending_choices; the check pre-selects every job."""
    start(batch_leg, EN, paths=(FILM_PATH,))
    detail = _detail(batch_leg, _edit(EN, HU, paths=(FILM_PATH,), confirm_existing_languages=True))
    pending_choices = ((EN, TRANSCRIBE, None, None, NORMAL), (HU, TRANSCRIBE, None, None, NORMAL))
    assert (_jobs(detail)[FILM], _jobs(_check_again(batch_leg))[FILM]) == (pending_choices, FILM_PRESELECTED)


def test_kept_file_with_a_problem_is_checked_again(batch_leg: Leg) -> None:
    """A kept file whose check found a problem keeps it until the next check, which probes and pre-selects it."""
    start(batch_leg, EN, HU, paths=(MOVIES,))
    film = _film_file(batch_leg)
    film_bytes = film.read_bytes()
    film.unlink()
    run_ok(batch_leg, REVIEW)
    film.write_bytes(film_bytes)
    before = ids_of(batch_leg)[FILM]
    detail = _detail(batch_leg, _edit(EN, HU, paths=(MOVIES,), confirm_existing_languages=True))
    edited = _file_entry(detail, FILM)
    after = _check_again(batch_leg)
    checked = _file_entry(after, FILM)
    assert (edited["item_id"], edited["problem"]["code"]) == (before, "source_missing")
    assert (checked["item_id"], checked["problem"], _jobs(after)[FILM]) == (before, None, FILM_PRESELECTED)


def _file_entry(detail: Document, name: str) -> Document:
    """Return the item of a file, from a `BatchDetail`."""
    return next(entry for entry in _entries(detail) if entry["name"] == name)
