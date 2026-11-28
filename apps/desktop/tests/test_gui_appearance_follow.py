"""The appearance follows the OS (plan m8 M8.7): scheme and palette changes, high contrast, close.

Offscreen, Qt's platform cannot switch schemes or report high contrast, so the signals are
emitted by the tests and high contrast is injected.
"""

from collections.abc import Iterator
from contextlib import closing

import pytest
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from support.appearance import painted
from transcribe_ui.gui.appearance import Appearance, ContrastSource, active, high_contrast, rgb, scheme_of
from transcribe_ui.gui.application import application
from transcribe_ui.gui.colours import mix
from transcribe_ui.gui.constants import DARK, LIGHT, WINDOW_TINT, Rgb

TEAL_DARK = QColor("#0099A3")
DARK_TINTED = painted(DARK)
WINDOW = QPalette.ColorRole.Window
# How long a test waits for a rebuild in the next event loop pass, in milliseconds.
WAIT_MS = 2000
# How long a test lets further event loop passes run after a rebuild, in milliseconds.
SETTLE_MS = 50
# The rebuilds of `apply` and of one platform change.
TWO_REBUILDS = 2


def _teal(_platform: QPalette) -> QColor:
    return TEAL_DARK


def _high_contrast() -> bool:
    return True


class ContrastSwitch:
    """A contrast source the test turns on and off (as the OS's accessibility setting)."""

    def __init__(self) -> None:
        """Start without high contrast."""
        self.on = False

    def __call__(self) -> bool:
        """Return whether high contrast is on."""
        return self.on


class Counted:
    """Counts the rebuilds of an appearance (wraps its `refresh`)."""

    def __init__(self, appearance: Appearance, monkeypatch: pytest.MonkeyPatch) -> None:
        """Wrap `appearance.refresh`."""
        self.calls = 0
        self._refresh = appearance.refresh
        monkeypatch.setattr(appearance, "refresh", self)

    def __call__(self) -> None:
        """Count, then rebuild."""
        self.calls += 1
        self._refresh()


class PaletteHook(QObject):
    """Calls `platform_changed` on every `ApplicationPaletteChange`, as `GuiApplication` makes the GUI do."""

    def __init__(self, appearance: Appearance) -> None:
        """Hook `appearance`."""
        super().__init__()
        self._appearance = appearance

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 -- Qt's virtual method.
        """Pass palette changes of the application on."""
        if watched is QApplication.instance() and event.type() == QEvent.Type.ApplicationPaletteChange:
            self._appearance.platform_changed()
        return False


@pytest.fixture
def app(qtbot: QtBot) -> QApplication:
    """Return the test application (pytest-qt's)."""
    assert qtbot is not None
    return application()


@pytest.fixture
def appearance(app: QApplication) -> Iterator[Appearance]:
    """Return an appearance with a teal accent (the platform's palette back afterwards)."""
    made = Appearance(app, _teal)
    yield made
    made.close()


class Appearances:
    """Makes appearances over the test application and closes them all at the end."""

    def __init__(self, app: QApplication) -> None:
        """Make them over `app`."""
        self._app = app
        self._made: list[Appearance] = []

    def make(self, contrast: ContrastSource = high_contrast) -> Appearance:
        """Return a new appearance with the teal accent and `contrast`."""
        made = Appearance(self._app, _teal, contrast=contrast)
        self._made.append(made)
        return made

    def close(self) -> None:
        """Close every appearance made (closing twice does nothing)."""
        for made in self._made:
            made.close()


@pytest.fixture
def appearances(app: QApplication) -> Iterator[Appearances]:
    """Return a maker of appearances; each is closed afterwards, also when the test fails."""
    with closing(Appearances(app)) as maker:
        yield maker


def _window() -> QColor:
    return active(QApplication.palette(), WINDOW)


def test_apply_is_idempotent(appearance: Appearance, monkeypatch: pytest.MonkeyPatch) -> None:
    """The same setting again rebuilds nothing."""
    counted = Counted(appearance, monkeypatch)
    appearance.apply(DARK_TINTED)
    appearance.apply(DARK_TINTED)
    assert counted.calls == 1


def test_a_scheme_the_platform_shows_keeps_its_palette(app: QApplication, appearance: Appearance) -> None:
    """Light on a light platform: the platform's palette, tinted (no fallback palette)."""
    platform = rgb(_window())
    appearance.apply(painted(LIGHT))
    assert rgb(_window()) == mix(platform, rgb(TEAL_DARK), WINDOW_TINT[LIGHT])
    assert app.styleHints().colorScheme() != Qt.ColorScheme.Dark


def test_a_scheme_change_of_the_os_rebuilds(
    app: QApplication, appearance: Appearance, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`colorSchemeChanged` rebuilds the palette once, in the next event loop pass."""
    appearance.apply(painted("system"))
    counted = Counted(appearance, monkeypatch)
    app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Dark)
    app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Light)
    assert counted.calls == 0
    qtbot.waitUntil(lambda: counted.calls == 1, timeout=WAIT_MS)


def test_its_own_palette_changes_start_no_rebuild(
    app: QApplication, appearance: Appearance, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A palette change of the platform rebuilds; the rebuild's own palette changes do not start another."""
    hook = PaletteHook(appearance)
    app.installEventFilter(hook)
    counted = Counted(appearance, monkeypatch)
    appearance.apply(DARK_TINTED)
    # The platform's palette changes (here: reset by hand, as a new accent colour would).
    app.setPalette(QPalette())
    qtbot.waitUntil(lambda: scheme_of(_window()) == DARK, timeout=WAIT_MS)
    qtbot.wait(SETTLE_MS)
    app.removeEventFilter(hook)
    assert counted.calls == TWO_REBUILDS


def test_high_contrast_keeps_the_platforms_colours(app: QApplication, appearances: Appearances) -> None:
    """Under high contrast, Dark changes neither the scheme nor the palette."""
    platform = _window()
    appearances.make(contrast=_high_contrast).apply(DARK_TINTED)
    accent = active(QApplication.palette(), QPalette.ColorRole.Accent)
    assert (_window(), accent != TEAL_DARK) == (platform, True)
    assert app.styleHints().colorScheme() != Qt.ColorScheme.Dark


def test_close_twice_and_a_new_appearance(appearances: Appearances) -> None:
    """`close` may run twice; a new appearance after it works as the first."""
    platform = _window()
    first = appearances.make()
    first.apply(DARK_TINTED)
    first.close()
    first.close()
    first.apply(DARK_TINTED)
    assert _window() == platform
    second = appearances.make()
    second.apply(DARK_TINTED)
    assert scheme_of(_window()) == DARK
    second.close()
    assert _window() == platform


def test_high_contrast_turned_on_and_off_at_runtime(app: QApplication, appearances: Appearances, qtbot: QtBot) -> None:
    """On: the platform's palette (no scheme, no tint); off again: the dark scheme and the tint are back."""
    platform = _window()
    switch = ContrastSwitch()
    appearances.make(contrast=switch).apply(DARK_TINTED)
    dark = _window()
    signal = app.styleHints().accessibility().contrastPreferenceChanged
    switch.on = True
    signal.emit(Qt.ContrastPreference.HighContrast)
    qtbot.waitUntil(lambda: _window() == platform, timeout=WAIT_MS)
    switch.on = False
    signal.emit(Qt.ContrastPreference.NoPreference)
    qtbot.waitUntil(lambda: _window() == dark, timeout=WAIT_MS)
    assert scheme_of(dark) == DARK


def _backgrounds() -> tuple[Rgb, Rgb]:
    palette = QApplication.palette()
    return rgb(active(palette, WINDOW)), rgb(active(palette, QPalette.ColorRole.Base))


def test_the_tint_turns_off_and_on_live(appearance: Appearance) -> None:
    """Turning the tint off gives the platform's Window and Base at once; on again, both lean to the accent."""
    platform = _backgrounds()
    appearance.apply(painted(LIGHT, tinted=False))
    plain = _backgrounds()
    appearance.apply(painted(LIGHT))
    tinted = _backgrounds()
    assert plain == platform
    assert tinted[0] == mix(platform[0], rgb(TEAL_DARK), WINDOW_TINT[LIGHT])
    assert tinted[1] != platform[1]


def test_the_tint_turns_off_after_it_was_on(appearance: Appearance) -> None:
    """From tinted to off on the same appearance: exactly the platform's backgrounds; the accent stays (option A)."""
    platform = _backgrounds()
    appearance.apply(painted(LIGHT))
    appearance.apply(painted(LIGHT, tinted=False))
    assert _backgrounds() == platform
    assert active(QApplication.palette(), QPalette.ColorRole.Accent) == TEAL_DARK
