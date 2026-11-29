"""The careful advice (M8.9, architecture §3.3 "Careful advice"): stored checks, judged, retried.

The worker reports what repeats in each transcript; the refresh keeps it with the job, the
backend advises careful mode only over its thresholds, and a careful retry batch takes an
advised job like a failed or no-speech one.
"""

import json
import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import select

from support.batch_backend import error_of
from support.batches import FIRST_BATCH_ID, SECOND_BATCH_ID, batch_request
from support.cleanup import FILM_ID as FILM_ID_OF_SOURCE
from support.cleanup import PODCAST_ID, batch_ids, retry_document, seed_world, send
from support.credentials import moto_bucket
from support.launch import launch_run, ok_as, set_up_cloud
from support.monitor import refresh, write_done, write_result
from support.runs import RunsWorld, seed_ready
from support.upload import upload_world
from transcribe_contracts.classes import RepeatFinding, TranscriptChecks
from transcribe_contracts.layout import manifest_key
from transcribe_contracts.reading import read_manifest
from transcribe_ui.batches.constants import ADVICE_MIN_WORD_REPEATS
from transcribe_ui.batches.payloads import JobPayload, StoredChecks, StoredRepeat
from transcribe_ui.batches.responses import GetBatchResponse, ListBatchesResponse
from transcribe_ui.cleanup.classes import CreateRetryBatchResponse
from transcribe_ui.state.models import BatchRow, JobRow

# Requests of the corrupt-origin test that read the retry origins (`get_batch`, `list_batches`).
REQUESTS_READING_ORIGINS = 2
# The label of a batch with an advised job.
CAREFUL_ADVISED = "careful_advised"
# Item ids of the batch `seed_ready` seeds.
FILM_ID = "01JDZZZZZZZZZZZZZZZZZZZZ01"
SEEDED_PODCAST_ID = "01JDZZZZZZZZZZZZZZZZZZZZ02"
# Where a reported repeat starts, and a compression ratio of normal speech.
REPEAT_AT_S = 754.5
NORMAL_RATIO = 1.8
# A transcript looping over one word (one more than the threshold), and emphatic speech (6 times).
LOOPING = TranscriptChecks(
    repeats=(
        RepeatFinding(
            kind="words",
            text="blah",
            words=1,
            count=ADVICE_MIN_WORD_REPEATS + 1,
            segment_index=4,
            start_s=REPEAT_AT_S,
        ),
    ),
    compression_ratio=NORMAL_RATIO,
)
SPEECH_REPEATS = 6
SPEECH = TranscriptChecks(
    repeats=(
        RepeatFinding(kind="words", text="no", words=1, count=SPEECH_REPEATS, segment_index=2, start_s=REPEAT_AT_S),
    ),
    compression_ratio=NORMAL_RATIO,
)


@pytest.fixture
def transcribed(tmp_path: Path) -> Iterator[RunsWorld]:
    """A backend over moto and the fake Runpod API with a source batch finished by a run (`support/cleanup.py`)."""
    with moto_bucket(), upload_world(tmp_path / "leg") as created:
        seed_world(created)
        yield created


def test_result_checks_reach_the_job_view(runs_world: RunsWorld) -> None:
    """The refresh keeps each result's checks; only a repeat over the thresholds advises careful mode."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    run_id = launch_run(runs_world).run_id
    now = runs_world.now()
    write_result(runs_world.store, FIRST_BATCH_ID, FILM_ID, run_id, now, checks=LOOPING)
    write_result(runs_world.store, FIRST_BATCH_ID, SEEDED_PODCAST_ID, run_id, now, checks=SPEECH)
    write_done(runs_world.store, FIRST_BATCH_ID, run_id, now)
    refresh(runs_world)
    detail = ok_as(send(runs_world, batch_request("get_batch")), GetBatchResponse).batch
    jobs = {member.item_id: member.jobs[0] for member in detail.items}
    film, podcast = jobs[FILM_ID], jobs[SEEDED_PODCAST_ID]
    shown = [(repeat.text, repeat.count, repeat.start_s) for repeat in film.repeats]
    assert (shown, film.careful_advised, film.compression_ratio) == (
        [("blah", ADVICE_MIN_WORD_REPEATS + 1, REPEAT_AT_S)],
        True,
        None,
    )
    assert (podcast.repeats, podcast.careful_advised) == ((), False)
    summary = detail.summary
    assert ("careful_advised" in summary.labels, "create_retry_batch" in summary.actions) == (True, True)
    assert detail.careful_advised_jobs == 1
    listed = ok_as(send(runs_world, json.dumps({"action": "list_batches"})), ListBatchesResponse).batches
    assert [CAREFUL_ADVISED in batch.labels for batch in listed] == [True]


def _set_checks(world: RunsWorld, item_id: str, count: int) -> None:
    """Store a result's checks on an item's job: one word repeated `count` times in a row."""
    found = StoredRepeat(kind="words", text="blah", words=1, count=count, segment_index=3, start_s=REPEAT_AT_S)
    with world.ports.state.session() as session:
        for job in session.scalars(select(JobRow).where(JobRow.item_id == item_id)):
            stored = JobPayload.model_validate(job.payload)
            checks = StoredChecks(repeats=(found,), compression_ratio=NORMAL_RATIO)
            job.payload = stored.model_copy(update={"result_checks": checks}).model_dump(mode="json")


def test_retry_takes_a_careful_advised_job(transcribed: RunsWorld) -> None:
    """An `ok` normal job whose repeat reaches the threshold goes to a careful retry batch too."""
    _set_checks(transcribed, PODCAST_ID, ADVICE_MIN_WORD_REPEATS)
    retried = ok_as(send(transcribed, retry_document(PODCAST_ID)), CreateRetryBatchResponse)
    assert (retried.created, retried.outcome) == (True, "ready")
    body = transcribed.store.read(manifest_key(SECOND_BATCH_ID))
    assert body is not None
    manifest = read_manifest(manifest_key(SECOND_BATCH_ID), body)
    assert [job.mode for entry in manifest.items for job in entry.jobs] == ["careful"]


def test_a_retried_job_is_not_advised_again(transcribed: RunsWorld) -> None:
    """The same retry again returns its batch; meanwhile the job is no longer advised nor taken by another retry."""
    _set_checks(transcribed, PODCAST_ID, ADVICE_MIN_WORD_REPEATS)
    send(transcribed, retry_document(PODCAST_ID))
    again = ok_as(send(transcribed, retry_document(PODCAST_ID)), CreateRetryBatchResponse)
    assert (again.created, again.batch.batch_id) == (False, SECOND_BATCH_ID)
    detail = ok_as(send(transcribed, batch_request("get_batch")), GetBatchResponse).batch
    podcast = next(member.jobs[0] for member in detail.items if member.item_id == PODCAST_ID)
    assert (podcast.careful_advised, detail.careful_advised_jobs, CAREFUL_ADVISED in detail.summary.labels) == (
        False,
        0,
        False,
    )
    both = send(transcribed, retry_document(FILM_ID_OF_SOURCE, PODCAST_ID))
    assert error_of(both) == ("retry_job_invalid", {"job": 1, "reason": "already_retried"})


def test_a_corrupt_retry_origin_breaks_nothing(transcribed: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """A retry batch whose stored origin cannot be read is skipped (logged): the lists still answer."""
    _set_checks(transcribed, PODCAST_ID, ADVICE_MIN_WORD_REPEATS)
    send(transcribed, retry_document(PODCAST_ID))
    with transcribed.ports.state.session() as session:
        retry = session.get(BatchRow, SECOND_BATCH_ID)
        assert retry is not None
        retry.payload = {**retry.payload, "retry_of": {"source_batch_id": FIRST_BATCH_ID, "jobs": "broken"}}
    with caplog.at_level(logging.WARNING, logger="transcribe_ui.batches.advice"):
        detail = ok_as(send(transcribed, batch_request("get_batch")), GetBatchResponse).batch
        listed = send(transcribed, json.dumps({"action": "list_batches"}))
    assert (detail.careful_advised_jobs, listed.status) == (1, "ok")
    warned = [record.getMessage() for record in caplog.records if "stored origin cannot be read" in record.getMessage()]
    assert len(warned) == REQUESTS_READING_ORIGINS, "one warning per request"


def test_retry_refuses_an_ok_job_below_the_thresholds(transcribed: RunsWorld) -> None:
    """A repeat below the threshold (emphatic speech) advises nothing; the `ok` job is not retried."""
    _set_checks(transcribed, PODCAST_ID, ADVICE_MIN_WORD_REPEATS - 1)
    refused = send(transcribed, retry_document(PODCAST_ID))
    assert error_of(refused) == ("retry_job_invalid", {"job": 0, "reason": "not_flagged"})
    assert batch_ids(transcribed) == [FIRST_BATCH_ID]
