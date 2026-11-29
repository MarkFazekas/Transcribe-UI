"""Constants of the settings area: the settings page, accounts, cloud setup, about and the first start."""

import re
from collections.abc import Mapping
from types import MappingProxyType
from typing import Final, Literal

from transcribe_ui.api.classes import AppearanceSetting, LanguageSetting
from transcribe_ui.credentials.classes import CredentialName
from transcribe_ui.gui.constants import SECTION_ACCOUNTS, SECTION_CLOUD_SETUP
from transcribe_ui.placement.classes import PlacementStrategy
from transcribe_ui.runpod.classes import CloudObjectState

# Whether the stored settings are loaded: not yet, loaded, or the load failed (nothing to edit).
type LoadState = Literal["loading", "ready", "failed"]
# Whether the third-party licence notices are loaded: not asked for yet, loading, loaded, or the load failed.
type NoticesState = Literal["not_loaded", "loading", "loaded", "failed"]
# What the window's start-up notice asks for: accounts, the cloud setup, or a Retry of the cloud check.
type NoticeKind = Literal["accounts", "cloud_setup", "cloud_error"]
# A page of the first-start set-up wizard.
type WizardStep = Literal["accounts", "cloud_setup"]

# Settings section of the preferences (file types, ffmpeg, placement, appearance, language, languages).
SECTION_PREFERENCES: Final = "preferences"
# Settings section of the app's version, log folder and third-party licences.
SECTION_ABOUT: Final = "about"
# The settings page's sections (tabs) in order; `open_settings("")` opens the first.
SECTIONS: Final = (SECTION_PREFERENCES, SECTION_ACCOUNTS, SECTION_CLOUD_SETUP, SECTION_ABOUT)

# Choices of the language of the texts, in the order the settings page lists them.
LANGUAGE_CHOICES: Final[tuple[LanguageSetting, ...]] = ("system", "en", "hu")
# Choices of the appearance (colour scheme), in the order the settings page lists them.
APPEARANCE_CHOICES: Final[tuple[AppearanceSetting, ...]] = ("system", "light", "dark")
# Names of the fixed languages in their own language (never translated).
LANGUAGE_NATIVE_NAMES: Final[Mapping[LanguageSetting, str]] = MappingProxyType({"en": "English", "hu": "Magyar"})
# Placement strategies the defaults offer, in the order the settings page lists them.
PLACEMENT_STRATEGIES: Final[tuple[PlacementStrategy, ...]] = ("next_to_media", "mirror", "flat", "flat_with_folders")
# Largest number of folder names the settings page offers for `flat_with_folders`.
MAX_FOLDER_COUNT: Final = 99
# Column of the language list showing the language's name and its on/off box.
NAME_COLUMN: Final = 0
# Column of the language list showing the language's code.
CODE_COLUMN: Final = 1
# Column of the language list showing whether the language has word timing (alignment).
ALIGNMENT_COLUMN: Final = 2
# Number of columns of the language list.
LANGUAGE_COLUMNS: Final = 3
# Least height of the language list, in pixels (about ten rows).
LANGUAGE_TABLE_HEIGHT: Final = 300
# Default size of the third-party licences dialog, in pixels (width, height).
NOTICES_DIALOG_SIZE: Final = (760, 560)
# Column of the cloud setup's object list that takes the width the others leave (the object's name).
CLOUD_NAME_COLUMN: Final = 1
# Space QLineEdit keeps between its frame and its text on each side, in pixels (Qt's `horizontalMargin`).
LINE_EDIT_TEXT_MARGIN: Final = 2
# Space a field keeps for the text cursor and the clear button's gap after its widest text, in pixels.
LINE_EDIT_SLACK: Final = 8
# Pixel size the eye icon of a secret field is drawn at (Qt scales it to the field).
EYE_ICON_SIZE: Final = 64
# Line width of the eye icon, as a share of its size (the icon is drawn in the unit square).
EYE_ICON_STROKE: Final = 0.07
# The eye's outer corners (left, right) in the unit square.
EYE_CORNERS: Final = ((0.08, 0.5), (0.92, 0.5))
# Control points of the eye's upper and lower arcs in the unit square.
EYE_ARC_CONTROLS: Final = ((0.5, 0.12), (0.5, 0.88))
# Radius of the eye's pupil, as a share of the icon's size.
EYE_PUPIL_RADIUS: Final = 0.14
# The slash of the crossed-out eye (from, to) in the unit square.
EYE_SLASH: Final = ((0.15, 0.85), (0.85, 0.15))
# Colour of the eye icon: a grey with at least 3:1 on white and on a dark field (WCAG non-text contrast).
EYE_ICON_COLOUR: Final = "#7A7A7A"
# Separators between the extensions typed into one field (spaces, commas, semicolons).
EXTENSION_SEPARATORS: Final = re.compile(r"[\s,;]+")
# Separator the settings page shows the extensions with.
EXTENSION_JOIN: Final = " "

# Location prefix of a settings field in an `invalid_request` problem of `update_settings`.
SETTINGS_LOCATION: Final = ("update_settings", "settings")
# Location prefix of a credential field in an `invalid_request` problem of `store_credentials`.
CREDENTIALS_LOCATION: Final = ("store_credentials",)
# Location prefix of a credential field in an `invalid_request` problem of `check_credentials`.
CHECK_LOCATION: Final = ("check_credentials",)
# Field of a nested settings model whose problems are shown at its own fields (`placement.<field>`).
NESTED_FIELD: Final = "placement"
# Key of a problem of the whole document (no field), shown above the Save button.
FORM_FIELD: Final = ""
# The preferences fields that show how to fix them under the field (others: above the Save button).
ERROR_FIELDS: Final = (
    "enabled_languages",
    "video_extensions",
    "audio_extensions",
    "ffmpeg_path",
    "ffprobe_path",
    "output_folder",
    "folder_count",
    FORM_FIELD,
)

# Key of the activity panel entry of `setup_cloud` (one at a time).
SETUP_CLOUD_KEY: Final = "setup_cloud"
# Object states that open the first-start wizard and the notice (`duplicated` is left to the setup page).
SETUP_NEEDED_STATES: Final[frozenset[CloudObjectState]] = frozenset(("missing", "outdated"))
# The credential an installation may leave unset (R2-only role, architecture §3.9).
OPTIONAL_CREDENTIAL: Final[CredentialName] = "runpod_api_key"
# Channel key of the probe of a typed Runpod key before it is stored (a new probe replaces one in flight).
KEY_PROBE_KEY: Final = "typed_runpod_key"
# Bytes of the random salt the hashes of typed Runpod keys are made with (one salt per window).
KEY_HASH_SALT_BYTES: Final = 32

# Environment variable that makes a restarted one-file build unpack itself again (PyInstaller >= 6.10).
PYINSTALLER_RESET_VARIABLE: Final = "PYINSTALLER_RESET_ENVIRONMENT"
# Code the interpreter runs to restart the GUI from source (no `__main__` module needed).
RELAUNCH_SOURCE: Final = "from transcribe_ui.gui.main import run; run()"
