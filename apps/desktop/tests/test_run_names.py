"""A run names this computer's jobs as the job list does (requirements T15).

The current job and the downloads a final run offers carry the batch's name, read when the run
is shown: the user's name once renamed, else the default. A current job of a batch this database
does not know (another computer's) has no name; frontends show its id.
"""

import pytest

from support.batch_backend import run_ok
from support.batches import FIRST_BATCH_ID, batch_request
from support.launch import launch_run, pods_of, set_up_cloud
from support.monitor import end_pod, refresh, refreshed_run, write_done, write_result, write_status
from support.runs import RunsWorld, seed_ready
from transcribe_contracts.classes import JobRef

# A name the user gives the seeded batch.
GIVEN_NAME = "Holiday 2025"
# A batch this database does not know (another computer's).
FOREIGN_BATCH_ID = "batch_20260101_090000"
# Item id of the seeded film (as `seed_uploading_batch` stores it).
FILM_ID = "01JDZZZZZZZZZZZZZZZZZZZZ01"
# Item id of the seeded podcast.
PODCAST_ID = "01JDZZZZZZZZZZZZZZZZZZZZ02"


@pytest.fixture
def world(runs_world: RunsWorld) -> RunsWorld:
    """The cloud set up and the seeded batch uploaded, its manifest published."""
    set_up_cloud(runs_world)
    seed_ready(runs_world)
    return runs_world


def _current_job(world: RunsWorld, run_id: str, batch_id: str) -> tuple[str, str | None]:
    """Let the worker report a job of `batch_id`; return the current job's batch id and name as shown."""
    current = JobRef(batch_id=batch_id, item_id=FILM_ID, language="en")
    write_status(world.store, run_id, "transcribing", world.now(), current=current)
    worker = refreshed_run(world, run_id).worker
    assert worker is not None
    shown = worker.current
    assert shown is not None
    return shown.batch_id, shown.batch_name


def _finished(world: RunsWorld, run_id: str) -> list[tuple[str, str]]:
    """Let the worker finish the batch and its pod go away; return the offered downloads (id, name)."""
    now = world.now()
    write_result(world.store, FIRST_BATCH_ID, FILM_ID, run_id, now)
    write_result(world.store, FIRST_BATCH_ID, PODCAST_ID, run_id, now, status="no_speech")
    write_done(world.store, FIRST_BATCH_ID, run_id, now)
    write_status(world.store, run_id, "finished", now, done_jobs=2)
    refresh(world)
    end_pod(world, pods_of(world)[0][0])
    ended = refreshed_run(world, run_id)
    return [(download.batch_id, download.name) for download in ended.downloadable_batches]


def test_a_renamed_job_is_named_in_the_run(world: RunsWorld) -> None:
    """Another computer's job has no name; a renamed one shows the user's name, in the current job and the downloads."""
    run_id = launch_run(world).run_id
    assert _current_job(world, run_id, FOREIGN_BATCH_ID) == (FOREIGN_BATCH_ID, None)
    run_ok(world.leg, batch_request("rename_batch", name=GIVEN_NAME))
    assert _current_job(world, run_id, FIRST_BATCH_ID) == (FIRST_BATCH_ID, GIVEN_NAME)
    assert _finished(world, run_id) == [(FIRST_BATCH_ID, GIVEN_NAME)]
