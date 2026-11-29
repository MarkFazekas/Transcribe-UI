"""The step bar at the window's bottom and the open job's indented entry in the navigation (plan m8 M8.12).

The window runs offscreen over the seeded scenarios. The step bar spans the window's full width
at two sizes and sits below everything else; it shows the step header of the page shown and hides
on the pages without steps. The open job is an entry below Jobs, painted further in than the
pages' entries, in the light and the dark scheme; its tracks keep their contrast in both.
"""

from collections.abc import Iterator
from contextlib import ExitStack, closing
from pathlib import Path

import pytest
from PySide6.QtCore import QRect, QSize
from PySide6.QtGui import QColor, QImage, QPalette
from PySide6.QtWidgets import QListWidget, QPushButton, QStyle, QWidget
from pytestqt.qtbot import QtBot

from support.actions import scenario_batch_id
from support.flow_window import navigate
from support.gated import wait_for
from support.gui import window_over
from support.jobs import scenario_ports
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.classes import AppearanceChoice, AppearanceSetting
from transcribe_ui.api.ports import Ports
from transcribe_ui.gui.application import use_appearance
from transcribe_ui.gui.colours import contrast
from transcribe_ui.gui.constants import FALLBACK_ACCENT, PAGE_CLOUD, PAGE_JOBS, PAGE_NEW_JOB, PAGE_SETTINGS, Rgb
from transcribe_ui.gui.jobs.view import JobsPage
from transcribe_ui.gui.review.view import ReviewPage
from transcribe_ui.gui.selection.view import NewJobPage
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.gui.steps.colours import filled_track, track_colour
from transcribe_ui.gui.steps.constants import TRACK_CONTRAST
from transcribe_ui.gui.steps.view import StepHeader, StepTrack

# Two window sizes the step bar is measured at (width, height), in pixels: a narrow and a wide one.
SIZES = ((1000, 680), (1400, 900))
# A job at step 3 (Transcription): two steps done, one current, one upcoming.
READY = "ready"
# A job whose next step is the review (step 2).
REVIEWING = "reviewing_open"
# The navigation's titles with a job open: the job's id below Jobs.
TITLES_WITH_JOB = ("New job", "Jobs", scenario_batch_id(READY), "Cloud", "Settings")
# The pages that show a step header in the window's step bar.
PAGES_WITH_STEPS = ("New job", "job page", "review and upload")
# Row of the open job's entry (below Jobs).
JOB_ROW = 2
# Widest difference between two steps' tracks, in pixels (the layout rounds the shares).
TRACK_SLACK = 1
# Window colours and accents the tracks are checked on: light and dark windows, a light and a dark accent.
WINDOWS: tuple[Rgb, ...] = ((255, 255, 255), (243, 243, 243), (32, 32, 32), (0, 0, 0))
ACCENTS: tuple[Rgb, ...] = ((255, 235, 59), (0, 120, 212), (0, 40, 90), (0, 183, 195))


@pytest.fixture
def ports(tmp_path: Path) -> Iterator[Ports]:
    """Return ports over a database holding every scenario's batch (closed afterwards)."""
    created = scenario_ports(tmp_path)
    with closing(created.state):
        yield created


@pytest.fixture
def window(qtbot: QtBot, ports: Ports, tmp_path: Path) -> Iterator[MainWindow]:
    """Return the window over the seeded backend, its start-up steps run; drained afterwards."""
    created = window_over(qtbot, Backend(ports), tmp_path)
    created.context.hooks.run()
    yield created
    wait_for(qtbot, lambda: not created.busy())


def _jobs(window: MainWindow) -> JobsPage:
    page = window.pages.page(PAGE_JOBS)
    assert isinstance(page, JobsPage)
    return page


def _open(qtbot: QtBot, window: MainWindow, name: str) -> JobsPage:
    jobs = _jobs(window)
    window.context.signals.open_job.emit(scenario_batch_id(name))
    wait_for(qtbot, lambda: jobs.page_view.model.header is not None)
    return jobs


def _inner(widget: QWidget) -> QRect:
    """Return the area of `widget`'s layout: its rectangle without the layout's margins."""
    layout = widget.layout()
    assert layout is not None
    return widget.rect().marginsRemoved(layout.contentsMargins())


def _in(widget: QWidget, ancestor: QWidget) -> QRect:
    """Return `widget`'s rectangle in `ancestor`'s coordinates."""
    return QRect(widget.mapTo(ancestor, widget.rect().topLeft()), widget.size())


@pytest.mark.parametrize("size", SIZES)
def test_the_step_bar_spans_the_window_at_its_bottom(qtbot: QtBot, window: MainWindow, size: tuple[int, int]) -> None:
    """The job page's steps fill the window's full width below the pages, each step an equal share."""
    jobs = _open(qtbot, window, READY)
    window.resize(*size)
    central = window.centralWidget()
    assert central is not None
    step_bar = window.pages.step_bar
    wait_for(qtbot, lambda: window.size() == QSize(*size) and step_bar.isVisible())
    wait_for(qtbot, lambda: step_bar.geometry().width() == _inner(central).width())
    inner = _inner(central)
    placed = step_bar.geometry()
    header = step_bar.shown_header()
    assert header is jobs.page_view.steps
    assert (placed.left(), placed.right(), placed.bottom()) == (inner.left(), inner.right(), inner.bottom())
    assert placed.top() > window.pages.geometry().bottom()
    tracks = [_in(track, step_bar) for track in header.findChildren(StepTrack)]
    widths = [track.width() for track in tracks]
    # Equal shares; without Back and Next (the job page connects neither), the tracks reach both ends of the bar.
    reach = (tracks[0].left(), tracks[-1].right())
    assert (max(widths) - min(widths) <= TRACK_SLACK, reach) == (True, (0, step_bar.width() - 1))


def _shown(qtbot: QtBot, window: MainWindow, key: str) -> StepHeader | None:
    navigate(qtbot, window, key)
    return window.pages.step_bar.shown_header()


def test_the_step_bar_follows_the_page(qtbot: QtBot, window: MainWindow) -> None:
    """New job, the job page and the review show their steps; the jobs list, Cloud and Settings none."""
    step_bar = window.pages.step_bar
    new_job = window.pages.page(PAGE_NEW_JOB)
    assert isinstance(new_job, NewJobPage)
    wait_for(qtbot, lambda: step_bar.shown_header() is new_job.header.steps)
    assert [_shown(qtbot, window, key) for key in (PAGE_CLOUD, PAGE_SETTINGS, PAGE_JOBS)] == [None, None, None]
    jobs = _open(qtbot, window, REVIEWING)
    page_view = jobs.page_view
    assert step_bar.shown_header() is page_view.steps
    page_view.button_row.buttons["review"].click()
    review = jobs.currentWidget()
    assert isinstance(review, ReviewPage)
    assert step_bar.shown_header() is review.header.steps


def test_every_page_hands_its_steps_to_the_bar(window: MainWindow) -> None:
    """Every step header of the window's pages is in the bar (the dialogs keep theirs at their own bottom)."""
    in_window = [header for header in window.findChildren(StepHeader) if header.window() is window]
    assert len(in_window) == len(PAGES_WITH_STEPS)
    assert all(header.parentWidget() is window.pages.step_bar for header in in_window)


def _background(image: QImage, box: QRect) -> QColor:
    """Return the colour at the right end of a row of the list (where no text reaches)."""
    return image.pixelColor(box.right() - 1, box.center().y())


def _leading_edge(image: QImage, box: QRect, background: QColor) -> int:
    """Return the first column of a row, from its left, that is not the list's background."""
    for column in range(box.left(), box.right()):
        for line in range(box.top(), box.bottom() + 1):
            if image.pixelColor(column, line) != background:
                return column
    return box.right()


def _edges(navigation: QListWidget) -> list[int]:
    image = navigation.viewport().grab().toImage()
    boxes = [navigation.visualRect(navigation.model().index(row, 0)) for row in range(navigation.count())]
    background = _background(image, boxes[0])
    return [_leading_edge(image, box, background) for box in boxes]


def _indentation(navigation: QListWidget) -> int:
    return navigation.style().pixelMetric(QStyle.PixelMetric.PM_TreeViewIndentation, None, navigation)


def _themed(scheme: AppearanceSetting, stack: ExitStack) -> None:
    choice = AppearanceChoice(appearance=scheme, tinted_backgrounds=True)
    use_appearance(choice, stack, accent=lambda _platform: QColor(FALLBACK_ACCENT))


def _titles(navigation: QListWidget) -> tuple[str, ...]:
    return tuple(navigation.item(row).text() for row in range(navigation.count()))


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_open_job_is_indented_below_jobs(qtbot: QtBot, window: MainWindow, scheme: AppearanceSetting) -> None:
    """The open job is an entry below Jobs, painted further in than every page's entry, selected or not."""
    with ExitStack() as stack:
        _themed(scheme, stack)
        window.resize(*SIZES[0])
        _open(qtbot, window, READY)
        navigation = window.pages.navigation
        # As wide as the list: no sideways scrolling, the text elided while it is too narrow.
        width = navigation.visualRect(navigation.model().index(JOB_ROW, 0)).width()
        assert width <= navigation.viewport().width()
        assert _titles(navigation) == TITLES_WITH_JOB
        assert (navigation.currentRow(), window.pages.current_page()) == (JOB_ROW, PAGE_JOBS)
        least = _indentation(navigation) // 2
        selected = _edges(navigation)
        navigate(qtbot, window, PAGE_CLOUD)
        unselected = _edges(navigation)
    pages = [edge for row, edge in enumerate(unselected) if row != JOB_ROW]
    # Selected: its tinted background starts further in; not selected: its text does.
    assert min(selected[JOB_ROW], unselected[JOB_ROW]) >= max(pages) + least


def test_choosing_jobs_leaves_the_job_and_its_entry(qtbot: QtBot, window: MainWindow) -> None:
    """Jobs' own entry shows the list and removes the job's entry; the review keeps it."""
    jobs = _open(qtbot, window, REVIEWING)
    navigation = window.pages.navigation
    buttons = jobs.page_view.button_row.buttons
    buttons["review"].click()
    assert (navigation.item(JOB_ROW).text(), navigation.currentRow()) == (scenario_batch_id(REVIEWING), JOB_ROW)
    navigate(qtbot, window, PAGE_JOBS)
    assert jobs.currentWidget() is jobs.list_view
    assert (navigation.count(), window.pages.current_page()) == (len(TITLES_WITH_JOB) - 1, PAGE_JOBS)


def test_all_jobs_removes_the_shown_entry(qtbot: QtBot, window: MainWindow) -> None:
    """Back on Jobs from another page, the job's entry is selected; All jobs removes it."""
    jobs = _open(qtbot, window, READY)
    navigation = window.pages.navigation
    navigate(qtbot, window, PAGE_CLOUD)
    window.pages.show_page(PAGE_JOBS)
    page_view = jobs.page_view
    assert (jobs.currentWidget(), navigation.currentRow()) == (page_view, JOB_ROW)
    all_jobs = next(button for button in page_view.findChildren(QPushButton) if button.text() == "All jobs")
    all_jobs.click()
    assert (navigation.count(), navigation.currentRow()) == (len(TITLES_WITH_JOB) - 1, 1)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_tracks_keep_their_contrast(qtbot: QtBot, window: MainWindow, scheme: AppearanceSetting) -> None:
    """Done and current steps' tracks keep 3:1 on the window; an upcoming one differs from it."""
    with ExitStack() as stack:
        _themed(scheme, stack)
        jobs = _open(qtbot, window, READY)
        steps = jobs.page_view.steps
        states = [track.state for track in steps.tracks]
        window_colour = steps.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.Window)
        painted = []
        for track in steps.tracks:
            image = track.grab().toImage()
            painted.append(image.pixelColor(track.width() // 2, track.height() // 2))
    background = window_colour.red(), window_colour.green(), window_colour.blue()
    shown = [(colour.red(), colour.green(), colour.blue()) for colour in painted]
    assert states == ["done", "done", "current", "upcoming"]
    assert all(contrast(colour, background) >= TRACK_CONTRAST for colour in shown[:3])
    assert shown[3] != background


@pytest.mark.parametrize("window_colour", WINDOWS)
@pytest.mark.parametrize("accent", ACCENTS)
def test_a_filled_track_reads_on_any_window(window_colour: Rgb, accent: Rgb) -> None:
    """A filled track keeps `TRACK_CONTRAST` whatever the accent; a strong enough accent stays as it is."""
    text = (0, 0, 0) if sum(window_colour) > sum((128, 128, 128)) else (255, 255, 255)
    colour = filled_track(accent, window_colour, text)
    assert contrast(colour, window_colour) >= TRACK_CONTRAST
    if contrast(accent, window_colour) >= TRACK_CONTRAST:
        assert colour == accent
    assert track_colour("upcoming", accent, window_colour, text) != window_colour
