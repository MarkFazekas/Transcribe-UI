"""Constants of the GUI frontend (architecture §3.1 "GUI")."""

import logging
from collections.abc import Mapping
from types import MappingProxyType
from typing import Final, Literal

from transcribe_ui.constants import DISTRIBUTION_NAME
from transcribe_ui.credentials.constants import ERROR_CREDENTIALS_INVALID, ERROR_CREDENTIALS_MISSING
from transcribe_ui.runpod.constants import ERROR_CLOUD_NOT_SET_UP, ERROR_CLOUD_SETUP_OUTDATED
from transcribe_ui.runs.constants import ERROR_CLEANUP_PENDING
from transcribe_ui.state.constants import ERROR_APP_BUSY

# A colour scheme the GUI paints in.
type Scheme = Literal["light", "dark"]
# An opaque sRGB colour: red, green and blue, each 0 to 255.
type Rgb = tuple[int, int, int]
# Colours of a palette: `QPalette.ColorRole` name -> colour (a hexadecimal `#` colour).
type RolePalette = Mapping[str, str]

# Name of a thread pool of the GUI's request bridge.
type PoolName = Literal["scan", "long", "short", "poll"]
# Where a call is: waiting in its pool, running on a pool thread, or completed.
type CallState = Literal["queued", "running", "done"]
# Where an activity of the panel is.
type ActivityState = Literal["queued", "running", "stopped", "failed", "finished"]
# A fix the error dialog offers for an error code (presentation; the backend decides).
type FixKind = Literal["accounts", "cloud_setup", "open_batch", "retry"]

# State of a call waiting in its pool.
CALL_QUEUED: Final[CallState] = "queued"
# State of a call running on a pool thread.
CALL_RUNNING: Final[CallState] = "running"
# State of a completed call.
CALL_DONE: Final[CallState] = "done"

# The one key of a single-flight channel (the poll has one tick at a time).
POLL_KEY: Final = "poll"
# Channel key of the probe of the stored Runpod key (`check_runpod_key`; a new probe replaces one in flight).
RUNPOD_ACCESS_KEY: Final = "runpod_access"

# Command line the `QApplication` is created with (its application name).
QT_APPLICATION_ARGUMENTS: Final = (DISTRIBUTION_NAME,)
# Log file of the GUI in the user log dir; each frontend has its own, so no two frontends rotate one file.
GUI_LOG_FILE_NAME: Final = "transcribe-ui-gui.log"
# Module of the GUI's start (`run_gui`), imported by `gui/main.py` only after the display check.
GUI_APP_MODULE: Final = "transcribe_ui.gui.app"
# Logger that receives the messages of Qt (warnings, platform plugin notes).
QT_LOGGER_NAME: Final = "transcribe_ui.gui.qt"
# Log level of each Qt message type, by the `QtMsgType` member's name (others log as warnings).
QT_LOG_LEVELS: Final[Mapping[str, int]] = MappingProxyType(
    {
        "QtDebugMsg": logging.DEBUG,
        "QtInfoMsg": logging.INFO,
        "QtWarningMsg": logging.WARNING,
        "QtCriticalMsg": logging.ERROR,
        "QtFatalMsg": logging.CRITICAL,
    },
)

# Pool of folder scans, so a new file selection never waits behind uploads or downloads (Q33).
SCAN_POOL: Final[PoolName] = "scan"
# Pool of long requests (review, conversion and upload, downloads, cleanup, cloud setup).
LONG_POOL: Final[PoolName] = "long"
# Pool of every other user-started request, so Stop and lists never wait behind an upload.
SHORT_POOL: Final[PoolName] = "short"
# Pool of the start-up checks, the poll and "Refresh now" (one reserved thread).
POLL_POOL: Final[PoolName] = "poll"
# Threads of the scan pool: one (the selection sends scans on a `latest` channel, so a new one replaces the last).
SCAN_POOL_THREADS: Final = 1
# Threads of the long pool.
LONG_POOL_THREADS: Final = 3
# Threads of the short pool.
SHORT_POOL_THREADS: Final = 3
# Threads of the poll pool: one, reserved, so ticks queue only behind a start-up check or Refresh now.
POLL_POOL_THREADS: Final = 1
# Threads of each pool.
POOL_THREADS: Final[Mapping[PoolName, int]] = MappingProxyType(
    {
        SCAN_POOL: SCAN_POOL_THREADS,
        LONG_POOL: LONG_POOL_THREADS,
        SHORT_POOL: SHORT_POOL_THREADS,
        POLL_POOL: POLL_POOL_THREADS,
    },
)
# Pool of each request action that does not run on the short pool (presentation of threading, not a business rule).
ACTION_POOLS: Final[Mapping[str, PoolName]] = MappingProxyType(
    {
        "scan_tree": SCAN_POOL,
        "review_batch": LONG_POOL,
        "run_upload": LONG_POOL,
        "run_download": LONG_POOL,
        "import_custom_plan": LONG_POOL,
        "create_retry_batch": LONG_POOL,
        "cleanup_cloud": LONG_POOL,
        "setup_cloud": LONG_POOL,
        # Up to half a minute against a hanging API: never in the way of Stop and the lists.
        "check_runpod_key": LONG_POOL,
        "refresh_status": POLL_POOL,
        "reconcile_cloud": POLL_POOL,
    },
)
# Pool of the actions `ACTION_POOLS` does not list.
DEFAULT_POOL: Final[PoolName] = SHORT_POOL

# Least time between two repaints of a view that shows progress events, in milliseconds.
PROGRESS_REPAINT_MS: Final = 100
# Object name of that repaint timer (`gui/repaint.py`), so tests can wait until it has repainted.
REPAINT_TIMER_NAME: Final = "repaint_timer"
# Seconds after a dialog asked for a size within which a different size is the window system's
# answer (a clamp), not a resize by the user (`gui/fitting.py`).
FIT_ANSWER_S: Final = 1.0
# Share of the screen's available width and height a dialog grows to at most (`gui/fitting.py`).
SCREEN_SHARE: Final = 0.9
# The least a label cut in the middle shows (`gui/eliding.py`).
ELIDED_LEAST_TEXT: Final = "……"
# Space between a step page's buttons and its destructive ones (Delete, the cleanups), in pixels.
ACTION_GAP: Final = 24
# How long the app waits for running requests after the event loop ended before ending the process, in milliseconds.
SHUTDOWN_WAIT_MS: Final = 15_000

# Environment variable naming the Qt platform plugin(s), `;`-separated, each with optional `:args`.
QT_PLATFORM_VARIABLE: Final = "QT_QPA_PLATFORM"
# Environment variable naming the X11 display.
X11_DISPLAY_VARIABLE: Final = "DISPLAY"
# Environment variable naming the Wayland display.
WAYLAND_DISPLAY_VARIABLE: Final = "WAYLAND_DISPLAY"
# Environment variable handing a Wayland client an already connected socket.
WAYLAND_SOCKET_VARIABLE: Final = "WAYLAND_SOCKET"
# Environment variable naming the folder of the Wayland sockets.
RUNTIME_DIR_VARIABLE: Final = "XDG_RUNTIME_DIR"
# Socket libwayland connects to when WAYLAND_DISPLAY is not set (in XDG_RUNTIME_DIR).
DEFAULT_WAYLAND_SOCKET: Final = "wayland-0"
# Environment variables of which the default Qt platform (xcb or Wayland) needs one, on non-macOS POSIX systems.
DISPLAY_VARIABLES: Final = (X11_DISPLAY_VARIABLE, WAYLAND_DISPLAY_VARIABLE)
# Qt platform plugin of X11, which needs `DISPLAY`.
X11_PLATFORM: Final = "xcb"
# Prefix of the Qt platform plugins of Wayland (`wayland`, `wayland-egl`, ...), which need `WAYLAND_DISPLAY`.
WAYLAND_PLATFORM_PREFIX: Final = "wayland"
# Qt platform plugins that need neither a display server nor a device, so they always start.
HEADLESS_PLATFORMS: Final = frozenset(("offscreen", "minimal", "vnc"))
# `sys.platform` values that always have a display for Qt (Windows, macOS).
DESKTOP_PLATFORMS: Final = frozenset(("win32", "darwin"))
# Message of `display_unavailable` when QT_QPA_PLATFORM is not set and no display variable is.
NO_DISPLAY_MESSAGE: Final = (
    "No display is available for the GUI: neither DISPLAY nor WAYLAND_DISPLAY is set. "
    "Use the `transcribe-ui` command line instead."
)
# Message of `display_unavailable` when no platform QT_QPA_PLATFORM names can start (`{platforms}`: its value).
FORCED_PLATFORM_MESSAGE: Final = (
    "No display is available for the GUI: QT_QPA_PLATFORM={platforms} cannot start here "
    "(xcb needs DISPLAY, wayland needs WAYLAND_DISPLAY or a wayland-0 socket, device platforms are not supported). "
    "Use the `transcribe-ui` command line instead."
)

# Window title, the app's name (the app version is appended once `get_app_info` answered, M6.3).
WINDOW_TITLE: Final = "Transcribe-UI"
# Key of the "New job" page.
PAGE_NEW_JOB: Final = "new_job"
# Key of the "Jobs" page.
PAGE_JOBS: Final = "jobs"
# Key of the "Cloud" page.
PAGE_CLOUD: Final = "cloud"
# Key of the "Settings" page.
PAGE_SETTINGS: Final = "settings"
# The navigation's pages in order: key, whether the page needs the database (Q33); titles: `gui/texts.py`.
PAGES: Final = (
    (PAGE_NEW_JOB, True),
    (PAGE_JOBS, True),
    (PAGE_CLOUD, True),
    (PAGE_SETTINGS, False),
)
# Bus signal that tells the pages that batches changed (a tuple of batch ids; empty: any batch).
BATCHES_CHANGED_SIGNAL: Final = "batches_changed"
# How long a status bar message stays, in milliseconds.
STATUS_MESSAGE_MS: Final = 5000

# Settings section of the accounts (credentials) page.
SECTION_ACCOUNTS: Final = "accounts"
# Settings section of the cloud setup page.
SECTION_CLOUD_SETUP: Final = "cloud_setup"
# Error codes that have a fix in the GUI, and the fix (any other code renders with the generic layout).
ERROR_FIXES: Final[Mapping[str, FixKind]] = MappingProxyType(
    {
        ERROR_CREDENTIALS_MISSING: "accounts",
        ERROR_CREDENTIALS_INVALID: "accounts",
        ERROR_CLOUD_NOT_SET_UP: "cloud_setup",
        ERROR_CLOUD_SETUP_OUTDATED: "cloud_setup",
        ERROR_CLEANUP_PENDING: "open_batch",
        ERROR_APP_BUSY: "retry",
    },
)
# Details key of `cleanup_pending` that lists the batches to clean up (each `{batch_id, name}`).
CLEANUP_PENDING_BATCHES_KEY: Final = "batches"
# Environment variable that starts the GUI in its smoke mode: it closes itself once start-up answered (release builds).
SMOKE_TEST_VARIABLE: Final = "TRANSCRIBE_UI_SMOKE_TEST"
# Value of the smoke mode's variable that turns the mode on (any other value leaves the GUI as it is).
SMOKE_TEST_ON: Final = "1"
# How long the smoke mode waits for the start-up to answer before it fails, in milliseconds.
SMOKE_TEST_DEADLINE_MS: Final = 120_000
# Exit code of a smoke run in which a request failed, the start-up did not finish or the texts of Qt itself are missing.
SMOKE_TEST_FAILED_EXIT_CODE: Final = 1
# Prefix of the translation files of the texts Qt itself shows (standard buttons, context menus).
QT_TRANSLATION_PREFIX: Final = "qtbase_"
# Exit code of "Quit now".
QUIT_NOW_EXIT_CODE: Final = 0
# Package holding the window icon PNGs (package data, also in the one-file bundle).
ICON_PACKAGE: Final = "transcribe_ui.gui"
# Folder of the window icon PNGs inside that package.
ICON_FOLDER: Final = "icons"
# File name of an icon PNG; `{size}` is its width and height in pixels.
ICON_FILE_PATTERN: Final = "transcribe-ui-{size}.png"
# The pixel sizes of the bundled icon PNGs.
ICON_SIZES: Final = (16, 24, 32, 48, 64, 128, 256)

# Name of Qt's Windows platform plugin (`QGuiApplication.platformName()`); there an unknown scheme means high contrast.
WINDOWS_PLATFORM: Final = "windows"
# The light colour scheme.
LIGHT: Final[Scheme] = "light"
# The dark colour scheme.
DARK: Final[Scheme] = "dark"
# Accent colour when the platform reports none: the blue of the app icon.
FALLBACK_ACCENT: Final = "#1565C0"
# Share of the accent mixed into the window background (palette role Window), by scheme.
WINDOW_TINT: Final[Mapping[Scheme, float]] = MappingProxyType({LIGHT: 0.1, DARK: 0.1})
# Share of the accent mixed into the background of fields, lists and tab pages (palette role Base), by scheme.
BASE_TINT: Final[Mapping[Scheme, float]] = MappingProxyType({LIGHT: 0.03, DARK: 0.06})
# Share of the accent mixed into the selected item of the left navigation, by scheme.
SELECTED_TINT: Final[Mapping[Scheme, float]] = MappingProxyType({LIGHT: 0.22, DARK: 0.35})
# Least contrast of normal text on a tinted surface (WCAG 2.2 AAA, 7:1); a weaker tint is used when needed.
SURFACE_TEXT_CONTRAST: Final = 7.0
# Least contrast of placeholder and link text on a tinted surface (WCAG 2.2 AA, 4.5:1).
SECONDARY_TEXT_CONTRAST: Final = 4.5
# Share of its contrast on the surface without tint a text keeps on a tint when the platform shows it
# below its least contrast already (Qt's placeholder text is half-transparent: 4:1 on white).
PLATFORM_CONTRAST_SHARE: Final = 0.95
# Least contrast of the preferred text colour on a primary button (WCAG 2.2 AA, 4.5:1); else the better of black and white.
ACCENT_TEXT_CONTRAST: Final = 4.5
# Share of the accent mixed into a next-step (primary) button's face, by scheme: a soft accent, not a fill.
PRIMARY_TINT: Final[Mapping[Scheme, float]] = MappingProxyType({LIGHT: 0.2, DARK: 0.32})
# Accent share added to that face while the mouse is over the button.
PRIMARY_HOVER_EXTRA: Final = 0.08
# Accent share added to that face while the button is pressed.
PRIMARY_PRESSED_EXTRA: Final = 0.16
# Face of a destructive button (deleting what cannot be restored): the critical red of Windows.
DESTRUCTIVE_FACE: Final = "#C42B1C"
# Text of a destructive button: white (5.7:1 on that red, WCAG AA).
DESTRUCTIVE_TEXT: Final = "#FFFFFF"
# Qt styles that paint a push button's face natively, ignoring the palette's Button colour (the
# native macOS style): a destructive button keeps its native look there, white text would not read.
NATIVE_FACE_STYLES: Final = frozenset(("macos",))
# Step by which a tint is weakened until its text reads.
TINT_STEP: Final = 0.01
# Width of the accent mark of the selected navigation item, in pixels.
NAVIGATION_MARK_WIDTH: Final = 3.0
# Corner radius of that mark, in pixels.
NAVIGATION_MARK_RADIUS: Final = 1.5
# Gap between the item's edge and that mark, in pixels.
NAVIGATION_MARK_INSET: Final = 3.0
# Largest value of a colour channel.
CHANNEL_MAX: Final = 255
# Black.
BLACK: Final[Rgb] = (0, 0, 0)
# White.
WHITE: Final[Rgb] = (CHANNEL_MAX, CHANNEL_MAX, CHANNEL_MAX)
# WCAG 2.2 relative luminance: channels up to this value are linear, divided by `SRGB_LINEAR_SCALE` ...
SRGB_LINEAR_LIMIT: Final = 0.04045
# ... and others are `((value + SRGB_OFFSET) / SRGB_SCALE) ** SRGB_GAMMA`.
SRGB_LINEAR_SCALE: Final = 12.92
# Offset of the sRGB transfer function.
SRGB_OFFSET: Final = 0.055
# Scale of the sRGB transfer function.
SRGB_SCALE: Final = 1.055
# Exponent of the sRGB transfer function.
SRGB_GAMMA: Final = 2.4
# Weights of the linear red, green and blue channels in the relative luminance.
LUMINANCE_WEIGHTS: Final = (0.2126, 0.7152, 0.0722)
# Offset added to both luminances of a contrast ratio (WCAG 2.2: the flare of the display).
LUMINANCE_OFFSET: Final = 0.05
# White as a palette colour.
PALETTE_WHITE: Final = "#FFFFFF"
# Palette used when the platform cannot switch to the chosen scheme (a Linux desktop without a theme that can),
# by scheme: `QPalette.ColorRole` name -> colour; Windows' own colours (Qt's Windows theme and windows11 style).
FALLBACK_PALETTES: Final[Mapping[Scheme, RolePalette]] = MappingProxyType(
    {
        LIGHT: MappingProxyType(
            {
                "Window": "#F3F3F3",
                "WindowText": "#1B1B1B",
                "Base": PALETTE_WHITE,
                "AlternateBase": "#F6F6F6",
                "Text": "#1B1B1B",
                "PlaceholderText": "#606060",
                "Button": "#FBFBFB",
                "ButtonText": "#1B1B1B",
                "BrightText": PALETTE_WHITE,
                "ToolTipBase": "#F9F9F9",
                "ToolTipText": "#1B1B1B",
                "Light": PALETTE_WHITE,
                "Midlight": "#F0F0F0",
                "Mid": "#C8C8C8",
                "Dark": "#A0A0A0",
                "Shadow": "#000000",
                "Link": "#0050A0",
                "LinkVisited": "#5A2D91",
            },
        ),
        DARK: MappingProxyType(
            {
                "Window": "#1E1E1E",
                "WindowText": PALETTE_WHITE,
                "Base": "#2D2D2D",
                "AlternateBase": "#262626",
                "Text": PALETTE_WHITE,
                "PlaceholderText": "#9E9E9E",
                "Button": "#3C3C3C",
                "ButtonText": PALETTE_WHITE,
                "BrightText": PALETTE_WHITE,
                "ToolTipBase": "#3C3C3C",
                "ToolTipText": "#D4D4D4",
                "Light": "#787878",
                "Midlight": "#5A5A5A",
                "Mid": "#282828",
                "Dark": "#1E1E1E",
                "Shadow": "#000000",
                "Link": "#99CCFF",
                "LinkVisited": "#D0B0FF",
            },
        ),
    },
)
# Text colour of disabled widgets in the fallback palettes, by scheme.
FALLBACK_DISABLED_TEXT: Final[Mapping[Scheme, str]] = MappingProxyType({LIGHT: "#A0A0A0", DARK: "#787878"})
# Rows a table that fits its rows shows before it scrolls (`gui/tables.py` `fit_rows`).
TABLE_MAX_ROWS: Final = 8
# Widest a table column is sized to its contents, in average characters (wider text is elided; the user can widen it).
COLUMN_MAX_CHARS: Final = 32
# No columns: a table whose columns all elide their text at the right.
NO_COLUMNS: Final = frozenset[int]()
# Least width left to a table's stretched column before the others are narrowed, in average characters.
STRETCH_MIN_CHARS: Final = 16
# Rows a table's columns are looked at for buttons, tick boxes and icons, which are never narrowed.
FIT_SAMPLE_ROWS: Final = 100
# Most times one fit runs again because its own writes resized the viewport (a scroll bar came or went).
FIT_PASSES: Final = 3
# Size the main window opens at, in pixels; smaller on a smaller screen (`shell.opening_size`).
DEFAULT_WINDOW_SIZE: Final = (1200, 760)
# Least size of the main window, in pixels: pages scroll below it; fits 1280 by 720 with frame and taskbar.
MINIMUM_WINDOW_SIZE: Final = (800, 560)
# Room left for the window's frame and title bar when it opens on a small screen, in pixels.
WINDOW_FRAME_ROOM: Final = (16, 48)
