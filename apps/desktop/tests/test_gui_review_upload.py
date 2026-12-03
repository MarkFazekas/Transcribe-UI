"""The upload from the review page and the job page, in the window over moto (pytest-qt, offscreen; plan m6 M6.8).

The upload runs in the activity panel through `QtExecutor`, paused between two of its steps
where the test acts: Cancel between two parts of an object then Resume, which re-sends the same
request and leaves exactly the objects of an uninterrupted upload; a file changed after its
check goes back to review and the page lists it; closing the window during the upload (Q30)
stops it, keeps what was done, and Resume upload on the job page finishes it.
"""

import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

from support.batch_backend import run_ok
from support.batches import FILM, FIRST_BATCH_ID, PODCAST
from support.buckets import create_bucket
from support.credentials import moto_bucket
from support.gated import wait_for
from support.gui import window_over
from support.interrupt import patch_upload_store
from support.review import SETUP, PausingRunner
from support.runs import RunsWorld
from support.selection_window import settled, settled_window
from support.storage import LARGE_SIZE, PART_BYTES, make_file, store_client
from support.trees import FIXED_MTIME_NS
from support.upload import (
    audio_keys,
    bucket_state,
    change_source,
    open_uploads,
    phase_of,
    recorded_keys,
    source_path,
    upload_world,
)
from transcribe_ui.api.classes import ProgressEvent
from transcribe_ui.gui.constants import PAGE_CLOUD, PAGE_JOBS
from transcribe_ui.gui.jobs.job_page import JobPageView
from transcribe_ui.gui.jobs.view import JobsPage
from transcribe_ui.gui.review.view import ReviewPage
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.gui.upload.view import UploadPage
from transcribe_ui.storage.r2 import R2ObjectStore
from transcribe_ui.upload.constants import UPLOAD_BYTES_STAGE, UPLOAD_ITEM_STAGE

# The bucket of these tests.
BUCKET = "review-upload"
# The files of the batch in review.
FILES = 4


def _first_part(event: ProgressEvent) -> bool:
    return event.stage == UPLOAD_BYTES_STAGE and event.completed == PART_BYTES


def _first_file(event: ProgressEvent) -> bool:
    return event.stage == UPLOAD_ITEM_STAGE


def _never(_event: ProgressEvent) -> bool:
    return False


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[RunsWorld]:
    """A batch in review on moto, its podcast three parts long at a small part size."""
    with moto_bucket():
        create_bucket(BUCKET)
        with upload_world(tmp_path / "leg", BUCKET) as created:
            podcast = source_path(created.leg.root, PODCAST)
            make_file(podcast.parent, LARGE_SIZE).replace(podcast)
            os.utime(podcast, ns=(FIXED_MTIME_NS, FIXED_MTIME_NS))
            for document in SETUP:
                run_ok(created.leg, document)
            small_parts = R2ObjectStore(store_client(), BUCKET, part_bytes=PART_BYTES, identity=BUCKET)
            patch_upload_store(monkeypatch, lambda _store: small_parts)
            yield created


def _runner(world: RunsWorld, pause_at: Callable[[ProgressEvent], bool]) -> PausingRunner:
    return PausingRunner(world.leg.backend, pause_at)


def _job_page(window: MainWindow) -> JobPageView:
    jobs = window.pages.page(PAGE_JOBS)
    assert isinstance(jobs, JobsPage)
    return jobs.page_view


def _review_page(qtbot: QtBot, window: MainWindow) -> ReviewPage:
    """Open the first batch's check (step 2) and wait until its upload can start."""
    window.context.signals.open_review.emit(FIRST_BATCH_ID)
    job_page = _job_page(window)
    page = job_page.pages["check"]
    assert isinstance(page, ReviewPage)
    wait_for(qtbot, lambda: job_page.stack.currentWidget() is page)
    wait_for(qtbot, page.action_row.primary_button.isEnabled)
    return page


def _upload_page(qtbot: QtBot, window: MainWindow) -> UploadPage:
    """Return step 3 once the job page shows it."""
    job_page = _job_page(window)
    page = job_page.pages["upload"]
    assert isinstance(page, UploadPage)
    wait_for(qtbot, lambda: job_page.stack.currentWidget() is page)
    return page


def _shown_step(window: MainWindow) -> str:
    return _job_page(window).navigator.shown


def _uploads(runner: PausingRunner) -> list[str]:
    return [request.model_dump_json() for request in runner.requests if request.action == "run_upload"]


def _stop_between_parts(qtbot: QtBot, window: MainWindow, page: ReviewPage, runner: PausingRunner) -> UploadPage:
    """Start upload (step 3 shows) until the podcast's first part is sent, show its file and phase, then Stop."""
    page.action_row.primary_button.click()
    upload = _upload_page(qtbot, window)
    wait_for(qtbot, runner.paused.is_set)
    wait_for(qtbot, lambda: upload.phase_line.label.text() == "Uploading: 5.2 MB of 10.5 MB")
    assert upload.file_line.label.text().startswith("File ")
    assert (upload.phase_line.progress.isVisible(), upload.action_bar.primary_button.isVisible()) == (True, False)
    # One progress and one Stop: the activity panel hides the row of the upload while step 3 shows it (Q46).
    panel = window.activity_panel
    wait_for(
        qtbot,
        lambda: [row.entry.request.action for row in panel.rows] == ["run_upload"] and not panel.isVisible(),
        "the panel's single upload row, hidden",
    )
    stop = upload.action_bar.secondary.buttons["stop"]
    stop.click()
    runner.resume()
    wait_for(qtbot, upload.action_bar.primary_button.isVisible)
    return upload


def _bucket(world: RunsWorld) -> tuple[list[int], int, str, bool]:
    """Return the podcast's object sizes, the open multipart uploads, the phase, and whether the bucket holds exactly the recorded objects."""
    sizes = dict(bucket_state(world.store)[0])
    keys = audio_keys(world.store)
    podcast = [sizes[key] for key in keys if key.endswith(".mp3")]
    return podcast, open_uploads(BUCKET), phase_of(world), keys == recorded_keys(world)


def test_upload_cancelled_between_parts_resumes(qtbot: QtBot, world: RunsWorld, tmp_path: Path) -> None:
    """Stop after the podcast's first part: shown stopped; Resume sends the same request, finishes, and moves on to step 4."""
    runner = _runner(world, _first_part)
    window = settled_window(qtbot, runner, tmp_path)
    page = _review_page(qtbot, window)
    upload = _stop_between_parts(qtbot, window, page, runner)
    stopped = (upload.state.text(), phase_of(world), open_uploads(BUCKET))
    assert stopped == ("Stopped; continue any time.", "uploading", 0)
    resume = upload.action_bar.primary_button
    wait_for(qtbot, resume.isEnabled)
    assert resume.text() == "Resume upload"
    resume.click()
    wait_for(qtbot, lambda: _shown_step(window) == "transcription")
    first, second = _uploads(runner)
    assert (first == second, _bucket(world)) == (True, ([LARGE_SIZE], 0, "ready", True))


def _sent_back(qtbot: QtBot, window: MainWindow, page: ReviewPage) -> None:
    """Wait until the upload sends the film back: the job page moves back to the check, which lists it again."""
    wait_for(qtbot, lambda: _job_page(window).stack.currentWidget() is page)
    tracks = page.tabs.tables["tracks"].rows
    wait_for(qtbot, lambda: [tracks.row(row).shape.file_name for row in range(tracks.rowCount())] == [FILM, FILM])
    wait_for(qtbot, lambda: page.controls.status.text() == "1 file in review; every one is ready to upload.")


def test_a_changed_file_goes_back_to_review(qtbot: QtBot, world: RunsWorld, tmp_path: Path) -> None:
    """A file edited after its check goes back to review: step 2 shows it again, and Resume upload finishes (step 4)."""
    window = settled_window(qtbot, _runner(world, _never), tmp_path)
    page = _review_page(qtbot, window)
    change_source(world.leg.root, FILM)
    page.action_row.primary_button.click()
    _sent_back(qtbot, window, page)
    name = _job_page(window).model.header
    assert name is not None
    assert window.statusBar().currentMessage() == f"Job {name.name}: 1 file is back in review."
    upload = page.action_row.primary_button
    # Once the job's summary after the upload loaded: the upload resumes.
    wait_for(qtbot, lambda: upload.isEnabled() and upload.text() == "Resume upload")
    upload.click()
    wait_for(qtbot, lambda: phase_of(world) == "ready")
    wait_for(qtbot, lambda: _shown_step(window) == "transcription")


def _stop_and_close(qtbot: QtBot, window: MainWindow, runner: PausingRunner) -> None:
    """Close the window while the upload is paused: Stop and close, then let the upload see its flag."""
    window.close()
    question = window.closing.question
    assert question is not None
    question.close_button.click()
    runner.resume()
    wait_for(qtbot, lambda: not window.isVisible())


def _resume_on_the_job_page(qtbot: QtBot, window: MainWindow) -> None:
    """Start the window like the app, open the job (at step 3, its upload) and press its Resume upload."""
    window.context.hooks.run()
    window.context.signals.open_job.emit(FIRST_BATCH_ID)
    resume = _upload_page(qtbot, window).action_bar.primary_button
    wait_for(qtbot, lambda: resume.isVisible() and resume.isEnabled() and resume.text() == "Resume upload")
    resume.click()


def test_close_during_the_upload_resumes(qtbot: QtBot, world: RunsWorld, tmp_path: Path) -> None:
    """Stop and close during the upload (Q30): what was uploaded stays; Resume upload on step 3 finishes."""
    runner = _runner(world, _first_file)
    window = window_over(qtbot, runner, tmp_path)
    _review_page(qtbot, window).action_row.primary_button.click()
    wait_for(qtbot, runner.paused.is_set)
    _stop_and_close(qtbot, window, runner)
    kept = recorded_keys(world)
    assert (phase_of(world), bool(kept)) == ("uploading", True)
    again = settled_window(qtbot, runner, tmp_path)
    _resume_on_the_job_page(qtbot, again)
    wait_for(qtbot, lambda: phase_of(world) == "ready")
    settled(qtbot, again)
    assert (set(kept) <= set(recorded_keys(world)), _bucket(world)[1:]) == (True, (0, "ready", True))


def _click_cloud_while_paused(qtbot: QtBot, window: MainWindow, runner: PausingRunner) -> None:
    """Once the upload paused, click the Cloud entry of the navigation as the user does; then let it go on."""
    wait_for(qtbot, runner.paused.is_set)
    navigation = window.pages.navigation
    box = navigation.visualRect(navigation.model().index(navigation.page_row(PAGE_CLOUD), 0))
    QTest.mouseClick(navigation.viewport(), Qt.MouseButton.LeftButton, pos=box.center())
    # Off step 3, the activity panel shows the row of the upload, with its Cancel (Q46).
    panel = window.activity_panel
    wait_for(qtbot, lambda: [row.isVisible() and row.cancel_button.isVisible() for row in panel.rows] == [True])
    runner.resume()


def test_no_jump_after_leaving_the_upload(qtbot: QtBot, world: RunsWorld, tmp_path: Path) -> None:
    """Gone to Cloud during the upload: its end moves nothing (Q41); the job then opens at step 4."""
    runner = _runner(world, _first_part)
    window = settled_window(qtbot, runner, tmp_path)
    _review_page(qtbot, window).action_row.primary_button.click()
    _upload_page(qtbot, window)
    _click_cloud_while_paused(qtbot, window, runner)
    wait_for(qtbot, lambda: phase_of(world) == "ready")
    settled(qtbot, window)
    assert (window.pages.current_page(), _shown_step(window)) == (PAGE_CLOUD, "upload")
    window.context.signals.open_job.emit(FIRST_BATCH_ID)
    wait_for(qtbot, lambda: _shown_step(window) == "transcription")
