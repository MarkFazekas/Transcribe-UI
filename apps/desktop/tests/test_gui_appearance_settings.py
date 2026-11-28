"""Settings → General and the set-up wizard after M8.7 (plan m8): the appearance choice, the order, the field widths.

Also the GUI's start in the stored appearance (offscreen: the fallback palette of the scheme).
"""

from contextlib import closing
from functools import partial
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QComboBox, QGroupBox
from pytestqt.qtbot import QtBot

from support.appearance import painted
from support.fakes import seeded_ports
from support.gui_settings import Heard, Recorded
from transcribe_contracts.constants import WHISPER_LANGUAGES
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.classes import AppearanceSetting
from transcribe_ui.gui.app import run_gui
from transcribe_ui.gui.appearance import active
from transcribe_ui.gui.constants import DARK, FALLBACK_PALETTES
from transcribe_ui.gui.settings.account_texts import credential_placeholders
from transcribe_ui.gui.settings.accounts import AccountsViewModel
from transcribe_ui.gui.settings.accounts_view import AccountsView
from transcribe_ui.gui.settings.hooks import AreaHooks
from transcribe_ui.gui.settings.preferences_view import PreferencesView
from transcribe_ui.gui.settings.viewmodel import PreferencesViewModel
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.i18n.catalog import activate
from transcribe_ui.i18n.constants import DEFAULT_LANGUAGE as ENGLISH
from transcribe_ui.i18n.constants import HUNGARIAN
from transcribe_ui.i18n.language_names import language_name, language_names
from transcribe_ui.state.settings import default_settings

SYSTEM: AppearanceSetting = "system"
WINDOW = QPalette.ColorRole.Window
# The groups of Settings → General, top to bottom (the transcription languages last).
PREFERENCE_GROUPS = ("File types", "ffmpeg", "Download defaults", "Appearance", "Language of the app", "Languages")


def _window_colour() -> QColor:
    return active(QApplication.palette(), WINDOW)


def _preferences(qtbot: QtBot, backend: Backend, heard: Heard) -> PreferencesView:
    model = PreferencesViewModel(Recorded(backend), heard.hooks())
    view = PreferencesView(model)
    qtbot.addWidget(view)
    model.load()
    return view


def test_transcription_languages_come_last(qtbot: QtBot, tmp_path: Path) -> None:
    """Settings → General: the appearance before the language of the app, the transcription languages last."""
    with closing(Backend(seeded_ports(tmp_path))) as backend:
        view = _preferences(qtbot, backend, Heard())
        inner = view.scroll_area.widget()
        assert inner is not None
        groups = [group.title() for group in inner.findChildren(QGroupBox)]
    assert tuple(groups) == PREFERENCE_GROUPS


def test_the_chosen_appearance_is_saved_and_applied(qtbot: QtBot, tmp_path: Path) -> None:
    """Choosing Dark without the tint and saving stores both and applies them at once (no restart question)."""
    heard = Heard()
    with closing(Backend(seeded_ports(tmp_path))) as backend:
        view = _preferences(qtbot, backend, heard)
        box: QComboBox = view.fields.appearance
        box.setCurrentIndex(box.findData(DARK))
        view.fields.tinted.setChecked(False)
        view.controls.save_button.click()
        assert backend.appearance_choice() == painted(DARK, tinted=False)
    assert (heard.appearances, heard.language_changes) == ([painted(SYSTEM), painted(DARK, tinted=False)], 0)


def test_credential_fields_fit_their_placeholders(qtbot: QtBot, tmp_path: Path) -> None:
    """Every credential field is wider than its widest placeholder (the wizard opens at its size hint)."""
    with closing(Backend(seeded_ports(tmp_path))) as backend:
        view = AccountsView(AccountsViewModel(Recorded(backend), AreaHooks()))
        qtbot.addWidget(view)
        for name, field in view.fields.items():
            edit = field.edit
            widest = max(edit.fontMetrics().horizontalAdvance(text) for text in credential_placeholders(name))
            assert edit.minimumWidth() > widest


def _record_window(shown: list[QColor], window: MainWindow) -> None:
    shown.append(active(window.palette(), WINDOW))
    QTimer.singleShot(0, partial(QApplication.exit, 0))


def test_the_gui_starts_in_the_stored_appearance(qtbot: QtBot, tmp_path: Path) -> None:
    """`run_gui` applies the stored appearance before the window shows, and gives the palette back after."""
    assert qtbot is not None
    ports = seeded_ports(tmp_path)
    platform = _window_colour()
    ports.state.settings.save(default_settings().model_copy(update={"appearance": DARK, "tinted_backgrounds": False}))
    shown: list[QColor] = []
    code = run_gui(lambda: Backend(ports), on_window=partial(_record_window, shown))
    # Offscreen, dark is the fallback palette; without the tint, its window is exactly that palette's.
    assert (code, [window.name() for window in shown]) == (0, [FALLBACK_PALETTES[DARK]["Window"].lower()])
    assert _window_colour() == platform


def test_language_names_follow_the_texts() -> None:
    """Every Whisper language has a name; Hungarian texts name them in Hungarian ("Magyar", not "Hungarian")."""
    assert language_name(HUNGARIAN, HUNGARIAN) == "Hungarian"
    activate(HUNGARIAN)
    names = language_names()
    activate(ENGLISH)
    assert set(names) == set(WHISPER_LANGUAGES)
    assert (names[HUNGARIAN], names[ENGLISH]) == ("Magyar", "Angol")
