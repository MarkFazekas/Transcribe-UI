"""The appearance (plan m8 M8.7): the setting read at start-up, the colour rules, the palette, the accent widgets.

The offscreen platform cannot switch its colour scheme, so a requested scheme there exercises
the fallback palettes; the accent is fixed (the architect's teal) so the colours are known.
"""

from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QListWidget
from pytestqt.qtbot import QtBot

from support.appearance import painted
from support.fakes import seeded_ports
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.classes import AppearanceChoice, AppearanceSetting
from transcribe_ui.gui.accent import NavigationDelegate, PrimaryButton, primary_palette, selected_item_colour
from transcribe_ui.gui.appearance import Appearance, active, rgb, scheme_of
from transcribe_ui.gui.application import application
from transcribe_ui.gui.colours import TextNeed, contrast, mix, readable_tint, shown_on, text_on
from transcribe_ui.gui.constants import (
    BLACK,
    DARK,
    LIGHT,
    PLATFORM_CONTRAST_SHARE,
    SECONDARY_TEXT_CONTRAST,
    SURFACE_TEXT_CONTRAST,
    WHITE,
    WINDOW_TINT,
    Rgb,
)
from transcribe_ui.state.settings import SettingsStore, default_settings

SYSTEM: AppearanceSetting = "system"
# Qt's shade factor of the Windows accent without WinRT: AccentDark1 = `darker(120)`, AccentLight2 = two `lighter(120)`.
SHADE = 120
# The architect's Windows accent colour (teal) and Qt's light-mode accent of it (AccentDark1).
TEAL = QColor("#00B7C3")
TEAL_DARK = TEAL.darker(SHADE)
# Windows' default accent in light mode, the AccentDark1 of the default blue; Windows puts white text on it.
WINDOWS_BLUE: Rgb = (0, 0x5A, 0x9E)
# A dark blue, on which black text does not read.
NAVY: Rgb = (0x10, 0x20, 0x60)
# A red accent.
RED: Rgb = (0xC4, 0x2B, 0x1C)
LIGHT_GREY: Rgb = (0xF3, 0xF3, 0xF3)
# Qt's default link colour, and the opacity of Qt's placeholder text.
LINK_BLUE: Rgb = (0, 0, 0xFF)
HALF = 0.5
TEXT: Rgb = (0x1B, 0x1B, 0x1B)
# The contrast of black on white.
MOST_CONTRAST = 21
# A tint stronger than any the app uses.
STRONG_TINT = 0.5
# Size of the navigation list of the delegate test, in pixels.
LIST_SIZE = (200, 100)
# Pixels into the selected row where only its background shows (right) and where the mark would be (left).
BACKGROUND_INSET = 10
MARK_INSET = 4
WINDOW = QPalette.ColorRole.Window


def _teal(_platform: QPalette) -> QColor:
    return TEAL_DARK


@pytest.fixture
def app(qtbot: QtBot) -> QApplication:
    """Return the test application (pytest-qt's)."""
    assert qtbot is not None
    return application()


@pytest.fixture
def appearance(app: QApplication) -> Iterator[Appearance]:
    """Return an appearance with the teal accent (the platform's palette back afterwards)."""
    made = Appearance(app, _teal)
    yield made
    made.close()


def _window_colour() -> QColor:
    return active(QApplication.palette(), WINDOW)


def _store(tmp_path: Path, text: str | None) -> SettingsStore:
    path = tmp_path / "settings.json"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    return SettingsStore(path)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (None, painted(SYSTEM)),
        ("not json", painted(SYSTEM)),
        ('{"appearance": "blue", "tinted_backgrounds": "maybe"}', painted(SYSTEM)),
        ('{"appearance": "dark", "enabled_languages": []}', painted(DARK)),
        # Each field falls back on its own.
        ('{"appearance": "blue", "tinted_backgrounds": false}', painted(SYSTEM, tinted=False)),
        ('{"appearance": "dark", "tinted_backgrounds": "x"}', painted(DARK)),
    ],
)
def test_the_start_up_appearance_never_fails(tmp_path: Path, text: str | None, expected: AppearanceChoice) -> None:
    """No file, a broken one or an unknown value give the defaults; another broken field does not matter."""
    assert _store(tmp_path, text).appearance() == expected


def test_the_saved_appearance_is_read_back(tmp_path: Path) -> None:
    """A saved appearance is what the GUI starts with, read through the backend; a fresh one is `system`."""
    ports = seeded_ports(tmp_path)
    backend = Backend(ports)
    assert backend.appearance_choice() == painted(SYSTEM)
    ports.state.settings.save(default_settings().model_copy(update={"appearance": DARK, "tinted_backgrounds": False}))
    assert backend.appearance_choice() == painted(DARK, tinted=False)


def test_contrast_follows_wcag() -> None:
    """Black on white is 21:1, a colour on itself 1:1, in either order."""
    assert contrast(BLACK, WHITE) == pytest.approx(MOST_CONTRAST)
    assert contrast(WHITE, BLACK) == contrast(BLACK, WHITE)
    assert contrast(LIGHT_GREY, LIGHT_GREY) == pytest.approx(1)


def test_text_on_the_accent_keeps_the_convention() -> None:
    """White stays on Windows' blue; a light accent such as teal gets black; dark mode prefers black."""
    assert text_on(WINDOWS_BLUE, WHITE) == WHITE
    assert text_on(rgb(TEAL_DARK), WHITE) == BLACK
    assert text_on(rgb(TEAL.lighter(SHADE).lighter(SHADE)), BLACK) == BLACK
    assert text_on(NAVY, BLACK) == WHITE


@pytest.mark.parametrize("accent", [rgb(TEAL_DARK), RED, BLACK, WINDOWS_BLUE])
def test_tints_keep_the_text_readable(accent: Rgb) -> None:
    """However strong the tint asked for, the text keeps 7:1; a mild tint of a light accent is used whole."""
    needs = (TextNeed(TEXT, 1, SURFACE_TEXT_CONTRAST),)
    tinted = readable_tint(LIGHT_GREY, accent, STRONG_TINT, needs)
    assert contrast(tinted, TEXT) >= SURFACE_TEXT_CONTRAST
    mild = WINDOW_TINT[LIGHT]
    assert readable_tint(LIGHT_GREY, rgb(TEAL_DARK), mild, needs) == mix(LIGHT_GREY, rgb(TEAL_DARK), mild)


def test_a_dim_placeholder_keeps_its_own_contrast() -> None:
    """Qt's half-transparent placeholder (4:1 on white) keeps 95 % of that; a 4.5:1 link keeps 4.5:1."""
    placeholder = TextNeed(BLACK, HALF, SECONDARY_TEXT_CONTRAST)
    link = TextNeed(LINK_BLUE, 1, SECONDARY_TEXT_CONTRAST)
    tinted = readable_tint(WHITE, RED, STRONG_TINT, (placeholder, link))
    own = contrast(shown_on(placeholder, WHITE), WHITE)
    assert own < SECONDARY_TEXT_CONTRAST
    assert contrast(shown_on(placeholder, tinted), tinted) >= own * PLATFORM_CONTRAST_SHARE
    assert contrast(LINK_BLUE, tinted) >= SECONDARY_TEXT_CONTRAST
    assert tinted != WHITE


def test_the_scheme_is_applied_live(appearance: Appearance) -> None:
    """Dark and light apply at once (the fallback palette offscreen), with the accent as the selection."""
    appearance.apply(painted(DARK))
    palette = QApplication.palette()
    assert scheme_of(_window_colour()) == DARK
    accents = (active(palette, QPalette.ColorRole.Accent), active(palette, QPalette.ColorRole.Highlight))
    assert accents == (TEAL_DARK, TEAL_DARK)
    text = rgb(active(palette, QPalette.ColorRole.WindowText))
    assert contrast(rgb(_window_colour()), text) >= SURFACE_TEXT_CONTRAST
    appearance.apply(painted(LIGHT))
    assert scheme_of(_window_colour()) == LIGHT


def test_the_background_is_tinted_with_the_accent(app: QApplication) -> None:
    """Without the tints (option A) the platform's background stays; with them (B) it leans to the accent."""
    platform = rgb(_window_colour())
    with closing(Appearance(app, _teal)) as plain:
        plain.apply(painted(SYSTEM, tinted=False))
        plain_window = rgb(_window_colour())
    with closing(Appearance(app, _teal)) as tinted:
        tinted.apply(painted(SYSTEM))
        window = rgb(_window_colour())
    assert (plain_window, window) == (platform, mix(platform, rgb(TEAL_DARK), WINDOW_TINT[LIGHT]))
    # Closed: the platform's own palette again.
    assert rgb(_window_colour()) == platform


def test_a_next_step_button_has_a_soft_accent(appearance: Appearance, qtbot: QtBot) -> None:
    """A soft accent face (not the accent itself) with readable text and bold; disabled, a normal button."""
    appearance.apply(painted(LIGHT, tinted=False))
    button = PrimaryButton("Save")
    qtbot.addWidget(button)
    palette = primary_palette(button)
    assert palette is not None
    face = rgb(palette.color(QPalette.ColorRole.Button))
    base = rgb(palette.color(QPalette.ColorRole.Base))
    text = rgb(palette.color(QPalette.ColorRole.ButtonText))
    readable = contrast(face, text) >= SURFACE_TEXT_CONTRAST
    assert (face not in {base, rgb(TEAL_DARK)}, readable, button.font().bold()) == (True, True, True)
    assert not button.grab().isNull()
    button.setEnabled(False)
    assert primary_palette(button) is None


def test_the_selected_page_is_tinted(appearance: Appearance, qtbot: QtBot) -> None:
    """The selected navigation item shows the accent-tinted background; no mark where the style leaves no room."""
    appearance.apply(painted(LIGHT))
    navigation = QListWidget()
    qtbot.addWidget(navigation)
    navigation.setItemDelegate(NavigationDelegate(navigation))
    navigation.addItems(["New job", "Jobs"])
    navigation.setCurrentRow(0)
    navigation.resize(*LIST_SIZE)
    image = navigation.viewport().grab().toImage()
    rect = navigation.visualRect(navigation.model().index(0, 0))
    middle = rect.center().y()
    tint = selected_item_colour(navigation.palette())
    assert image.pixelColor(QPoint(rect.right() - BACKGROUND_INSET, middle)) == tint
    # Fusion (offscreen) leaves no room before the text, so no mark is drawn over it.
    assert image.pixelColor(QPoint(rect.left() + MARK_INSET, middle)) != TEAL_DARK
    text = rgb(active(navigation.palette(), QPalette.ColorRole.Text))
    assert contrast(rgb(tint), text) >= SURFACE_TEXT_CONTRAST
