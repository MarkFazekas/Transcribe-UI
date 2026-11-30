"""Clicking through every job's steps in the window (requirements T10, "clicked through end to end").

The window runs offscreen over the seeded scenarios, one job per phase and situation of the job
flow's state table (plan m8 M8.14, M8.15). Each job is opened by a click on its navigation entry (a finished one from
the jobs list); then every title of the step bar is clicked: a step that can be opened shows
(its page, the step bar and the navigation follow it), one that cannot is disabled and a click
on it changes nothing. On every step page shown, at most one primary is visible and it is the
rightmost button of its row; Back and Next (the primary of an earlier step) are clicked too and
land where the flow says. Every Cloud section is clicked through its navigation entry, Delete and
the maintenance buttons sit apart on the left, and step 5 is the download page. The GUI
end-to-end flow (`test_gui_end_to_end.py`) walks a job forward through every step with the same
clicks.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QWidget
from pytestqt.qtbot import QtBot

from support.actions import ADOPTED, COPYING_RETRY, PAST_RETRY, REMOVED, scenario_batch_id
from support.gated import wait_for
from support.step_window import jobs_of, scenario_window
from transcribe_ui.batches.responses import BatchSummary
from transcribe_ui.gui.accent import PrimaryButton
from transcribe_ui.gui.action_bar import ActionBar
from transcribe_ui.gui.cloud.constants import CLOUD_SECTIONS, MACHINES_SECTION, RUN_SECTION
from transcribe_ui.gui.cloud.view import CloudPage
from transcribe_ui.gui.constants import PAGE_CLOUD, PAGE_JOBS
from transcribe_ui.gui.download.view import DownloadStepPage
from transcribe_ui.gui.jobs.job_page import JobPageView
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.gui.steps.constants import STEPS, StepKey
from transcribe_ui.gui.texts import cloud_section_title
from transcribe_ui.gui.upload.view import UploadPage
from transcribe_ui.upload.responses import RunUploadResponse

# A job at step 3, its upload stopped; a job at step 4.
UPLOADED = "uploading_done"
READY = "ready"
# One job per row of the state table (architecture §3.1 "Job flow").
WALKED = (
    "composing",
    "reviewing_open",
    "reviewing_done",
    "uploading",
    UPLOADED,
    READY,
    "transcribed_flagged",
    "downloaded_no_speech",
    "downloaded_hidden",
    "cleaned",
    COPYING_RETRY,
    PAST_RETRY,
    ADOPTED,
    REMOVED,
)


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> Iterator[MainWindow]:
    """Return the window over the seeded scenarios with the jobs list loaded."""
    with scenario_window(qtbot, tmp_path) as shown:
        wait_for(qtbot, lambda: bool(jobs_of(shown).list_view.model.rows))
        yield shown


def _settled(qtbot: QtBot, window: MainWindow) -> None:
    page = jobs_of(window).page_view
    wait_for(qtbot, lambda: page.navigator.requested is None and not window.busy())


def _open(qtbot: QtBot, window: MainWindow, name: str) -> JobPageView:
    """Open the job by a click on its navigation entry, or from the jobs list when it has none."""
    batch_id = scenario_batch_id(name)
    navigation = window.pages.navigation
    row = navigation.sub_row(PAGE_JOBS, (batch_id, ""))
    if row is None:
        jobs = jobs_of(window)
        window.context.signals.open_jobs.emit()
        listed = [shown.batch_id for shown in jobs.list_view.model.rows]
        if batch_id not in listed:
            jobs.list_view.show_hidden.click()
            wait_for(qtbot, lambda: batch_id in [shown.batch_id for shown in jobs.list_view.model.rows])
            listed = [shown.batch_id for shown in jobs.list_view.model.rows]
        jobs.list_view.table.selectRow(listed.index(batch_id))
        jobs.list_view.open_button.click()
    else:
        box = navigation.visualRect(navigation.model().index(row, 0))
        QTest.mouseClick(navigation.viewport(), Qt.MouseButton.LeftButton, pos=box.center())
    page = jobs_of(window).page_view
    wait_for(qtbot, lambda: page.model.batch_id == batch_id)
    _settled(qtbot, window)
    return page


def _visible_buttons(row: ActionBar) -> list[QPushButton]:
    """Return the row's visible buttons from left to right."""
    shown = [button for button in row.findChildren(QPushButton) if button.isVisibleTo(row)]
    return sorted(shown, key=lambda button: button.mapTo(row, button.rect().topLeft()).x())


def _one_primary_rightmost(page: JobPageView) -> bool:
    """Return whether the shown step's row has at most one primary, and it is its rightmost button."""
    buttons = _visible_buttons(page.action_bar)
    primaries = [button for button in buttons if isinstance(button, PrimaryButton)]
    return len(primaries) <= 1 and (not primaries or buttons[-1] is primaries[0])


def _primary_as_flow_says(page: JobPageView) -> bool:
    """Return whether the shown step's primary is the flow's: hidden without one, else its label."""
    navigator = page.navigator
    expected = navigator.flow().primary(navigator.shown)
    button = page.action_bar.primary_button
    if expected is None:
        return not button.isVisible()
    return button.isVisible() and button.text() == expected.label


def _click(qtbot: QtBot, window: MainWindow, widget: QWidget, at: QPoint | None = None) -> None:
    """Click `widget` (at `at`, else its centre) and wait until the window settled."""
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=widget.rect().center() if at is None else at)
    _settled(qtbot, window)


def _click_title(qtbot: QtBot, window: MainWindow, page: JobPageView, key: StepKey) -> list[str]:
    """Click the title of `key`; return what went wrong (its step, the navigation's selection, the primary)."""
    # The flow as the window knows it now (a check may have changed the job meanwhile).
    flow = page.navigator.flow()
    before = page.navigator.shown
    title = page.steps.titles[key]
    _click(qtbot, window, title)
    shown = page.navigator.shown
    expected = key if flow.reachable(key) else before
    selected = window.pages.navigation.currentRow()
    step_row = window.pages.navigation.sub_row(PAGE_JOBS, (page.model.batch_id or "", shown))
    checks = {
        f"{key}: shown {shown}, expected {expected}": title.isEnabled() == flow.reachable(key) and shown == expected,
        f"{key}: the navigation selects row {selected}, not {step_row}": selected == step_row,
        f"{key}: not one primary on the right": _one_primary_rightmost(page),
        f"{key}: the primary reads {page.action_bar.primary_button.text()!r}": _primary_as_flow_says(page),
    }
    return [problem for problem, fine in checks.items() if not fine]


def _walk_titles(qtbot: QtBot, window: MainWindow, page: JobPageView) -> list[str]:
    """Click every step title; return what went wrong (empty: every step behaved as its flow says)."""
    return [problem for key in STEPS for problem in _click_title(qtbot, window, page, key)]


def _walk_back(qtbot: QtBot, window: MainWindow, page: JobPageView) -> list[str]:
    """From the last step that opens, click Back down to the first; return what went wrong."""
    wrong = []
    reachable: list[StepKey] = [step.key for step in page.navigator.flow().steps if step.reachable]
    _click(qtbot, window, page.steps.titles[reachable[-1]])
    for expected in reversed(reachable[:-1]):
        _click(qtbot, window, page.action_bar.back_button)
        if page.navigator.shown != expected:
            wrong.append(f"Back: {page.navigator.shown}, expected {expected}")
    if page.action_bar.back_button.isVisible():
        wrong.append("Back shows on the first step")
    return wrong


def _step_on(qtbot: QtBot, window: MainWindow, page: JobPageView) -> None:
    """Go one step towards the current one: Next where the flow has it, else the next title."""
    flow = page.navigator.flow()
    shown = page.navigator.shown
    primary = flow.primary(shown)
    if primary is not None and primary.key == "next":
        _click(qtbot, window, page.action_bar.primary_button)
    else:
        _click(qtbot, window, page.steps.titles[flow.forward(shown) or flow.landing])


def _walk_next(qtbot: QtBot, window: MainWindow, page: JobPageView) -> list[str]:
    """From the first step up to the job's current step; return what went wrong.

    A job that lands on step 1 has none to walk: its step 1 shows the flow's current primary.
    """
    wrong = []
    flow = page.navigator.flow()
    for _ in STEPS:
        if page.navigator.shown == flow.landing:
            break
        _step_on(qtbot, window, page)
        if not _primary_as_flow_says(page):
            wrong.append(f"{page.navigator.shown}: the primary reads {page.action_bar.primary_button.text()!r}")
    current = flow.current_primary
    landed = page.navigator.shown == flow.landing
    if not landed or (current is not None and page.action_bar.primary_button.text() != current.label):
        wrong.append(f"stopped at {page.navigator.shown} with {page.action_bar.primary_button.text()!r}")
    return wrong


@pytest.mark.parametrize("name", WALKED)
def test_every_step_is_clicked_through(qtbot: QtBot, window: MainWindow, name: str) -> None:
    """The job opens at its step; each title opens its step or is disabled; one primary on the right; Back and Next."""
    page = _open(qtbot, window, name)
    flow = page.navigator.flow()
    assert page.navigator.shown == flow.landing
    assert not _walk_titles(qtbot, window, page)
    assert not _walk_back(qtbot, window, page)
    assert not _walk_next(qtbot, window, page)


def test_the_cloud_page_jumps_to_the_job(qtbot: QtBot, window: MainWindow) -> None:
    """A job link elsewhere (the run panel's, the error dialog's "Open the job") opens the job at its current step."""
    window.context.signals.open_cloud.emit("run")
    window.context.signals.open_job.emit(scenario_batch_id(READY))
    page = jobs_of(window).page_view
    wait_for(qtbot, lambda: page.model.batch_id == scenario_batch_id(READY))
    _settled(qtbot, window)
    assert (window.pages.current_page(), page.navigator.shown) == (PAGE_JOBS, "transcription")


def test_a_finished_upload_says_so(qtbot: QtBot, window: MainWindow) -> None:
    """Step 3 of a job past its upload says the upload is complete (not that it can be resumed), with no primary."""
    page = _open(qtbot, window, READY)
    _click(qtbot, window, page.steps.titles["upload"])
    upload = page.pages["upload"]
    assert isinstance(upload, UploadPage)
    assert (upload.state.text(), page.action_bar.primary_button.text()) == ("The upload is complete.", "Next")


def _answer(page: JobPageView, batch_id: str, summary: BatchSummary | None = None) -> None:
    """Make the window's upload tracker report an upload of `batch_id` that answered `ready`, and tell the navigator."""
    if summary is None:
        assert page.model.detail is not None
        summary = page.model.detail.summary
    answer = RunUploadResponse(
        batch=summary,
        outcome=READY,
        items_in_review=(),
        uploaded_objects=0,
        extracted_subtitles=0,
        deleted_objects=0,
        sweep_skipped=False,
    )
    page.navigator.window.upload_finished = lambda finished_id: answer if finished_id == batch_id else None
    page.navigator.upload_changed(batch_id)


def test_another_jobs_upload_moves_nothing(qtbot: QtBot, window: MainWindow) -> None:
    """Watching job A's step 3: the upload of job B answering moves nothing (Q41)."""
    page = _open(qtbot, window, UPLOADED)
    assert page.navigator.shown == "upload"
    _answer(page, scenario_batch_id(READY))
    _settled(qtbot, window)
    assert (page.model.batch_id, page.navigator.shown) == (scenario_batch_id(UPLOADED), "upload")


def test_an_answer_on_the_files_moves_nothing(qtbot: QtBot, window: MainWindow) -> None:
    """On step 1 of the job: its upload answering moves nothing."""
    page = _open(qtbot, window, UPLOADED)
    _click(qtbot, window, page.steps.titles["files"])
    _answer(page, scenario_batch_id(UPLOADED))
    _settled(qtbot, window)
    assert page.navigator.shown == "files"


def test_an_answer_on_the_upload_opens_the_step(qtbot: QtBot, window: MainWindow) -> None:
    """On step 3: the answer loads the job and opens its current step by that summary (here still 3)."""
    page = _open(qtbot, window, UPLOADED)
    _answer(page, scenario_batch_id(UPLOADED))
    assert page.navigator.requested == ""
    _settled(qtbot, window)
    assert page.navigator.shown == "upload"


def test_a_deleted_jobs_upload_moves_nothing(qtbot: QtBot, window: MainWindow) -> None:
    """The open job deleted (closed), then its upload answers: nothing opens."""
    page = _open(qtbot, window, UPLOADED)
    batch_id = scenario_batch_id(UPLOADED)
    assert page.model.detail is not None
    summary = page.model.detail.summary
    # What a confirmed Delete runs (`commands.on_deleted`); Delete shows on steps 1 and 2 only (Q48).
    jobs_of(window).close_job(batch_id)
    _answer(page, batch_id, summary)
    _settled(qtbot, window)
    assert (page.model.batch_id, page.navigator.requested, page.navigator.shown) == (None, None, "files")


def _click_row(qtbot: QtBot, window: MainWindow, row: int) -> None:
    """Click the navigation's entry at `row` as the user does."""
    navigation = window.pages.navigation
    box = navigation.visualRect(navigation.model().index(row, 0))
    _click(qtbot, window, navigation.viewport(), box.center())


def _cloud_row(window: MainWindow, section: str) -> int | None:
    """Return the navigation's row of a Cloud section (the current run: Cloud's own entry)."""
    navigation = window.pages.navigation
    if section == RUN_SECTION:
        return navigation.page_row(PAGE_CLOUD)
    return navigation.sub_row(PAGE_CLOUD, (PAGE_CLOUD, section))


def _spoken(window: MainWindow, row: int) -> str:
    """Return what screen readers say for a navigation entry: its accessible name, else its text."""
    entry = window.pages.navigation.item(row)
    return str(entry.data(Qt.ItemDataRole.AccessibleTextRole) or entry.text())


def _section_spoken(section: str) -> str:
    """Return a Cloud section's spoken name: it names the page (Cloud's own entry is the page's name)."""
    own_names: dict[str, str] = {RUN_SECTION: "Cloud"}
    return own_names.get(section, f"Cloud: {cloud_section_title(section)}")


@pytest.mark.parametrize("section", [*CLOUD_SECTIONS[1:], RUN_SECTION])
def test_every_cloud_section_is_clicked_through(qtbot: QtBot, window: MainWindow, section: str) -> None:
    """Each entry below Cloud shows its section alone, selected in the navigation; Cloud itself shows the current run.

    From the open job's step the entry goes to Cloud, and the job's entry brings the job back at its step.
    """
    page = _open(qtbot, window, READY)
    cloud = window.pages.page(PAGE_CLOUD)
    assert isinstance(cloud, CloudPage)
    row = _cloud_row(window, section)
    assert row is not None
    _click_row(qtbot, window, row)
    shown = [name for name in CLOUD_SECTIONS if cloud.section(name).isVisible()]
    navigation = window.pages.navigation
    assert (window.pages.current_page(), cloud.shown, shown, navigation.currentRow()) == (
        PAGE_CLOUD,
        section,
        [section],
        row,
    )
    spoken = _spoken(window, row)
    job_row = navigation.sub_row(PAGE_JOBS, (scenario_batch_id(READY), ""))
    assert job_row is not None
    _click_row(qtbot, window, job_row)
    back = (window.pages.current_page(), page.navigator.shown)
    assert (back, spoken) == ((PAGE_JOBS, "transcription"), _section_spoken(section))


def test_the_links_lead_to_their_cloud_sections(qtbot: QtBot, window: MainWindow) -> None:
    """`open_cloud` with a section (the attention banner's, the status bar's links) shows it; Cloud's entry the run."""
    cloud = window.pages.page(PAGE_CLOUD)
    assert isinstance(cloud, CloudPage)
    window.context.signals.open_cloud.emit(MACHINES_SECTION)
    wait_for(qtbot, lambda: cloud.shown == MACHINES_SECTION)
    assert (window.pages.current_page(), cloud.shown) == (PAGE_CLOUD, MACHINES_SECTION)
    _click_row(qtbot, window, window.pages.navigation.page_row(PAGE_CLOUD))
    assert cloud.shown == RUN_SECTION


@pytest.mark.parametrize(
    ("name", "step", "kept_apart"),
    [
        ("composing", "files", ["delete"]),
        ("reviewing_done", "check", ["delete"]),
        ("transcribed_flagged", "download", ["cleanup_audio", "cleanup_everything"]),
    ],
)
def test_deletes_are_kept_apart_on_the_left(
    qtbot: QtBot, window: MainWindow, name: str, step: StepKey, kept_apart: list[str]
) -> None:
    """Delete on steps 1 and 2, the cleanups on step 5: in the row's destructive group, left of the primary (Q48)."""
    page = _open(qtbot, window, name)
    _click(qtbot, window, page.steps.titles[step])
    row = page.action_bar
    destructive = row.destructive.buttons
    primary = row.primary_button
    assert sorted(destructive) == kept_apart
    left_of_primary = all(
        button.mapTo(row, button.rect().topRight()).x() < primary.x() for button in destructive.values()
    )
    gone = [button for button in page.findChildren(QPushButton) if button.text() in {"All jobs", "Back to the job"}]
    assert (left_of_primary, primary.isVisible(), gone) == (True, True, [])


def test_step_five_downloads_and_maintains(qtbot: QtBot, window: MainWindow) -> None:
    """A transcribed job lands on its download page: Download on the right, Retry ticked files beside it, Results a tab."""
    page = _open(qtbot, window, "transcribed_flagged")
    download = page.pages["download"]
    assert isinstance(download, DownloadStepPage)
    assert (page.navigator.shown, page.stack.currentWidget()) == ("download", download)
    row = page.action_bar
    assert (row.primary_button.text(), "retry" in row.secondary.buttons) == ("Download", True)
    tab_bar = download.tabs.tabBar()
    QTest.mouseClick(tab_bar, Qt.MouseButton.LeftButton, pos=tab_bar.tabRect(1).center())
    wait_for(qtbot, lambda: download.tabs.currentWidget() is download.transcriptions)
    table = download.transcriptions.table
    assert not table.isColumnHidden(0), "Results show the Retry tick boxes"
