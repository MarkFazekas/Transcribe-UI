"""The step bar at the window's bottom and the step headers of the dialogs (plan m8 M8.12).

The window runs offscreen over the seeded scenarios. The step bar spans the window's full width
at two sizes and sits below everything else; it shows the step header of the page shown and an
empty space of the same height on the pages without steps, so the pages keep their height. Tab
goes from a page's controls to its Next. The tracks keep their contrast in the light and the dark
scheme, and a narrow bar cuts its titles instead of widening the window. The start and download
dialogs put their header last.
"""

from collections.abc import Iterator
from contextlib import ExitStack, closing
from pathlib import Path

import pytest
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt import exceptions
from pytestqt.qtbot import QtBot

from support.actions import scenario_batch_id
from support.flow_window import navigate
from support.gated import WAIT_MS, wait_for
from support.gui import window_over
from support.jobs import scenario_ports
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.classes import AppearanceChoice, AppearanceSetting
from transcribe_ui.api.ports import Ports
from transcribe_ui.gui.application import use_appearance
from transcribe_ui.gui.cloud.view import CloudPage
from transcribe_ui.gui.colours import contrast
from transcribe_ui.gui.constants import FALLBACK_ACCENT, PAGE_CLOUD, PAGE_JOBS, PAGE_NEW_JOB, PAGE_SETTINGS, Rgb
from transcribe_ui.gui.download.install import DownloadArea
from transcribe_ui.gui.jobs.view import JobsPage
from transcribe_ui.gui.review.view import ReviewPage
from transcribe_ui.gui.selection.view import NewJobPage
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.gui.steps.colours import filled_track, track_colour
from transcribe_ui.gui.steps.constants import TRACK_CONTRAST
from transcribe_ui.gui.steps.view import StepHeader, StepTitle, StepTrack

# Two window sizes the step bar is measured at (width, height), in pixels: a narrow and a wide one
# (raised to the window's least size where its fonts need more).
SIZES = ((1000, 680), (1400, 900))
# A job at step 3 (Transcription): two steps done, one current, one upcoming; its review shows Next.
READY = "ready"
# A job whose next step is the review (step 2).
REVIEWING = "reviewing_open"
# A job whose subtitles can be downloaded.
DOWNLOADABLE = "transcribed_clean"
# The pages that show a step header in the window's step bar: New job, the job page, review and upload.
PAGES_WITH_STEPS = 3
# Widest difference between two steps' tracks, in pixels (the layout rounds the shares).
TRACK_SLACK = 1
# Width of a step header too narrow for its titles, in pixels.
NARROW_HEADER = 200
# Most Tab presses from a page's first control to its Next.
MOST_TABS = 200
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


def _resized(qtbot: QtBot, window: MainWindow, size: tuple[int, int]) -> QSize:
    """Resize the window to `size`, or to its least size where its style and fonts need more; return the size.

    The least size depends on the platform: Windows' windows11 style pads its controls more, and
    the pages' stack is as tall as its tallest page (Settings), so a fixed size can lie below it
    there (Windows CI: neither 1000x680 nor 1400x900 was reached).
    """
    wanted = QSize(*size).expandedTo(window.minimumSize()).expandedTo(window.minimumSizeHint())
    window.resize(wanted)
    try:
        qtbot.waitUntil(lambda: window.size() == wanted, timeout=WAIT_MS)
    except exceptions.TimeoutError:
        least = (window.minimumSize(), window.minimumSizeHint())
        pytest.fail(f"The window is {window.size()}, not {wanted} (least size and hint: {least}).")
    return wanted


@pytest.mark.parametrize("size", SIZES)
def test_the_step_bar_spans_the_window_at_its_bottom(qtbot: QtBot, window: MainWindow, size: tuple[int, int]) -> None:
    """The job page's steps fill the window's full width below the pages, each step an equal share."""
    jobs = _open(qtbot, window, READY)
    _resized(qtbot, window, size)
    central = window.centralWidget()
    assert central is not None
    step_bar = window.pages.step_bar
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


def _shown(qtbot: QtBot, window: MainWindow, key: str) -> tuple[StepHeader | None, int]:
    navigate(qtbot, window, key)
    return window.pages.step_bar.shown_header(), window.pages.height()


def test_the_step_bar_follows_the_page_at_one_height(qtbot: QtBot, window: MainWindow) -> None:
    """New job, the job page and the review show their steps; elsewhere an empty bar keeps the pages' height."""
    step_bar = window.pages.step_bar
    new_job = window.pages.page(PAGE_NEW_JOB)
    assert isinstance(new_job, NewJobPage)
    wait_for(qtbot, lambda: step_bar.shown_header() is new_job.header.steps and not window.busy())
    # A fixed size: the start-up loads can change the window's least size.
    _resized(qtbot, window, SIZES[1])
    height = window.pages.height()
    others = [_shown(qtbot, window, key) for key in (PAGE_CLOUD, PAGE_SETTINGS, PAGE_JOBS)]
    assert all(shown == (None, height) for shown in others)
    jobs = _open(qtbot, window, REVIEWING)
    page_view = jobs.page_view
    assert (step_bar.shown_header(), window.pages.height()) == (page_view.steps, height)
    page_view.button_row.buttons["review"].click()
    review = jobs.currentWidget()
    assert isinstance(review, ReviewPage)
    assert step_bar.shown_header() is review.header.steps


def test_every_page_hands_its_steps_to_the_bar(window: MainWindow) -> None:
    """Every step header of the window's pages is in the bar (the dialogs keep theirs at their own bottom)."""
    in_window = [header for header in window.findChildren(StepHeader) if header.window() is window]
    assert len(in_window) == PAGES_WITH_STEPS
    assert all(header.parentWidget() is window.pages.step_bar for header in in_window)


def _inside(widget: QWidget | None, page: QWidget) -> bool:
    return widget is not None and page.isAncestorOf(widget)


def test_tab_goes_from_the_page_to_next(qtbot: QtBot, window: MainWindow) -> None:
    """Tab from the review page's first control leaves the page for the step bar's Next."""
    _open(qtbot, window, READY)
    window.context.signals.open_review.emit(scenario_batch_id(READY))
    review = _jobs(window).currentWidget()
    assert isinstance(review, ReviewPage)
    next_button = review.header.steps.next_button
    wait_for(qtbot, lambda: next_button.isVisible() and not window.busy())
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow)
    review.header.back_button.setFocus()
    presses = 0
    focused = QApplication.focusWidget()
    while focused is not None and _inside(focused, review) and presses < MOST_TABS:
        QTest.keyClick(focused, Qt.Key.Key_Tab)
        presses += 1
        focused = QApplication.focusWidget()
    assert QApplication.focusWidget() is next_button


def test_a_narrow_header_cuts_its_titles(qtbot: QtBot) -> None:
    """Too narrow for its titles, the header still fits its width: each title is cut, its full text the tooltip."""
    header = StepHeader()
    qtbot.addWidget(header)
    header.show_stage("review_upload")
    header.show()
    assert header.minimumSizeHint().width() <= NARROW_HEADER
    header.resize(NARROW_HEADER, header.sizeHint().height())
    wait_for(qtbot, lambda: header.width() == NARROW_HEADER)
    titles = header.findChildren(StepTitle)
    assert [title.toolTip() for title in titles] == [title.text() for title in titles]


def _themed(scheme: AppearanceSetting, stack: ExitStack) -> None:
    choice = AppearanceChoice(appearance=scheme, tinted_backgrounds=True)
    use_appearance(choice, stack, accent=lambda _platform: QColor(FALLBACK_ACCENT))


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


def _last_widget(dialog: QWidget) -> QWidget | None:
    layout = dialog.layout()
    assert layout is not None
    last = layout.itemAt(layout.count() - 1)
    assert last is not None
    return last.widget()


def test_the_dialogs_put_their_steps_last(qtbot: QtBot, window: MainWindow) -> None:
    """The start and download dialogs show their step header at their bottom, below the buttons."""
    cloud = window.pages.page(PAGE_CLOUD)
    assert isinstance(cloud, CloudPage)
    batch_id = scenario_batch_id(DOWNLOADABLE)
    window.context.signals.open_download.emit(batch_id)
    area = window.findChild(DownloadArea)
    assert isinstance(area, DownloadArea)
    wait_for(qtbot, lambda: batch_id in area.dialogs)
    last = (_last_widget(cloud.start_dialog), _last_widget(area.dialogs[batch_id]))
    assert all(isinstance(widget, StepHeader) for widget in last)
