"""A job's step pages fit the window without a page scroll bar (requirements F50; pytest-qt, offscreen).

The architect's Windows test build showed step 4's table scrolling inside a page that scrolled as
well: Qt's stacked widget asked for the largest page's height, the hidden download page's too, and
the page's scroll area took that as its least height. At the window's least size each of steps 1
to 4 must fit, its table taking the height that is left.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtWidgets import QScrollArea, QWidget
from pytestqt.qtbot import QtBot

from support.actions import scenario_batch_id
from support.flow_window import settle
from support.step_window import READY, jobs_of, open_scenario_job, resize_window, scenario_window
from transcribe_ui.gui.constants import MINIMUM_WINDOW_SIZE
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.gui.steps.constants import StepKey

# The steps whose page is the job's table or a short form above it.
FITTING_STEPS: tuple[StepKey, ...] = ("files", "check", "upload", "transcription")


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> Iterator[MainWindow]:
    """Return the window over the seeded scenarios (`support.step_window.scenario_window`)."""
    with scenario_window(qtbot, tmp_path) as shown:
        yield shown


def _scroll_area_of(page: QWidget) -> QScrollArea:
    """Return the scroll area the page shows in (the Jobs page's, for a job's step page)."""
    holder = page.parentWidget()
    while holder is not None and not isinstance(holder, QScrollArea):
        holder = holder.parentWidget()
    assert holder is not None, page
    return holder


def _page_scroll(qtbot: QtBot, window: MainWindow, step: StepKey) -> tuple[bool, int]:
    """Open a step of the `READY` job; return whether its page shows and how far the Jobs page scrolls."""
    job_page = jobs_of(window).page_view
    window.context.signals.open_step.emit(scenario_batch_id(READY), step)
    settle(qtbot, window)
    shown = job_page.stack.currentWidget() is job_page.pages.get(step, job_page.details)
    return shown, _scroll_area_of(job_page).verticalScrollBar().maximum()


def test_the_step_pages_fit_at_the_least_size(qtbot: QtBot, window: MainWindow) -> None:
    """At the least size, steps 1 to 4 need no page scroll bar, also after the download page was shown."""
    open_scenario_job(qtbot, window, READY)
    resize_window(qtbot, window, MINIMUM_WINDOW_SIZE)
    # The download page (its job's view made) is the largest page of the stack.
    assert _page_scroll(qtbot, window, "download")[0]
    scrolled = {step: _page_scroll(qtbot, window, step) for step in FITTING_STEPS}
    assert scrolled == dict.fromkeys(FITTING_STEPS, (True, 0))
