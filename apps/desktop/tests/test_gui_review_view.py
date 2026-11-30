"""The review page in the window (pytest-qt, offscreen; plan m6 M6.8).

The window runs over a batch in review through `QtExecutor`: Review on the job page opens the
page on the Jobs page, a combo box's choice waits for Apply (its widget kept in place), Remove
goes through the backend's confirmation dialog, the filters narrow the tables, and a hidden page
sends nothing when its job changes.
"""

import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtTest import QAbstractItemModelTester, QTest
from PySide6.QtWidgets import QComboBox, QPushButton, QStyle, QStyleOptionComboBox
from pytestqt.qtbot import QtBot

from support.batches import FILM, FIRST_BATCH_ID, SILENT
from support.gated import uploads, wait_for
from support.gui import qt_messages
from support.jobs import RecordingRunner
from support.parity import Leg
from support.review import large_review, review_area, review_leg
from support.selection import HeldUploads
from support.selection_window import ChangedSpans, released, settled_window
from transcribe_ui.batches.responses import BatchDetail, BatchReview
from transcribe_ui.gui.constants import LONG_POOL_THREADS, PAGE_JOBS, REPAINT_TIMER_NAME
from transcribe_ui.gui.dialogs import ConfirmationDialog
from transcribe_ui.gui.jobs.view import JobsPage
from transcribe_ui.gui.review import index as index_module
from transcribe_ui.gui.review.constants import CHOICE_COLUMN, STATUS_COLUMN, TICK_COLUMN, ReviewTab
from transcribe_ui.gui.review.index import ReviewIndex
from transcribe_ui.gui.review.table import ReviewTableModel
from transcribe_ui.gui.review.view import ReviewPage
from transcribe_ui.gui.review.widgets import ReviewTable
from transcribe_ui.gui.shell import MainWindow

EN: Final = "en"
# The embedded-subtitle table.
SUBTITLES: Final[ReviewTab] = "subtitles"
HU: Final = "hu"
# The film's English text subtitle, among its options.
EXTRACT_ENGLISH = 2
# The rows of the embedded-subtitle table: the film in English and Hungarian, the silent video in Hungarian.
SUBTITLE_ROWS = 3
# The silent video's row in the embedded-subtitle table.
SILENT_ROW = 2


@pytest.fixture
def leg(tmp_path: Path) -> Iterator[Leg]:
    """Return a leg whose first batch is in review."""
    with review_leg(tmp_path / "leg") as created:
        yield created


@pytest.fixture
def runner(leg: Leg) -> RecordingRunner:
    """Return a runner that records every request sent to the leg's backend."""
    return RecordingRunner(leg.backend)


@pytest.fixture
def window(qtbot: QtBot, runner: RecordingRunner, tmp_path: Path) -> MainWindow:
    """Return the window over the leg; its calls finish before pytest-qt closes it."""
    return settled_window(qtbot, runner, tmp_path)


def _jobs(window: MainWindow) -> JobsPage:
    page = window.pages.page(PAGE_JOBS)
    assert isinstance(page, JobsPage)
    return page


def _review(window: MainWindow) -> ReviewPage:
    page = _jobs(window).page_view.pages["check"]
    assert isinstance(page, ReviewPage)
    return page


def _subtitles(page: ReviewPage) -> ReviewTable:
    return page.tabs.tables[SUBTITLES]


def _rows_table(page: ReviewPage) -> ReviewTable:
    """Return the embedded-subtitle table."""
    return page.tabs.tables[SUBTITLES]


def _rows_of(page: ReviewPage) -> ReviewTableModel:
    """Return the model of the embedded-subtitle table."""
    return page.tabs.tables[SUBTITLES].rows


def _opened(qtbot: QtBot, window: MainWindow) -> ReviewPage:
    """Open the first batch's review and wait for its tables."""
    window.context.signals.open_review.emit(FIRST_BATCH_ID)
    page = _review(window)
    rows = page.tabs.tables[SUBTITLES].rows
    wait_for(qtbot, lambda: rows.rowCount() == SUBTITLE_ROWS)
    return page


def _text(table: ReviewTable, row: int, column: int) -> object:
    return table.rows.data(table.rows.index(row, column))


def _names(table: ReviewTable) -> list[tuple[str, str | None]]:
    shapes = [table.rows.row(row).shape for row in range(table.rows.rowCount())]
    return [(shape.file_name, shape.language) for shape in shapes]


def _edit(table: ReviewTable, row: int) -> QComboBox:
    """Start editing a row's choice as a click does; return its combo box."""
    index = table.rows.index(row, CHOICE_COLUMN)
    table.clicked.emit(index)
    combo = table.indexWidget(index)
    assert isinstance(combo, QComboBox)
    return combo


def test_review_opens_the_page_on_the_jobs_page(qtbot: QtBot, window: MainWindow) -> None:
    """`open_review` shows the job page at step 2, the check, with the job's files checked."""
    page = _opened(qtbot, window)
    assert window.pages.current_page() == PAGE_JOBS
    job_page = _jobs(window).page_view
    assert (_jobs(window).currentWidget(), job_page.stack.currentWidget()) == (job_page, page)
    assert _names(_subtitles(page)) == [(FILM, EN), (FILM, HU), (SILENT, HU)]
    states = [step.state for step in job_page.steps.steps]
    assert states == ["done", "current", "upcoming", "upcoming", "upcoming"]
    wait_for(qtbot, page.action_row.primary_button.isEnabled)
    assert not window.statusBar().currentMessage()


def _choose_in_cell(qtbot: QtBot, page: ReviewPage, option: int) -> None:
    """Pick an option in the first row's combo box, as a click and a choice do; wait until the editor closed."""
    table = _subtitles(page)
    wait_for(qtbot, page.model.editable)
    combo = _edit(table, 0)
    combo.setCurrentIndex(option)
    combo.activated.emit(option)
    wait_for(qtbot, lambda: _text(table, 0, STATUS_COLUMN) == "Changed; not applied yet")
    wait_for(qtbot, lambda: not table.findChildren(QComboBox))


def _defaults(page: ReviewPage) -> list[str]:
    """Return the buttons a stray Enter would press (default or auto-default)."""
    buttons = page.findChildren(QPushButton)
    return [button.text() for button in buttons if button.autoDefault() or button.isDefault()]


def test_a_choice_waits_for_apply(qtbot: QtBot, window: MainWindow) -> None:
    """A choice made in the cell's combo box marks the row; Apply stores it; no button reacts to a stray Enter."""
    page = _opened(qtbot, window)
    table = _subtitles(page)
    _choose_in_cell(qtbot, page, EXTRACT_ENGLISH)
    actions = page.action_row
    wait_for(qtbot, actions.apply_button.isEnabled)
    enabled = (actions.primary_button.isEnabled(), actions.hint.text(), _defaults(page))
    assert enabled == (False, "Apply or discard your changes before changing the filters or uploading.", [])
    actions.apply_button.click()
    wait_for(qtbot, lambda: not actions.apply_button.isVisible())
    wait_for(qtbot, lambda: _text(table, 0, STATUS_COLUMN) == "")
    assert _text(table, 0, CHOICE_COLUMN) == "Extract subtitle 1: eng, subrip"


def test_remove_goes_through_the_confirmation_dialog(qtbot: QtBot, window: MainWindow) -> None:
    """A ticked file is removed after the backend's question is confirmed in the dialog."""
    page = _opened(qtbot, window)
    table = _subtitles(page)
    tick = table.rows.index(SILENT_ROW, TICK_COLUMN)
    table.rows.setData(tick, Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    remove = page.action_row.remove_button
    wait_for(qtbot, remove.isEnabled)
    remove.click()
    wait_for(qtbot, lambda: isinstance(window.dialog, ConfirmationDialog))
    dialog = window.dialog
    assert isinstance(dialog, ConfirmationDialog)
    dialog.accept()
    wait_for(qtbot, lambda: _names(table) == [(FILM, EN), (FILM, HU)])
    assert not remove.isEnabled()


def _combo_width(combo: QComboBox, labels: list[str]) -> int:
    """Return the width the style needs to show the longest label in the combo box with its arrow."""
    option = QStyleOptionComboBox()
    combo.initStyleOption(option)
    longest = max(combo.fontMetrics().horizontalAdvance(label) for label in labels)
    needed = combo.style().sizeFromContents(QStyle.ContentsType.CT_ComboBox, option, QSize(longest, 1), combo)
    return needed.width()


def test_the_filters_narrow_the_tables(qtbot: QtBot, window: MainWindow, leg: Leg) -> None:
    """A language tick and a folder narrow the views through the backend."""
    page = _opened(qtbot, window)
    controls = page.controls
    wait_for(qtbot, lambda: HU in controls.languages.boxes)
    controls.languages.boxes[HU].setChecked(True)
    wait_for(qtbot, lambda: _names(page.tabs.tables["tracks"]) == [(FILM, HU)])
    labels = [controls.folder.itemText(index) for index in range(controls.folder.count())]
    assert labels == ["All folders", "Audio", "Movies"]
    layout = page.layout()
    assert layout is not None
    layout.activate()
    assert controls.folder.width() >= _combo_width(controls.folder, labels)
    movies = labels.index("Movies")
    controls.folder.setCurrentIndex(movies)
    controls.folder.activated.emit(movies)
    wait_for(qtbot, lambda: page.model.loader.filters.folder == str(leg.root / "media" / "Movies"))
    wait_for(qtbot, lambda: _names(_subtitles(page)) == [(FILM, HU), (SILENT, HU)])


def test_a_hidden_page_sends_nothing(qtbot: QtBot, window: MainWindow, runner: RecordingRunner) -> None:
    """Back (to step 1) hides the page: a change of its job sends no review until it is shown again."""
    page = _opened(qtbot, window)
    wait_for(qtbot, lambda: not window.busy())
    page.action_row.back_button.click()
    jobs = _jobs(window)
    wait_for(qtbot, lambda: jobs.page_view.stack.currentWidget() is jobs.page_view.details)
    wait_for(qtbot, lambda: not window.busy())
    reviews = sum(request.action == "review_batch" for request in runner.requests)
    window.context.signals.batches_changed.emit((FIRST_BATCH_ID,))
    wait_for(qtbot, lambda: not window.busy())
    assert sum(request.action == "review_batch" for request in runner.requests) == reviews
    window.context.signals.open_review.emit(FIRST_BATCH_ID)
    wait_for(qtbot, lambda: sum(request.action == "review_batch" for request in runner.requests) == reviews + 1)


# Files of the large review (a row each in the embedded-subtitle table).
LARGE = 20_000
# Repaints of the page while an upload or a probe reports progress.
PROGRESS_REPAINTS = 50
# Most seconds the rows of the large review may take to build: about 2 s on an idle machine,
# under about 5.5 s on Windows CI with tests on every CPU (never among the ten slowest tests,
# which started at 5.5-6 s); a quadratic build would take minutes. A ratio of two timed sizes
# was tried instead and was too noisy on loaded machines.
BUILD_LIMIT_S = 20


def _large_page(qtbot: QtBot, leg: Leg) -> ReviewPage:
    """Return the shown review page over a review of `LARGE` files."""
    area = review_area(leg)
    area.model.loader.loaded.review = large_review(LARGE)
    page = ReviewPage(area.model)
    qtbot.addWidget(page)
    page.show()
    return page


def _combos(page: ReviewPage) -> list[QComboBox]:
    return [combo for table in page.tabs.tables.values() for combo in table.findChildren(QComboBox)]


@dataclass
class _Counter:
    calls: int = 0

    def __call__(self, *_arguments: object) -> None:
        self.calls += 1


@dataclass
class _CountedBuild:
    """Counts the builds of the review index, then builds it."""

    build: Callable[[BatchReview, BatchDetail | None], ReviewIndex]
    calls: int = 0

    def __call__(self, review: BatchReview, detail: BatchDetail | None) -> ReviewIndex:
        self.calls += 1
        return self.build(review, detail)


def _progress(page: ReviewPage) -> _Counter:
    """Repaint the page as progress events do; return the counter of the subtitle table's resets."""
    resets = _Counter()
    rows = page.tabs.tables[SUBTITLES].rows
    rows.modelReset.connect(resets)
    for _ in range(PROGRESS_REPAINTS):
        page.model.changed()
        page.refresh()
    return resets


def test_a_large_review_costs_per_change(qtbot: QtBot, leg: Leg, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tens of thousands of rows: no widget per row, rows built once, progress repaints reset nothing, an edit repaints one row."""
    built = _CountedBuild(index_module.build_index)
    monkeypatch.setattr(index_module, "build_index", built)
    with qt_messages() as collected:
        page = _large_page(qtbot, leg)
        table = _subtitles(page)
        rows = table.rows
        tester = QAbstractItemModelTester(rows, QAbstractItemModelTester.FailureReportingMode.Warning)
        resets = _progress(page)
        spans = ChangedSpans()
        rows.dataChanged.connect(spans)
        page.model.editor.choose(rows.row(LARGE - 1).shape.options[1].choice)
        failures = [message for message in collected.messages if "FAIL" in message]
    assert (rows.rowCount(), built.calls, resets.calls, _combos(page)) == (LARGE, 1, 0, [])
    assert (spans.spans, _text(table, LARGE - 1, STATUS_COLUMN)) == ([(1, 0, 6)], "Changed; not applied yet")
    assert (tester.model() is rows, failures) == (True, [])


def test_a_large_review_is_indexed_fast() -> None:
    """The rows of two tables of tens of thousands of files each are built within `BUILD_LIMIT_S`."""
    review = large_review(LARGE)
    started = time.perf_counter()
    index = index_module.build_index(review, None)
    elapsed = time.perf_counter() - started
    sizes = [len(index.tabs[tab].shapes) for tab in ("subtitles", "tracks")]
    assert (sizes, elapsed < BUILD_LIMIT_S) == ([LARGE, LARGE], True), elapsed


def _queued_review(qtbot: QtBot, window: MainWindow, runner: HeldUploads) -> ReviewPage:
    """Open the review, fill the long pool with held uploads, then Check again: the review waits in its queue."""
    page = _opened(qtbot, window)
    wait_for(qtbot, page.model.editable)
    for request in uploads(LONG_POOL_THREADS):
        window.context.executor.submit(request, _ignore)
    wait_for(qtbot, lambda: runner.held == LONG_POOL_THREADS)
    page.controls.check_button.click()
    wait_for(qtbot, lambda: page.model.loader.loaded.state == "queued")
    return page


def _removed_silent(qtbot: QtBot, window: MainWindow, page: ReviewPage) -> None:
    """Tick the silent video, Remove it and confirm; wait until the removal answered."""
    rows = _rows_of(page)
    rows.setData(rows.index(SILENT_ROW, TICK_COLUMN), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    remove = page.action_row.remove_button
    wait_for(qtbot, remove.isEnabled)
    remove.click()
    wait_for(qtbot, lambda: isinstance(window.dialog, ConfirmationDialog))
    dialog = window.dialog
    assert isinstance(dialog, ConfirmationDialog)
    dialog.accept()
    wait_for(qtbot, lambda: not page.model.sender.acting())


def _apply_extract(qtbot: QtBot, page: ReviewPage) -> tuple[object, object]:
    """Choose the film's English subtitle and Apply; return the choice and status the row shows once applied."""
    _choose_in_cell(qtbot, page, EXTRACT_ENGLISH)
    wait_for(qtbot, page.action_row.apply_button.isEnabled)
    page.action_row.apply_button.click()
    draft = page.model.editor.draft
    wait_for(qtbot, lambda: not draft.keys() and not page.model.sender.acting())
    table = _subtitles(page)
    wait_for(qtbot, lambda: _text(table, 0, CHOICE_COLUMN) == "Extract subtitle 1: eng, subrip")
    return _text(table, 0, CHOICE_COLUMN), _text(table, 0, STATUS_COLUMN)


def _removed_row(page: ReviewPage) -> tuple[object, bool, bool]:
    """Return the silent video's status, and whether its tick and its choice can still be used."""
    rows = _rows_of(page)
    tick = rows.flags(rows.index(SILENT_ROW, TICK_COLUMN)) & Qt.ItemFlag.ItemIsUserCheckable
    choice = rows.flags(rows.index(SILENT_ROW, CHOICE_COLUMN)) & Qt.ItemFlag.ItemIsEditable
    return rows.data(rows.index(SILENT_ROW, STATUS_COLUMN)), bool(tick), bool(choice)


def test_a_queued_review_leaves_the_page_usable(qtbot: QtBot, leg: Leg, tmp_path: Path) -> None:
    """With the long pool full, Check again waits in its queue; choices, Apply and Remove still answer at once."""
    runner = HeldUploads(leg.backend)
    with released(runner):
        window = settled_window(qtbot, runner, tmp_path)
        page = _queued_review(qtbot, window, runner)
        status = page.controls.status
        wait_for(qtbot, lambda: status.text().startswith("Waiting to check the files; you can keep choosing"))
        applied = _apply_extract(qtbot, page)
        table = _rows_table(page)
        _removed_silent(qtbot, window, page)
        held = (runner.held, page.model.loader.loaded.state, _removed_row(page))
    assert applied == ("Extract subtitle 1: eng, subrip", "")
    assert held == (LONG_POOL_THREADS, "queued", ("Removed from the job", False, False))
    wait_for(qtbot, lambda: page.model.loader.loaded.state == "shown")
    wait_for(qtbot, lambda: _names(table) == [(FILM, EN), (FILM, HU)])
    assert _text(table, 0, CHOICE_COLUMN) == "Extract subtitle 1: eng, subrip"


def test_a_queued_check_holds_the_upload(qtbot: QtBot, leg: Leg, tmp_path: Path) -> None:
    """Check again waits in its queue: Start upload waits for it (its hint says so) and opens once it answered."""
    runner = HeldUploads(leg.backend)
    with released(runner):
        window = settled_window(qtbot, runner, tmp_path)
        page = _queued_review(qtbot, window, runner)
        upload = page.action_row.primary_button
        wait_for(qtbot, lambda: not upload.isEnabled())
        upload.click()
        assert (page.model.loader.loaded.state, page.model.uploads.status(FIRST_BATCH_ID)) == ("queued", None)
    wait_for(qtbot, upload.isEnabled)
    assert page.model.loader.loaded.state == "shown"


def test_a_commit_of_the_shown_choice_says_nothing(qtbot: QtBot, leg: Leg, tmp_path: Path) -> None:
    """While the job is held, committing the choice the row already shows (the editor lost the focus) is silent."""
    runner = HeldUploads(leg.backend)
    with released(runner):
        window = settled_window(qtbot, runner, tmp_path)
        page = _opened(qtbot, window)
        wait_for(qtbot, page.action_row.primary_button.isEnabled)
        page.action_row.primary_button.click()
        wait_for(qtbot, lambda: not page.model.editable())
        rows = _rows_of(page)
        shown = rows.row(0)
        assert shown.chosen is not None
        same = rows.setData(rows.index(0, CHOICE_COLUMN), shown.shape.options[shown.chosen].choice)
        unchanged = (same, window.statusBar().currentMessage())
        other = rows.setData(rows.index(0, CHOICE_COLUMN), shown.shape.options[EXTRACT_ENGLISH].choice)
        refused = (other, window.statusBar().currentMessage(), page.model.editor.draft.keys())
    assert unchanged == (True, "")
    assert refused == (False, "The job is busy; your choice was not kept. Choose again when it is free.", ())


def _ignore(_response: object) -> None:
    """Answer of a call nobody waits for."""


def test_every_entry_checks_before_the_upload(qtbot: QtBot, window: MainWindow) -> None:
    """Back to step 1 and the check again: Start upload waits for this entry's check, then can be pressed (T6)."""
    page = _opened(qtbot, window=window)
    upload = page.action_row.primary_button
    wait_for(qtbot, upload.isEnabled)
    page.action_row.back_button.click()
    job_page = _jobs(window).page_view
    wait_for(qtbot, lambda: job_page.stack.currentWidget() is job_page.details)
    QTest.mouseClick(job_page.steps.titles["check"], Qt.MouseButton.LeftButton)
    assert (job_page.stack.currentWidget(), upload.isEnabled()) == (page, False)
    assert page.action_row.hint.text() == "The upload waits until the files are checked."
    wait_for(qtbot, upload.isEnabled)


def test_a_stopped_check_keeps_the_upload_waiting(qtbot: QtBot, leg: Leg, tmp_path: Path) -> None:
    """A check still queued, then stopped by the user: Start upload stays disabled until Check again finished."""
    runner = HeldUploads(leg.backend)
    with released(runner):
        window = settled_window(qtbot, runner, tmp_path)
        page = _queued_review(qtbot, window, runner)
        upload = page.action_row.primary_button
        wait_for(qtbot, lambda: not upload.isEnabled())
        page.controls.stop_button.click()
        wait_for(qtbot, lambda: page.model.loader.loaded.state == "stopped")
        repaint = page.findChild(QTimer, REPAINT_TIMER_NAME)
        assert isinstance(repaint, QTimer)
        wait_for(qtbot, lambda: not repaint.isActive())
        assert not upload.isEnabled()
    page.controls.check_button.click()
    wait_for(qtbot, upload.isEnabled)
