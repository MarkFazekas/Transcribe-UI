"""The set-up wizard's size: no wrapped line is squeezed at any allowed size (pytest-qt, offscreen; plan m8 M8.8).

Found while taking the README's screenshots: the wizard opened at Qt's minimum (481x553 offscreen)
instead of its size hint (481x604), and there the R2 permission line was drawn over "Not set".
Qt's minimum of a window ignores that a wrapped line needs more height when narrower.
"""

from contextlib import closing
from pathlib import Path

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel
from pytestqt.qtbot import QtBot

from support.fakes import seeded_ports
from support.flow_window import started, wait
from support.selection_window import settled_and_closed, settled_window
from transcribe_ui.api.backend import Backend
from transcribe_ui.credentials.constants import R2_CREDENTIALS
from transcribe_ui.gui.settings.accounts_view import AccountsView
from transcribe_ui.gui.settings.wizard import SetupWizard

# Widths the wizard is tried at, as multiples of its minimum width.
WIDTHS = (1.0, 1.25, 2.0)


def _squeezed(wizard: SetupWizard) -> list[str]:
    """Return the shown wrapped texts that get less height than they need at their width."""
    texts = []
    for label in wizard.findChildren(QLabel):
        shown = label.isVisibleTo(wizard) and label.wordWrap() and label.text()
        if shown and label.heightForWidth(label.width()) > label.height():
            texts.append(label.text())
    return texts


def _squeezed_at_minimum_heights(wizard: SetupWizard) -> list[list[str]]:
    """Return the squeezed texts at each width, with the wizard as low as it may be."""
    found = []
    for share in WIDTHS:
        wizard.resize(round(wizard.minimumWidth() * share), 0)
        QApplication.processEvents()
        QApplication.processEvents()
        found.append(_squeezed(wizard))
    return found


def _refused_endpoint(wizard: SetupWizard) -> None:
    """Type an endpoint the validator refuses and press Test: the field's hint and the message line show."""
    accounts = wizard.pages.widget(0)
    assert isinstance(accounts, AccountsView)
    QTest.keyClicks(accounts.fields[R2_CREDENTIALS[0]].edit, "not an address")
    accounts.controls.test_button.click()
    QApplication.processEvents()
    texts = [label.text() for label in wizard.findChildren(QLabel) if label.isVisibleTo(wizard)]
    assert "Fix the marked fields, then test again." in texts


def test_no_line_is_squeezed_at_any_size(qtbot: QtBot, tmp_path: Path) -> None:
    """The wizard opens at its size hint at least; at its minimum height no wrapped line overlaps another."""
    ports = seeded_ports(tmp_path / "fresh")
    with closing(ports.state):
        window = settled_window(qtbot, Backend(ports), tmp_path / "log")
        started(qtbot, window)
        wizard = window.findChild(SetupWizard)
        assert isinstance(wizard, SetupWizard)
        wait(qtbot, wizard.isVisible)
        QApplication.processEvents()
        assert wizard.height() >= wizard.sizeHint().height()
        assert _squeezed_at_minimum_heights(wizard) == [[], [], []]
        _refused_endpoint(wizard)
        assert _squeezed_at_minimum_heights(wizard) == [[], [], []]
        wizard.show_step("cloud_setup")
        assert _squeezed_at_minimum_heights(wizard) == [[], [], []]
        wizard.reject()
        settled_and_closed(qtbot, window)
