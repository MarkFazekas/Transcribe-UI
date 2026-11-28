"""The GUI's appearance: the colour scheme of the `appearance` setting and the accent colour (architecture §3.1 "GUI").

The platform's own style stays (Windows: `windows11`; macOS: the native one; elsewhere Qt's
default); only palette colours and two painted details (`gui/accent.py`) change:

- the colour scheme: `QStyleHints.setColorScheme` (`system`: `unsetColorScheme`, the OS
  decides), applied at start-up and after every load or save of the settings, without a
  restart. A platform that cannot switch (some Linux desktops, the offscreen platform) gets
  `FALLBACK_PALETTES` of the chosen scheme instead;
- the accent colour (`QPalette.ColorRole.Accent`, on Windows the OS's accent colour; the
  palette's highlight, else `FALLBACK_ACCENT`, when the platform reports none) on primary
  buttons and on the selected item of the left navigation (`gui/accent.py`);
- with `ACCENT_TINTED_BACKGROUNDS`, a light tint of the accent in the Window and Base roles,
  weakened where text would lose contrast.

High contrast (the OS's accessibility setting, `QAccessibilityHints.contrastPreference`; on
Windows also an unknown colour scheme) is left to the OS: no scheme request, no palette.
The windows11 style fills buttons and fields with its own WinUI colours unless the widget's own
palette sets the role (an application palette never counts as the widget's own), so the tints
never flatten them (`docs/ai/research/qt-appearance.md`).
"""

from collections.abc import Callable
from contextlib import ExitStack

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPalette

from transcribe_ui.api.classes import AppearanceSetting
from transcribe_ui.gui import constants
from transcribe_ui.gui.colours import TextNeed, is_dark, readable_tint, text_on

# Returns the accent colour to paint with, given the platform's palette (screenshots: a fixed one).
type AccentSource = Callable[[QPalette], QColor]
# Tells whether the OS asks for high contrast (tests: a fixed answer).
type ContrastSource = Callable[[], bool]


def rgb(colour: QColor) -> constants.Rgb:
    """Return a Qt colour's red, green and blue (its alpha is dropped)."""
    return colour.red(), colour.green(), colour.blue()


def qt_colour(colour: constants.Rgb) -> QColor:
    """Return the Qt colour of red, green and blue values."""
    red, green, blue = colour
    return QColor(red, green, blue)


def active(palette: QPalette, role: QPalette.ColorRole) -> QColor:
    """Return a role's colour of the active window's group."""
    return palette.color(QPalette.ColorGroup.Active, role)


def scheme_of(surface: QColor) -> constants.Scheme:
    """Return the scheme a surface colour belongs to: dark when white text reads better on it."""
    return constants.DARK if is_dark(rgb(surface)) else constants.LIGHT


def high_contrast() -> bool:
    """Return whether the OS asks for high contrast; its colours then stay as they are.

    `contrastPreference` (Qt 6.10+) reports it whatever colour scheme the app requested (Qt's
    Windows theme: Windows' high contrast themes; other platforms as their Qt theme reports). On
    Windows Qt also reports no colour scheme in high contrast (`effectiveColorScheme`), checked too.
    """
    hints = QGuiApplication.styleHints()
    if hints.accessibility().contrastPreference() == Qt.ContrastPreference.HighContrast:
        return True
    unknown = hints.colorScheme() == Qt.ColorScheme.Unknown
    return unknown and QGuiApplication.platformName() == constants.WINDOWS_PLATFORM


def text_need(palette: QPalette, role: QPalette.ColorRole, minimum: float) -> TextNeed:
    """Return a text role of the palette and the contrast it needs on a tint."""
    colour = active(palette, role)
    return TextNeed(rgb(colour), colour.alphaF(), minimum)


def platform_accent(palette: QPalette) -> QColor:
    """Return the platform's accent colour: its Accent role, else its highlight, else the app's own blue."""
    for role in (QPalette.ColorRole.Accent, QPalette.ColorRole.Highlight):
        colour = active(palette, role)
        if colour.isValid() and colour.alpha() > 0:
            return colour
    return QColor(constants.FALLBACK_ACCENT)


def on_accent_preferred(scheme: constants.Scheme) -> constants.Rgb:
    """Return the text colour the OS puts on its accent colour (Windows 11: white in light, black in dark)."""
    return constants.WHITE if scheme == constants.LIGHT else constants.BLACK


def fallback_palette(scheme: constants.Scheme) -> QPalette:
    """Return the palette of `scheme` for a platform that cannot switch to it."""
    palette = QPalette()
    for name, colour in constants.FALLBACK_PALETTES[scheme].items():
        palette.setColor(getattr(QPalette.ColorRole, name), QColor(colour))
    disabled = QColor(constants.FALLBACK_DISABLED_TEXT[scheme])
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, disabled)
    return palette


def requested_scheme(setting: AppearanceSetting) -> constants.Scheme | None:
    """Return the scheme a setting asks for; None for `system` (the OS decides)."""
    if setting == "system":
        return None
    return setting


def _qt_scheme(scheme: constants.Scheme) -> Qt.ColorScheme:
    return Qt.ColorScheme.Dark if scheme == constants.DARK else Qt.ColorScheme.Light


# A surface's palette role and the role of the text on it.
type SurfaceRoles = tuple[QPalette.ColorRole, QPalette.ColorRole]


def surface_needs(palette: QPalette, text: QPalette.ColorRole) -> tuple[TextNeed, ...]:
    """Return what must read on a tinted surface: its text (7:1), placeholders and links (4.5:1)."""
    secondary = constants.SECONDARY_TEXT_CONTRAST
    return (
        text_need(palette, text, constants.SURFACE_TEXT_CONTRAST),
        text_need(palette, QPalette.ColorRole.PlaceholderText, secondary),
        text_need(palette, QPalette.ColorRole.Link, secondary),
    )


def _tint_role(palette: QPalette, accent: QColor, roles: SurfaceRoles, strength: float) -> None:
    """Mix the accent into a surface role, keeping the texts on it readable."""
    surface, text = roles
    surface_colour = rgb(active(palette, surface))
    tinted = readable_tint(surface_colour, rgb(accent), strength, surface_needs(palette, text))
    palette.setColor(surface, qt_colour(tinted))


def _tint(palette: QPalette, accent: QColor, scheme: constants.Scheme) -> None:
    """Mix the accent into the window and base backgrounds, keeping their texts readable."""
    roles = QPalette.ColorRole
    window_strength = constants.WINDOW_TINT[scheme]
    base_strength = constants.BASE_TINT[scheme]
    _tint_role(palette, accent, (roles.Window, roles.WindowText), window_strength)
    _tint_role(palette, accent, (roles.Base, roles.Text), base_strength)


def _follow_accent(palette: QPalette, accent: QColor, scheme: constants.Scheme) -> None:
    """Make the selection colour the accent painted elsewhere (as the windows11 style does)."""
    text = text_on(rgb(accent), on_accent_preferred(scheme))
    palette.setColor(QPalette.ColorRole.Highlight, accent)
    palette.setColor(QPalette.ColorRole.HighlightedText, qt_colour(text))


class Appearance:
    """Applies the appearance setting to the application and keeps it applied when the OS's colours change.

    It follows the OS: a change of its colour scheme (`colorSchemeChanged`), of its contrast
    preference, and of the application palette the platform gives (`platform_changed`, called
    by `gui/application.py` on `ApplicationPaletteChange`, such as a new accent colour). Its own
    palette changes are ignored there while it rebuilds. That holds because Qt delivers them
    synchronously (6.12: `sendEvent` in `handlePaletteChanged`), so a rebuild starts no other; a
    Qt that posted them would make rebuilds loop, which `test_gui_appearance_wiring.py` would catch.
    """

    def __init__(
        self,
        app: QGuiApplication,
        accent: AccentSource = platform_accent,
        *,
        tinted: bool = constants.ACCENT_TINTED_BACKGROUNDS,
        contrast: ContrastSource = high_contrast,
    ) -> None:
        """Paint `app`; `accent` picks the accent colour, `tinted` adds the tints, `contrast` tells high contrast."""
        self._app = app
        self._accent = accent
        self._tinted = tinted
        self._contrast = contrast
        # The applied setting; None until the first `apply` and after `close`.
        self.setting: AppearanceSetting | None = None
        # While `refresh` sets the palette (its own changes are not the platform's).
        self._refreshing = False
        # Whether a rebuild is queued (several changes in one event loop pass need one).
        self._queued = False
        self._open = True
        hints = app.styleHints()
        # Qt rebuilds its own palette after this signal; `platform_changed` waits for that.
        hints.colorSchemeChanged.connect(self.platform_changed)
        hints.accessibility().contrastPreferenceChanged.connect(self.platform_changed)

    def apply(self, setting: AppearanceSetting) -> None:
        """Paint in the scheme of `setting` from now on (nothing happens when it is applied already)."""
        if setting == self.setting or not self._open:
            return
        self.setting = setting
        self.refresh()

    def refresh(self) -> None:
        """Request the scheme and build the palette again (after a change of the setting or of the OS's colours).

        The scheme is requested again each time, so a rebuild after high contrast turned off brings
        it back whichever signal the OS sends first. What the request and the rebuild change
        themselves is ignored while they run (Qt delivers it synchronously; see the class).
        """
        # An `ExitStack` callback, not try/finally: the style checks refuse `finally` without `except`.
        with ExitStack() as stack:
            self._refreshing = True
            stack.callback(self._refreshed)
            self._request_scheme()
            self._rebuild()

    def platform_changed(self) -> None:
        """Rebuild the palette in the next event loop pass: the platform's palette, scheme or contrast changed.

        A change `refresh` makes itself is ignored, and changes before the rebuild share it.
        """
        if self._refreshing or self._queued or not self._open:
            return
        self._queued = True
        QTimer.singleShot(0, self._run_queued)

    def close(self) -> None:
        """Stop following the OS and give the platform its own scheme and palette back (again: nothing)."""
        if not self._open:
            return
        self._open = False
        hints = self._app.styleHints()
        hints.colorSchemeChanged.disconnect(self.platform_changed)
        hints.accessibility().contrastPreferenceChanged.disconnect(self.platform_changed)
        self.setting = None
        hints.unsetColorScheme()
        self._app.setPalette(QPalette())

    def _request_scheme(self) -> None:
        hints = self._app.styleHints()
        requested = None if self.setting is None else requested_scheme(self.setting)
        if requested is None or self._contrast():
            # High contrast: the OS's colours, whatever the setting asks.
            hints.unsetColorScheme()
        else:
            hints.setColorScheme(_qt_scheme(requested))

    def _rebuild(self) -> None:
        app = self._app
        # Back to the platform's palette of the current scheme (a palette without set roles).
        app.setPalette(QPalette())
        if self.setting is None or self._contrast():
            return
        platform = app.palette()
        requested = requested_scheme(self.setting)
        shown = scheme_of(active(platform, QPalette.ColorRole.Window))
        scheme = shown if requested is None else requested
        cannot_switch = scheme != shown
        palette = fallback_palette(scheme) if cannot_switch else QPalette()
        accent = self._accent(platform)
        palette.setColor(QPalette.ColorRole.Accent, accent)
        if cannot_switch or accent != active(platform, QPalette.ColorRole.Accent):
            _follow_accent(palette, accent, scheme)
        if self._tinted:
            _tint(palette, accent, scheme)
        app.setPalette(palette)

    def _refreshed(self) -> None:
        self._refreshing = False

    def _run_queued(self) -> None:
        self._queued = False
        if self._open:
            self.refresh()
