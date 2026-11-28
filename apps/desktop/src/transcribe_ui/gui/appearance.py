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

Windows' high contrast mode (an unknown colour scheme on the Windows platform) is left to the OS.
The windows11 style fills buttons and fields with its own WinUI colours unless the widget's own
palette sets the role (an application palette never counts as the widget's own), so the tints
never flatten them (`docs/ai/research/qt-appearance.md`).
"""

from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPalette

from transcribe_ui.api.classes import AppearanceSetting
from transcribe_ui.gui import constants
from transcribe_ui.gui.colours import is_dark, readable_tint, text_on

# Returns the accent colour to paint with, given the platform's palette (screenshots: a fixed one).
type AccentSource = Callable[[QPalette], QColor]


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
    """Return whether Windows' high contrast mode is on (Qt reports no colour scheme then); its colours stay."""
    unknown = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Unknown
    return unknown and QGuiApplication.platformName() == constants.WINDOWS_PLATFORM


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


def _tint_role(palette: QPalette, accent: QColor, roles: SurfaceRoles, strength: float) -> None:
    """Mix the accent into a surface role, keeping the text on it readable."""
    surface, text = roles
    surface_colour = rgb(active(palette, surface))
    text_colour = rgb(active(palette, text))
    tinted = readable_tint(surface_colour, rgb(accent), text_colour, strength)
    palette.setColor(surface, qt_colour(tinted))


def _tint(palette: QPalette, accent: QColor, scheme: constants.Scheme) -> None:
    """Mix the accent into the window and base backgrounds, keeping their text readable."""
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
    """Applies the appearance setting to the application and keeps it applied when the OS's scheme changes."""

    def __init__(
        self,
        app: QGuiApplication,
        accent: AccentSource = platform_accent,
        *,
        tinted: bool = constants.ACCENT_TINTED_BACKGROUNDS,
    ) -> None:
        """Paint `app`; `accent` picks the accent colour, `tinted` adds the background tints."""
        self._app = app
        self._accent = accent
        self._tinted = tinted
        # The applied setting; None until the first `apply`.
        self.setting: AppearanceSetting | None = None
        app.styleHints().colorSchemeChanged.connect(self._scheme_changed)

    def apply(self, setting: AppearanceSetting) -> None:
        """Paint in the scheme of `setting` from now on (nothing happens when it is applied already)."""
        if setting == self.setting:
            return
        self.setting = setting
        hints = self._app.styleHints()
        requested = requested_scheme(setting)
        if requested is None:
            hints.unsetColorScheme()
        else:
            hints.setColorScheme(_qt_scheme(requested))
        self.refresh()

    def refresh(self) -> None:
        """Build the palette again from the platform's (after a change of the setting or of the OS's scheme)."""
        app = self._app
        # Back to the platform's palette of the current scheme (a palette without set roles).
        app.setPalette(QPalette())
        if self.setting is None or high_contrast():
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

    def close(self) -> None:
        """Stop following the OS and give the platform its own scheme and palette back."""
        hints = self._app.styleHints()
        hints.colorSchemeChanged.disconnect(self._scheme_changed)
        self.setting = None
        hints.unsetColorScheme()
        self._app.setPalette(QPalette())

    def _scheme_changed(self, _scheme: Qt.ColorScheme) -> None:
        # After Qt has rebuilt its own palette for the new scheme.
        QTimer.singleShot(0, self.refresh)
