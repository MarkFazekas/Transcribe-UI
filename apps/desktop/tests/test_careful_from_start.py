"""Careful mode from the start (architecture §3.3 "Composition"): from `create_batch` to the manifest and the plan."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from support.batch_backend import run_ok
from support.batches import FIRST_BATCH_ID, MEDIA_ROOT, PODCAST, batch_request, create_request
from support.credentials import moto_bucket
from support.launch import plan_of, set_up_cloud
from support.runs import RunsWorld
from support.upload import EN, HU, SILENT_IN_HUNGARIAN, outcome_of, upload, upload_world
from transcribe_contracts.layout import manifest_key
from transcribe_contracts.reading import read_manifest
from transcribe_ui.runs.constants import CAREFUL_WEIGHT

# The podcast, chosen for careful mode on its own.
PODCAST_PATH = f"{MEDIA_ROOT}/Audio/{PODCAST}"


@pytest.fixture
def world(tmp_path: Path) -> Iterator[RunsWorld]:
    """A backend on the upload tree over moto and the fake Runpod API (fixed clock), the cloud set up."""
    with moto_bucket(), upload_world(tmp_path / "leg") as created:
        set_up_cloud(created)
        yield created


def test_careful_files_reach_the_manifest_and_the_plan(world: RunsWorld) -> None:
    """A file chosen careful gets careful jobs in the manifest, and the plan weighs them `CAREFUL_WEIGHT` times."""
    create = create_request(
        EN,
        HU,
        confirm_existing_languages=True,
        item_languages=[dict(SILENT_IN_HUNGARIAN)],
        careful_paths=[PODCAST_PATH],
    )
    for document in (create, batch_request("start_review"), batch_request("review_batch")):
        run_ok(world.leg, document)
    assert outcome_of(upload(world)) == "ready"
    jobs = _manifest_jobs(world)
    assert {(podcast, mode) for podcast, _, mode in jobs} == {(True, "careful"), (False, "normal")}
    weights = {True: CAREFUL_WEIGHT, False: 1}
    expected = sum(duration * weights[podcast] for podcast, duration, _ in jobs)
    assert plan_of(world).weighted_duration_s == pytest.approx(expected)
    batch = run_ok(world.leg, batch_request("get_batch"))["batch"]
    podcast_paths = [member["path"] for member in batch["items"] if member["name"] == PODCAST]
    # Stored as the scan spells the file: the podcast item's own path.
    assert batch["composition"]["careful_paths"] == podcast_paths


def _manifest_jobs(world: RunsWorld) -> list[tuple[bool, float, str]]:
    """Return the manifest's jobs: whether the file is the podcast, its audio duration and the mode."""
    body = world.store.read(manifest_key(FIRST_BATCH_ID))
    assert body is not None
    manifest = read_manifest(manifest_key(FIRST_BATCH_ID), body)
    return [
        (entry.original_path.endswith(PODCAST), entry.audio[0].duration_s, job.mode)
        for entry in manifest.items
        for job in entry.jobs
    ]
