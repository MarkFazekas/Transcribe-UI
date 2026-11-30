"""Create job and Save selection going on to the check, in the window (requirements Q38, Q39).

A check whose start the backend refuses leaves the job at step 1, shown under the error dialog;
its Retry goes on to the check. A check the user left (Back from step 2) still holds the job's
lock until it answers (a cancelled probe may take a while), and the backend refuses an edit
meanwhile (`batch_busy`): the New job page holds Save selection back until the check answered,
so the user never sees that error. Real clicks, with the probe held until the test lets it go.
"""

from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton
from pytestqt.qtbot import QtBot

from support.blocking_media import BlockingMedia
from support.discovery import PODCAST, build_media_tree
from support.fakes import seeded_ports
from support.flow_window import job_button, jobs_page
from support.gated import WAIT_MS, wait_for
from support.jobs import RecordingRunner
from support.selection import media_path
from support.selection_window import settled_window
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.classes import ErrorBody, ErrorResponse, Request, Response
from transcribe_ui.api.ports import CancelToken, Ports, ProgressSink
from transcribe_ui.batches.classes import CreateBatchRequest, StartReviewRequest
from transcribe_ui.batches.responses import CreateBatchResponse, StartReviewResponse
from transcribe_ui.discovery.classes import ScanSpec, SelectionOperation
from transcribe_ui.gui.constants import PAGE_JOBS, PAGE_NEW_JOB
from transcribe_ui.gui.dialogs import ErrorDialog
from transcribe_ui.gui.jobs.job_page import JobPageView
from transcribe_ui.gui.selection.view import Footer, NewJobPage
from transcribe_ui.gui.shell import MainWindow

# The job the tests create.
BATCH_ID = "batch_20261127_120000"
# Its only target language (the podcast has no subtitle in it, so nothing asks for a confirmation).
HUNGARIAN = "hu"
# The step of the job's files.
FILES = "files"
# The step of the job's check.
CHECK = "check"


@pytest.fixture
def media() -> BlockingMedia:
    """Return fake media tools whose probe waits for the test."""
    return BlockingMedia()


@pytest.fixture
def ports(tmp_path: Path, media: BlockingMedia) -> Iterator[Ports]:
    """Return seeded ports over the media tree with the held probe (released and closed afterwards)."""
    build_media_tree(tmp_path)
    created = seeded_ports(tmp_path, media=media)
    with closing(created.state):
        try:
            yield created
        finally:
            media.release.set()


@dataclass
class RefusingCheckStart:
    """Runs requests on a backend, but refuses the first `start_review` with `app_busy` (its fix is Retry)."""

    backend: Backend
    refused: int = 0

    def execute(self, request: Request, progress: ProgressSink | None, cancel: CancelToken | None) -> Response:
        """Refuse the first `start_review`; run everything else."""
        if request.action == "start_review" and not self.refused:
            self.refused += 1
            return ErrorResponse(action=request.action, error=ErrorBody(code="app_busy", message="busy"))
        return self.backend.execute(request, progress, cancel)


def _click(qtbot: QtBot, button: QAbstractButton) -> None:
    """Click the button once it is laid out (a row rebuilt a moment ago has no size yet), enabled and shown."""
    wait_for(qtbot, lambda: button.isVisible() and button.isEnabled() and not button.rect().isEmpty())
    QTest.mouseClick(button, Qt.MouseButton.LeftButton, pos=button.rect().center())


def _new_job(window: MainWindow) -> NewJobPage:
    page = window.pages.page(PAGE_NEW_JOB)
    assert isinstance(page, NewJobPage)
    return page


def _job_in_review(ports: Ports, root: Path) -> None:
    """Create the podcast's job in Hungarian and start its check, as another frontend would."""
    backend = Backend(ports)
    operation = SelectionOperation(operation="include", path=media_path(root, "Audio", PODCAST))
    created = CreateBatchRequest(
        action="create_batch", scan=ScanSpec(root=media_path(root)), operations=(operation,), languages=(HUNGARIAN,)
    )
    assert isinstance(backend.execute(created), CreateBatchResponse)
    started = StartReviewRequest(action="start_review", batch_id=BATCH_ID)
    assert isinstance(backend.execute(started), StartReviewResponse)


def _edited_after_back(qtbot: QtBot, window: MainWindow) -> Footer:
    """Back from the check to step 1, then Edit selection; return the New job page's footer once it can save."""
    _click(qtbot, jobs_page(window).page_view.action_bar.back_button)
    _click(qtbot, job_button(qtbot, window, BATCH_ID, "edit_selection"))
    footer = _new_job(window).footer
    wait_for(qtbot, lambda: footer.save_button.text() == "Save selection" and footer.save_button.isEnabled())
    return footer


def _create_podcast_job(qtbot: QtBot, window: MainWindow, root: Path) -> None:
    """Choose the media folder, tick the podcast, click Hungarian, then Create job."""
    footer = _new_job(window).footer
    model = _new_job(window).model
    wait_for(qtbot, lambda: HUNGARIAN in footer.languages.boxes)
    model.choose_folder(media_path(root))
    wait_for(qtbot, lambda: model.scan.scanned is not None)
    model.tick(media_path(root, "Audio", PODCAST), folder=False)
    _click(qtbot, footer.languages.boxes[HUNGARIAN])
    _click(qtbot, footer.save_button)


def _shows_step(window: MainWindow, view: JobPageView, step: str) -> bool:
    return window.pages.current_page() == PAGE_JOBS and view.navigator.shown == step


def test_a_refused_check_start_opens_step_one(qtbot: QtBot, ports: Ports, media: BlockingMedia, tmp_path: Path) -> None:
    """Q39: Create job whose check cannot start shows the job's step 1 under the error; Retry goes on to the check."""
    media.release.set()
    window = settled_window(qtbot, RefusingCheckStart(Backend(ports)), tmp_path)
    window.context.hooks.run()
    _create_podcast_job(qtbot, window, tmp_path)
    view = jobs_page(window).page_view
    wait_for(qtbot, lambda: isinstance(window.dialog, ErrorDialog) and _shows_step(window, view, FILES))
    dialog = window.dialog
    assert isinstance(dialog, ErrorDialog)
    assert dialog.fix_button is not None
    _click(qtbot, dialog.fix_button)
    wait_for(qtbot, lambda: _shows_step(window, view, CHECK) and not window.busy())


def test_save_waits_for_the_check_the_user_left(
    qtbot: QtBot, ports: Ports, media: BlockingMedia, tmp_path: Path
) -> None:
    """Back from a check still probing, Edit selection, Save selection: the save waits, then the check opens again."""
    _job_in_review(ports, tmp_path)
    runner = RecordingRunner(Backend(ports))
    window = settled_window(qtbot, runner, tmp_path)
    window.context.hooks.run()
    window.context.signals.open_step.emit(BATCH_ID, CHECK)
    wait_for(qtbot, media.entered.is_set, "the check probing the podcast")
    footer = _edited_after_back(qtbot, window)
    _click(qtbot, footer.save_button)
    held = (footer.hint.text(), footer.save_button.isEnabled(), [request.action for request in runner.requests])
    with qtbot.waitSignal(window.context.signals.open_step, timeout=WAIT_MS) as opened:
        media.release.set()
    view = jobs_page(window).page_view
    wait_for(qtbot, lambda: _shows_step(window, view, CHECK) and not window.busy())
    assert (held[:2], "edit_batch" in held[2]) == (("Saving…", False), False)
    assert (opened.args, window.dialog) == ([BATCH_ID, CHECK], None)
