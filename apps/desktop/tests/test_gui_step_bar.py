"""The step bar at the window's bottom (plan m8 M8.12, M8.15).

The window runs offscreen over the seeded scenarios. The step bar spans the window's full width
at two sizes and sits below everything else; it shows the step header of the page shown and an
empty space of the same height on the pages without steps, so the pages keep their height. The
tracks keep their contrast in the light and the dark
scheme, and a narrow bar cuts its titles instead of widening the window (again for a new font;
mirrored right to left). Titles are plain text, and a header that opens nothing gives no reasons. The download is a step
page of the job page (requirements Q45); the start dialog has no header (D13).
"""

from collections.abc import Iterator
from contextlib import ExitStack
from itertools import pairwise
from pathlib import Path

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QStyle, QStyleFactory, QWidget
from pytestqt import exceptions
from pytestqt.qtbot import QtBot

from support.actions import scenario_batch_id
from support.flow_window import navigate
from support.gated import WAIT_MS, wait_for
from support.step_window import READY, SMALL_SCREEN_ROOM, jobs_of, open_scenario_job, resize_window, scenario_window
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
from transcribe_ui.gui.steps.flow import job_flow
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
# Side of the small window a header is shown in, in pixels.
HOLDER_SIZE = 100
# A title too long for half of its asked width, and one with an ampersand.
LONG_TITLE = "3. Extract audio and upload"
AMPERSAND_TITLE = "3. Extract audio & upload"
# How much larger the font is made for a title that is cut again.
FONT_GROWTH = 1.5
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
    _wait_shared_by_need(qtbot, header)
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


def _share_mismatch(header: StepHeader) -> str:
    """Describe the steps' widths unless each step has the width its title asks for and those given more share equally.

    So the steps are equal while every title fits an equal share; a step with a longer title is
    as wide as it asks, and no step given more is narrower than one at its need. Returns "" when
    the widths are so.
    """
    widths = [column.width() for column in _columns(header)]
    wanted = [column.sizeHint().width() for column in _columns(header)]
    raised = [width for width, need in zip(widths, wanted, strict=True) if width > need]
    level = min(raised, default=0)
    least = [max(need, level - TRACK_SLACK) for need in wanted]
    even = max(raised, default=level) - level <= TRACK_SLACK
    if even and all(width >= low for width, low in zip(widths, least, strict=True)):
        return ""
    return f"widths {widths}, wanted {wanted}"


def _wait_shared_by_need(qtbot: QtBot, header: StepHeader) -> None:
    """Wait until the steps share the header by need (`_share_mismatch`); fail naming the widths and what the steps ask.

    A title that changed (a check mark, a bold font) asks for its new width at once, but Qt lays
    the steps out again only two posted layout requests later (the step's, then the header's), so
    until the event loop has run them the steps keep the widths of the titles before.
    """
    try:
        qtbot.waitUntil(lambda: not _share_mismatch(header), timeout=WAIT_MS)
    except exceptions.TimeoutError:
        pytest.fail(f"The steps do not share the header by need: {_share_mismatch(header)}")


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
    """Every step header of the window's pages is in the bar (no dialog has one)."""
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

    Each title is cut within its button margins, its full title the tooltip.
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
    # A cut title keeps the button margins on both sides, clear of the focus frame.
    shown = [title.fontMetrics().horizontalAdvance(title.shown_text()) for title in titles]
    assert all(width <= title.width() - margin for width, title in zip(shown, titles, strict=True))


def _cut(titles: list[StepTitle]) -> list[str]:
    """Describe each title shown cut: its full and shown text, the font, its text's width and the room it has."""
    found = []
    for title in titles:
        if title.shown_text() != title.title() or title.toolTip():
            font = title.font()
            advance = title.fontMetrics().horizontalAdvance(title.title())
            found.append(
                f"{title.title()!r} shown as {title.shown_text()!r} (tooltip {title.toolTip()!r}): "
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


@pytest.fixture
def held_header(qtbot: QtBot) -> Iterator[StepHeader]:
    """Return a shown step header inside a small window, so the window system never clamps its width to the screen."""
    holder = QWidget()
    qtbot.addWidget(holder)
    holder.resize(HOLDER_SIZE, HOLDER_SIZE)
    header = StepHeader(holder)
    holder.show()
    qtbot.waitExposed(holder)
    yield header
    holder.close()


def _styled(header: StepHeader, style_name: str) -> StepHeader:
    """Return `header` with all its widgets using the style `style_name` (the header owns the style)."""
    style = QStyleFactory.create(style_name)
    style.setParent(header)
    header.setStyle(style)
    for widget in header.findChildren(QWidget):
        widget.setStyle(style)
    return header


@pytest.mark.parametrize("style_name", QStyleFactory.keys())
@pytest.mark.parametrize("room", ROOMS)
def test_a_wide_header_shows_whole_titles(qtbot: QtBot, held_header: StepHeader, style_name: str, room: float) -> None:
    """As wide as its titles ask in all (its size hint), or wider, the header shows them whole, in every style.

    The titles get their width from the header's layout after it was resized (a posted layout
    request, later on Windows), so the test waits until the layout placed the steps. The header is
    a child of a small window, so a width beyond the screen stays as asked.
    """
    header = _styled(held_header, style_name)
    header.show_stage("check")
    width = round(header.sizeHint().width() * room)
    header.resize(width, header.sizeHint().height())
    wait_for(qtbot, lambda: _placed(header, width))
    _wait_whole(qtbot, header.findChildren(StepTitle))
    _wait_shared_by_need(qtbot, header)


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
    narrower = [title.width() < title.sizeHint().width() for title in titles]
    cut = [title.sizeHint().width() for title, short in zip(titles, narrower, strict=True) if short]
    whole = [title.sizeHint().width() for title, short in zip(titles, narrower, strict=True) if not short]
    assert cut, "a title must be cut"
    assert min(cut) >= max(whole), (cut, whole)
    # A title given less than it asks shows cut, the others whole.
    assert [title.shown_text() != title.title() for title in titles] == narrower
    # The whole titles get what they ask for, no more: the rest goes to the cut ones.
    whole_steps = [column for column in _columns(header) if not _short(_title_of(column))]
    assert all(column.width() == column.sizeHint().width() for column in whole_steps)


def _short(title: StepTitle) -> bool:
    """Return whether the title is narrower than it asks for."""
    return title.width() < title.sizeHint().width()


def test_a_right_to_left_header_is_mirrored(qtbot: QtBot, held_header: StepHeader) -> None:
    """Right to left, the first step is at the right end and each next one to the left of the one before."""
    header = held_header
    header.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    header.show_stage("check")
    width = round(header.sizeHint().width() * ROOMS[1])
    header.resize(width, header.sizeHint().height())
    wait_for(qtbot, lambda: header.width() == width and _columns(header)[0].geometry().right() == width - 1)
    boxes = [column.geometry() for column in _columns(header)]
    assert boxes[-1].left() == 0
    assert all(box.left() > after.right() for box, after in pairwise(boxes)), boxes


def test_a_header_that_opens_nothing_gives_no_reasons(held_header: StepHeader) -> None:
    """On a header whose titles open nothing (New job), no title says why its step cannot be opened."""
    held_header.show_flow(job_flow(None), "files")
    titles = held_header.findChildren(StepTitle)
    assert not any(title.accessibleDescription() for title in titles)
    assert all(title.toolTip() in {"", title.title()} for title in titles)


def test_a_title_is_cut_again_for_a_new_font(qtbot: QtBot) -> None:
    """At the same width, a larger font cuts the title again to fit its room (no resize comes)."""
    holder = QWidget()
    qtbot.addWidget(holder)
    title = StepTitle(holder)
    title.show_title(LONG_TITLE, holder.font(), "")
    title.setFixedWidth(title.sizeHint().width() // 2)
    holder.show()
    qtbot.waitExposed(holder)
    larger = title.font()
    larger.setPointSizeF(larger.pointSizeF() * FONT_GROWTH)
    title.setFont(larger)
    assert title.fontMetrics().horizontalAdvance(title.shown_text()) <= title.text_room()


def test_an_ampersand_is_plain_text(qtbot: QtBot) -> None:
    """An `&` in a (translated) title shows as typed and makes no keyboard shortcut.

    The button's own text stays empty, so the style draws no mnemonic underline; only the title's painted text shows.
    """
    holder = QWidget()
    qtbot.addWidget(holder)
    title = StepTitle(holder)
    title.show_title(AMPERSAND_TITLE, holder.font(), "")
    title.setFixedWidth(title.sizeHint().width())
    holder.show()
    qtbot.waitExposed(holder)
    assert (title.shown_text(), title.text(), title.shortcut().isEmpty()) == (AMPERSAND_TITLE, "", True)


def test_no_steps_share_nothing() -> None:
    """A row without steps gets no widths (and raises nothing)."""
    assert not share_widths(SHORT_BY, (), ())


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


def test_the_download_is_a_step_of_the_job_page(qtbot: QtBot, window: MainWindow) -> None:
    """Step 5 shows inside the job page with the bar's header (no dialog of its own); the start dialog shows none (D13)."""
    cloud = window.pages.page(PAGE_CLOUD)
    assert isinstance(cloud, CloudPage)
    batch_id = scenario_batch_id(DOWNLOADABLE)
    window.context.signals.open_step.emit(batch_id, "download")
    area = window.findChild(DownloadArea)
    assert isinstance(area, DownloadArea)
    page = area.page
    assert page is not None
    wait_for(qtbot, lambda: page.shows(batch_id))
    assert (page.window(), window.pages.step_bar.shown_header()) == (window, jobs_of(window).page_view.steps)
    assert not cloud.start_dialog.findChildren(StepHeader)
