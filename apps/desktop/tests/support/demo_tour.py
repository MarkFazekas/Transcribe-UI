"""The user's steps of the screenshot tour (plan m8 M8.6): a demo job from the files to the download.

Built on the end-to-end flow's waits and navigation (`support/flow_window.py`); each step waits
until every call it caused has answered. The simulated worker (`support/demo.py`) changes the demo
leg's cloud between the poll's intervals.
"""

from dataclasses import dataclass
from pathlib import Path

import pytest
from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QFileDialog,
    QLabel,
    QPushButton,
    QTabBar,
    QWidget,
)
from pytestqt.qtbot import QtBot

from support.batches import FIRST_BATCH_ID
from support.cloud import ManualTimers
from support.demo import DEMO_LANGUAGES, DEMO_MEDIA, worker_finished, worker_transcribing
from support.flow_window import (
    WAIT_MS,
    cloud_page,
    entries,
    finished_after,
    job_button,
    jobs_page,
    navigate,
    settle,
    wait,
)
from support.launch_legs import LaunchLegs
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.ports import Ports
from transcribe_ui.batches.classes import GetBatchRequest
from transcribe_ui.batches.responses import BatchDetail, GetBatchResponse
from transcribe_ui.gui.activity_view import ActivityPanel
from transcribe_ui.gui.cloud.start_view import StartDialog
from transcribe_ui.gui.constants import PAGE_NEW_JOB
from transcribe_ui.gui.dialogs import ConfirmationDialog
from transcribe_ui.gui.download.install import DownloadArea
from transcribe_ui.gui.download.view import DownloadStepPage
from transcribe_ui.gui.review.view import ReviewPage
from transcribe_ui.gui.selection.view import NewJobPage
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.gui.steps.view import StepTitle
from transcribe_ui.runs.classes import ListRunsRequest
from transcribe_ui.runs.responses import ListRunsResponse

# The activity panel's button that removes a finished row.
DISMISS = "Dismiss"


@dataclass
class Demo:
    """The window over the demo leg, its ports and leg (for the simulated worker), the poll's manual timer, the library."""

    window: MainWindow
    ports: Ports
    legs: LaunchLegs
    timers: ManualTimers
    folder: Path


def _view_texts(view: QAbstractItemView) -> list[str]:
    model = view.model()
    if model is None:
        return []
    top = QModelIndex()
    rows = range(model.rowCount(top))
    # A list model's `columnCount` is private in PySide6; it has one column.
    columns = range(1 if isinstance(model, QAbstractListModel) else model.columnCount(top))
    cells = (model.index(row, column) for row in rows for column in columns)
    shown = (model.data(cell) for cell in cells)
    return [str(cell_text) for cell_text in shown if cell_text is not None]


def shown_texts(widget: QWidget) -> str:
    """Return the texts the widget shows, one per line: its visible labels, buttons, tabs and item views' top rows.

    A child hidden from the widget (on another page of a stack, say) is left out.
    """
    texts = [label.text() for label in _visible(widget, QLabel)]
    buttons = _visible(widget, QAbstractButton)
    # A step title paints its own text; the button's text stays empty.
    texts.extend(button.shown_text() if isinstance(button, StepTitle) else button.text() for button in buttons)
    for tabs in _visible(widget, QTabBar):
        texts.extend(tabs.tabText(index) for index in range(tabs.count()))
    for view in _visible(widget, QAbstractItemView):
        texts.extend(_view_texts(view))
    return "\n".join(texts)


def _visible[ChildT: QWidget](widget: QWidget, kind: type[ChildT]) -> list[ChildT]:
    return [child for child in widget.findChildren(kind) if child.isVisibleTo(widget)]


def new_job(qtbot: QtBot, demo: Demo, monkeypatch: pytest.MonkeyPatch) -> NewJobPage:
    """New job: choose the library (the system dialog answers it), tick it and both languages; return the page."""
    window = demo.window
    navigate(qtbot, window, PAGE_NEW_JOB)
    page = window.pages.page(PAGE_NEW_JOB)
    assert isinstance(page, NewJobPage)
    boxes = page.footer.languages.boxes
    wait(qtbot, lambda: all(code in boxes for code in DEMO_LANGUAGES))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_arguments: str(demo.folder))
    page.folder_bar.choose_button.click()
    tree = page.tree_area.tree_model
    wait(qtbot, lambda: tree.rowCount() == 1)
    assert tree.setData(tree.index(0, 0), Qt.CheckState.Checked.value, Qt.ItemDataRole.CheckStateRole)
    for code in DEMO_LANGUAGES:
        if not boxes[code].isChecked():
            boxes[code].click()
    page.tree_area.tree.expandAll()
    settle(qtbot, window, lambda: page.footer.totals.text().startswith(f"{len(DEMO_MEDIA)} files selected"))
    return page


def create_confirmed(qtbot: QtBot, window: MainWindow, page: NewJobPage) -> None:
    """Create job; a lecture already has an English subtitle, so the app asks first: Confirm."""
    footer = page.footer
    settle(qtbot, window, footer.save_button.isEnabled)
    footer.save_button.click()
    wait(qtbot, lambda: isinstance(window.dialog, ConfirmationDialog))
    dialog = window.dialog
    assert isinstance(dialog, ConfirmationDialog)
    # Created, the job goes on to its check (requirements Q39).
    with qtbot.waitSignal(window.context.signals.open_step, timeout=WAIT_MS):
        dialog.confirm_button.click()
    settle(qtbot, window)


def reviewed(qtbot: QtBot, window: MainWindow) -> ReviewPage:
    """Open step 2, the check (as its step title does); return it once it checked the files."""
    window.context.signals.open_step.emit(FIRST_BATCH_ID, "check")
    page = jobs_page(window).page_view
    review = page.pages["check"]
    assert isinstance(review, ReviewPage)
    wait(qtbot, lambda: page.stack.currentWidget() is review)
    settle(qtbot, window, review.action_row.primary_button.isEnabled)
    return review


def upload(qtbot: QtBot, window: MainWindow, review: ReviewPage) -> None:
    """Start upload (step 3); once it finished (step 4 shows), Dismiss its row of the activity panel."""
    before = entries(window)
    review.action_row.primary_button.click()
    finished_after(qtbot, window, before, "run_upload")
    panel = window.findChild(ActivityPanel)
    assert isinstance(panel, ActivityPanel)
    # The panel adds the row on its own repaint timer, which may not have run yet.
    wait(qtbot, lambda: _dismiss_buttons(panel))
    _dismiss_buttons(panel)[0].click()
    settle(qtbot, window, lambda: not entries(window))


def _dismiss_buttons(panel: ActivityPanel) -> list[QPushButton]:
    return [button for button in panel.findChildren(QPushButton) if button.text() == DISMISS]


def start(qtbot: QtBot, window: MainWindow, dialog: StartDialog) -> None:
    """The start dialog's Start; the run shows on the Cloud page."""
    dialog.start_button.click()
    runs = cloud_page(window).history.runs
    settle(qtbot, window, lambda: not dialog.isVisible() and runs.run_active())


def _batch(ports: Ports) -> BatchDetail:
    answer = Backend(ports).execute(GetBatchRequest(action="get_batch", batch_id=FIRST_BATCH_ID))
    assert isinstance(answer, GetBatchResponse), answer
    return answer.batch


def _run_id(ports: Ports) -> str:
    answer = Backend(ports).execute(ListRunsRequest(action="list_runs"))
    assert isinstance(answer, ListRunsResponse), answer
    return answer.runs[0].run.run_id


def transcribing(qtbot: QtBot, demo: Demo) -> None:
    """The worker has done some transcriptions; the poll's interval passes."""
    worker_transcribing(demo.legs.clouds[0], demo.legs.stores[0], _run_id(demo.ports), _batch(demo.ports))
    demo.timers.poll.fire()
    settle(qtbot, demo.window)


def transcribed(qtbot: QtBot, demo: Demo) -> None:
    """The worker finished; the poll's interval passes."""
    worker_finished(demo.legs.clouds[0], demo.legs.stores[0], _run_id(demo.ports), _batch(demo.ports))
    demo.timers.poll.fire()
    settle(qtbot, demo.window)


def download_step(qtbot: QtBot, window: MainWindow) -> DownloadStepPage:
    """Open the job's step 5, the download; return it once its plan can download."""
    window.context.signals.open_step.emit(FIRST_BATCH_ID, "download")
    area = window.findChild(DownloadArea)
    assert isinstance(area, DownloadArea)
    page = area.page
    assert page is not None
    wait(qtbot, lambda: page.shows(FIRST_BATCH_ID))
    download = job_button(qtbot, window, FIRST_BATCH_ID, "download")
    wait(qtbot, download.isEnabled)
    return page
