"""The step bar at the window's bottom and the step headers of the dialogs (plan m8 M8.12).

The window runs offscreen over the seeded scenarios. The step bar spans the window's full width
at two sizes and sits below everything else; it shows the step header of the page shown and an
empty space of the same height on the pages without steps, so the pages keep their height. The
tracks keep their contrast in the light and the dark
scheme, and a narrow bar cuts its titles instead of widening the window. The start and download
dialogs put their header last.
"""

from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QStyle, QStyleFactory, QWidget
from pytestqt import exceptions
from pytestqt.qtbot import QtBot

from support.actions import scenario_batch_id
from support.flow_window import navigate
from support.gated import WAIT_MS, wait_for
from support.step_window import READY, SMALL_SCREEN_ROOM, open_scenario_job, resize_window, scenario_window
from transcribe_ui.api.classes import AppearanceChoice, AppearanceSetting
from transcribe_ui.gui.application import use_appearance
from transcribe_ui.gui.cloud.view import CloudPage
from transcribe_ui.gui.colours import contrast
from transcribe_ui.gui.constants import FALLBACK_ACCENT, PAGE_CLOUD, PAGE_JOBS, PAGE_NEW_JOB, PAGE_SETTINGS, Rgb
from transcribe_ui.gui.download.install import DownloadArea
from transcribe_ui.gui.review.view import ReviewPage
from transcribe_ui.gui.selection.view import NewJobPage
from transcribe_ui.gui.shell import MainWindow, opening_size
from transcribe_ui.gui.steps.colours import filled_track, track_colour
from transcribe_ui.gui.steps.constants import STEPS, TITLE_LEAST_TEXT, TRACK_CONTRAST
from transcribe_ui.gui.steps.view import StepHeader, StepTitle, StepTrack
from transcribe_ui.gui.steps.widths import share_widths

# Two window sizes the step bar is measured at (width, height), in pixels: the size the window opens
# at on the small screen it must fit (`test_gui_window_size.py`), and a wide one.
SIZES = (opening_size(SMALL_SCREEN_ROOM), (1600, 900))
# A job whose next step is the review (step 2).
REVIEWING = "reviewing_open"
# A job whose subtitles can be downloaded.
DOWNLOADABLE = "transcribed_clean"
# The pages that show a step header in the window's step bar: New job and the job page (every step).
PAGES_WITH_STEPS = 2
# Widest difference between two steps' tracks, in pixels (the layout rounds the shares).
TRACK_SLACK = 1
# Widths a header is tried at, as multiples of the width its titles ask for in all (its size hint).
ROOMS = (1.0, 1.5, 3.0)
# How much narrower than its titles ask in all a header is made, in pixels.
SHORT_BY = 20
# What five titles ask for, in pixels, and the least width of each step (`share_widths`).
WANTED = (60, 60, 170, 100, 80)
LEAST_SHARE = 50
# Window colours and accents the tracks are checked on: light and dark windows, a light and a dark accent.
WINDOWS: tuple[Rgb, ...] = ((255, 255, 255), (243, 243, 243), (32, 32, 32), (0, 0, 0))
ACCENTS: tuple[Rgb, ...] = ((255, 235, 59), (0, 120, 212), (0, 40, 90), (0, 183, 195))


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> Iterator[MainWindow]:
    """Return the window over the seeded scenarios (`support.step_window.scenario_window`)."""
    with scenario_window(qtbot, tmp_path) as shown:
        yield shown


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
    """The job page's steps fill the window's full width below the pages, shared by need, every title whole."""
    jobs = open_scenario_job(qtbot, window, READY)
    resize_window(qtbot, window, size)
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
    # The tracks reach both ends of the bar; the steps share it by need (equal while every title fits one).
    assert (tracks[0].left(), tracks[-1].right()) == (0, step_bar.width() - 1)
    _assert_shared_by_need(header)
    # At the window's opening size every title shows whole (the current one bold).
    _wait_whole(qtbot, header.findChildren(StepTitle))


def _columns(header: StepHeader) -> list[QWidget]:
    """Return the header's steps (a track above a title each), in order."""
    found = [header.findChild(QWidget, key) for key in STEPS]
    return [column for column in found if column is not None]


def _title_of(column: QWidget) -> StepTitle:
    """Return the title of a step."""
    title = column.findChild(StepTitle)
    assert isinstance(title, StepTitle)
    return title


def _assert_shared_by_need(header: StepHeader) -> None:
    """Assert that each step has the width its title asks for, and the steps given more share it equally.

    So the steps are equal while every title fits an equal share; a step with a longer title is
    as wide as it asks, and no step given more is narrower than one at its need.
    """
    columns = _columns(header)
    widths = [column.width() for column in columns]
    wanted = [column.sizeHint().width() for column in columns]
    raised = [width for width, need in zip(widths, wanted, strict=True) if width > need]
    assert all(width >= need for width, need in zip(widths, wanted, strict=True)), (widths, wanted)
    if raised:
        level = min(raised)
        assert max(raised) - level <= TRACK_SLACK, (widths, wanted)
        assert all(width >= level - TRACK_SLACK for width in widths), (widths, wanted)


def _placed(header: StepHeader, width: int) -> bool:
    """Return whether the header is `width` wide and its layout placed its steps across it."""
    return header.width() == width and _columns(header)[-1].geometry().right() == width - 1


def _shown(qtbot: QtBot, window: MainWindow, key: str) -> tuple[StepHeader | None, int]:
    navigate(qtbot, window, key)
    return window.pages.step_bar.shown_header(), window.pages.height()


def test_the_step_bar_follows_the_page_at_one_height(qtbot: QtBot, window: MainWindow) -> None:
    """New job and the job page (at each step) show their steps; elsewhere an empty bar keeps the pages' height."""
    step_bar = window.pages.step_bar
    new_job = window.pages.page(PAGE_NEW_JOB)
    assert isinstance(new_job, NewJobPage)
    wait_for(qtbot, lambda: step_bar.shown_header() is new_job.header.steps and not window.busy())
    resize_window(qtbot, window, SIZES[1])
    height = window.pages.height()
    others = [_shown(qtbot, window, key) for key in (PAGE_CLOUD, PAGE_SETTINGS, PAGE_JOBS)]
    assert all(shown == (None, height) for shown in others)
    jobs = open_scenario_job(qtbot, window, REVIEWING)
    page_view = jobs.page_view
    # A job in review opens at its check, inside the job page.
    assert isinstance(page_view.stack.currentWidget(), ReviewPage)
    assert (step_bar.shown_header(), window.pages.height()) == (page_view.steps, height)


def test_every_page_hands_its_steps_to_the_bar(window: MainWindow) -> None:
    """Every step header of the window's pages is in the bar (the dialogs keep theirs at their own bottom)."""
    in_window = [header for header in window.findChildren(StepHeader) if header.window() is window]
    assert len(in_window) == PAGES_WITH_STEPS
    assert all(header.parentWidget() is window.pages.step_bar for header in in_window)


def _parts_width(header: StepHeader) -> int:
    """Return the width the header's parts need at least: each title's "✓ 1. …", the gaps and margins."""
    layout = header.layout()
    assert layout is not None
    titles = header.findChildren(StepTitle)
    margins = layout.contentsMargins()
    gaps = layout.spacing() * (len(titles) - 1)
    return sum(title.minimumSizeHint().width() for title in titles) + gaps + margins.left() + margins.right()


def test_a_narrow_header_cuts_its_titles(qtbot: QtBot) -> None:
    """At its least width the header needs no more than its titles' "✓ 1. …" (and the buttons' margins).

    Each title is cut, its full title the tooltip.
    """
    header = StepHeader()
    qtbot.addWidget(header)
    header.show_stage("check")
    header.show()
    titles = header.findChildren(StepTitle)
    margin = 2 * header.style().pixelMetric(QStyle.PixelMetric.PM_ButtonMargin, None, header)
    least = [title.fontMetrics().horizontalAdvance(TITLE_LEAST_TEXT) + margin for title in titles]
    assert [title.minimumSizeHint().width() for title in titles] == least
    narrow = header.minimumSizeHint().width()
    # No sideways growth past its parts, and narrower than its whole titles need.
    assert (narrow <= _parts_width(header), narrow < header.sizeHint().width()) == (True, True)
    header.resize(narrow, header.sizeHint().height())
    wait_for(qtbot, lambda: header.width() == narrow)
    assert [title.toolTip() for title in titles] == [title.title() for title in titles]


def _cut(titles: list[StepTitle]) -> list[str]:
    """Describe each title shown cut: its full and shown text, the font, its text's width and the room it has."""
    found = []
    for title in titles:
        if title.text() != title.title() or title.toolTip():
            font = title.font()
            advance = title.fontMetrics().horizontalAdvance(title.title())
            found.append(
                f"{title.title()!r} shown as {title.text()!r} (tooltip {title.toolTip()!r}): "
                f"text {advance} px, room {title.text_room()} px of {title.width()} px, "
                f"style {title.style().name()}, font {font.family()} {font.pointSizeF()} pt",
            )
    return found


def _wait_whole(qtbot: QtBot, titles: list[StepTitle]) -> None:
    """Wait until every title shows whole; fail naming each cut title with its measures (for other platforms' logs)."""
    try:
        qtbot.waitUntil(lambda: not _cut(titles), timeout=WAIT_MS)
    except exceptions.TimeoutError:
        cut = "; ".join(_cut(titles))
        pytest.fail(f"Titles cut although the header is wide enough: {cut}")


def _styled_header(qtbot: QtBot, style_name: str) -> StepHeader:
    """Return a step header whose widgets all use the style `style_name` (the header owns the style)."""
    header = StepHeader()
    qtbot.addWidget(header)
    style = QStyleFactory.create(style_name)
    style.setParent(header)
    header.setStyle(style)
    for widget in header.findChildren(QWidget):
        widget.setStyle(style)
    return header


@pytest.mark.parametrize("style_name", QStyleFactory.keys())
@pytest.mark.parametrize("room", ROOMS)
def test_a_wide_header_shows_whole_titles(qtbot: QtBot, style_name: str, room: float) -> None:
    """As wide as its titles ask in all (its size hint), or wider, the header shows them whole, in every style.

    The titles get their width from the header's layout after it was resized (a posted layout
    request, later on Windows), so the test waits until the layout placed the steps.
    """
    header = _styled_header(qtbot, style_name)
    header.show_stage("check")
    header.show()
    width = round(header.sizeHint().width() * room)
    header.resize(width, header.sizeHint().height())
    wait_for(qtbot, lambda: _placed(header, width))
    _wait_whole(qtbot, header.findChildren(StepTitle))
    _assert_shared_by_need(header)


def test_a_narrower_header_cuts_the_longest(qtbot: QtBot) -> None:
    """Narrower than its titles ask in all, the header cuts the longest titles first; the others stay whole."""
    header = StepHeader()
    qtbot.addWidget(header)
    header.show_stage("check")
    header.show()
    width = header.sizeHint().width() - SHORT_BY
    header.resize(width, header.sizeHint().height())
    wait_for(qtbot, lambda: _placed(header, width))
    titles = header.findChildren(StepTitle)
    cut = [title.sizeHint().width() for title in titles if title.toolTip()]
    whole = [title.sizeHint().width() for title in titles if not title.toolTip()]
    assert cut, "a title must be cut"
    assert min(cut) >= max(whole), (cut, whole)
    # The whole titles get what they ask for, no more: the rest goes to the cut ones.
    whole_steps = [column for column in _columns(header) if not _title_of(column).toolTip()]
    assert all(column.width() == column.sizeHint().width() for column in whole_steps)


@pytest.mark.parametrize(
    ("total", "shares"),
    [
        (1000, (200, 200, 200, 200, 200)),
        (600, (108, 108, 170, 107, 107)),
        (450, (60, 60, 150, 100, 80)),
        (300, (60, 60, 60, 60, 60)),
        (100, (50, 50, 50, 50, 50)),
    ],
)
def test_the_shares_by_need(total: int, shares: tuple[int, ...]) -> None:
    """Equal shares while every title fits one; else each its need and the rest shared; narrower: the longest give way.

    The titles ask for `WANTED`, each step for 50 px at least; the shares always fill the total
    once it is above the least widths.
    """
    least = (LEAST_SHARE,) * len(WANTED)
    assert share_widths(total, WANTED, least) == shares
    tried = range(sum(least), sum(WANTED) * 2)
    assert all(sum(share_widths(width, WANTED, least)) == width for width in tried)


def _themed(scheme: AppearanceSetting, stack: ExitStack) -> None:
    choice = AppearanceChoice(appearance=scheme, tinted_backgrounds=True)
    use_appearance(choice, stack, accent=lambda _platform: QColor(FALLBACK_ACCENT))


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_tracks_keep_their_contrast(qtbot: QtBot, window: MainWindow, scheme: AppearanceSetting) -> None:
    """Done and current steps' tracks keep 3:1 on the window; an upcoming one differs from it."""
    with ExitStack() as stack:
        _themed(scheme, stack)
        jobs = open_scenario_job(qtbot, window, READY)
        steps = jobs.page_view.steps
        states = [track.state for track in steps.tracks]
        window_colour = steps.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.Window)
        painted = []
        for track in steps.tracks:
            image = track.grab().toImage()
            painted.append(image.pixelColor(track.width() // 2, track.height() // 2))
    background = window_colour.red(), window_colour.green(), window_colour.blue()
    shown = [(colour.red(), colour.green(), colour.blue()) for colour in painted]
    assert states == ["done", "done", "done", "current", "upcoming"]
    assert all(contrast(colour, background) >= TRACK_CONTRAST for colour in shown[:4])
    assert shown[4] != background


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


def test_the_download_dialog_puts_its_steps_last(qtbot: QtBot, window: MainWindow) -> None:
    """The download dialog shows its step header at its bottom; the start dialog, for every job, shows none (D13)."""
    cloud = window.pages.page(PAGE_CLOUD)
    assert isinstance(cloud, CloudPage)
    batch_id = scenario_batch_id(DOWNLOADABLE)
    window.context.signals.open_download.emit(batch_id)
    area = window.findChild(DownloadArea)
    assert isinstance(area, DownloadArea)
    wait_for(qtbot, lambda: batch_id in area.dialogs)
    assert isinstance(_last_widget(area.dialogs[batch_id]), StepHeader)
    assert not cloud.start_dialog.findChildren(StepHeader)
