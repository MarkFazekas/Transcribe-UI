"""Clicking through every job's steps in the window (requirements T10, "clicked through end to end").

The window runs offscreen over the seeded scenarios, one job per phase and situation of the job
flow's state table. Each job is opened by a click on its navigation entry (a finished one from
the jobs list); then every title of the step bar is clicked: a step that can be opened shows
(its page, the step bar and the navigation follow it), one that cannot is disabled and a click
on it changes nothing. On every step page shown, at most one primary is visible and it is the
rightmost button of its row; Back and Next (the primary of an earlier step) are clicked too and
land where the flow says. The GUI end-to-end flow (`test_gui_end_to_end.py`) walks a job
forward through every step with the same clicks.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QWidget
from pytestqt.qtbot import QtBot

from support.actions import ADOPTED, COPYING_RETRY, PAST_RETRY, REMOVED, scenario_batch_id
from support.gated import wait_for
from support.step_window import jobs_of, scenario_window
from transcribe_ui.gui.accent import PrimaryButton
from transcribe_ui.gui.action_bar import ActionBar
from transcribe_ui.gui.constants import PAGE_JOBS
from transcribe_ui.gui.jobs.job_page import JobPageView
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.gui.steps.constants import STEPS, StepKey

# One job per row of the state table (architecture §3.1 "Job flow").
WALKED = (
    "composing",
    "reviewing_open",
    "reviewing_done",
    "uploading",
    "uploading_done",
    "ready",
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


def _click(qtbot: QtBot, window: MainWindow, widget: QWidget) -> None:
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
    _settled(qtbot, window)


def _walk_titles(qtbot: QtBot, window: MainWindow, page: JobPageView) -> list[str]:
    """Click every step title; return what went wrong (empty: every step behaved as its flow says)."""
    wrong = []
    flow = page.navigator.flow()
    for key in STEPS:
        before = page.navigator.shown
        title = page.steps.titles[key]
        _click(qtbot, window, title)
        expected = key if flow.reachable(key) else before
        if title.isEnabled() != flow.reachable(key) or page.navigator.shown != expected:
            wrong.append(f"{key}: shown {page.navigator.shown}, expected {expected}")
        selected = window.pages.navigation.currentRow()
        step_row = window.pages.navigation.sub_row(PAGE_JOBS, (page.model.batch_id or "", page.navigator.shown))
        if selected != step_row:
            wrong.append(f"{key}: the navigation selects row {selected}, not {step_row}")
        if not _one_primary_rightmost(page):
            wrong.append(f"{key}: not one primary on the right")
    return wrong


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


def _walk_next(qtbot: QtBot, window: MainWindow, page: JobPageView) -> list[str]:
    """From the first step, click Next up to the job's current step; return what went wrong."""
    wrong = []
    flow = page.navigator.flow()
    for _ in STEPS:
        if page.navigator.shown == flow.landing:
            break
        primary = page.action_bar.primary_button
        if not primary.isVisible() or primary.text() != "Next":
            wrong.append(f"{page.navigator.shown}: no Next before the current step")
            break
        _click(qtbot, window, primary)
    if page.navigator.shown != flow.landing:
        wrong.append(f"Next stopped at {page.navigator.shown}, not {flow.landing}")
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
    window.context.signals.open_cloud.emit()
    window.context.signals.open_job.emit(scenario_batch_id("ready"))
    page = jobs_of(window).page_view
    wait_for(qtbot, lambda: page.model.batch_id == scenario_batch_id("ready"))
    _settled(qtbot, window)
    assert (window.pages.current_page(), page.navigator.shown) == (PAGE_JOBS, "transcription")
