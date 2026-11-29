"""The question whether a typed read-only Runpod key was meant (architecture §3.6 "Read-only key")."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout, QWidget

from transcribe_ui.gui.dialogs import wrapped_label
from transcribe_ui.i18n.catalog import tr
from transcribe_ui.i18n.credential_texts import read_only_text


class ReadOnlyQuestion(QDialog):
    """Was a read-only Runpod key meant? What it allows and what not; Keep read-only key, or Enter another key."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Keep read-only key accepts; Enter another key (the default, also Esc) rejects."""
        super().__init__(parent)
        # Closed for good once answered: the next question is a new dialog.
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(tr("Read-only Runpod key"))
        layout = QVBoxLayout(self)
        layout.addWidget(wrapped_label(read_only_text(), self))
        buttons = QDialogButtonBox(self)
        self.keep_button = buttons.addButton(tr("Keep read-only key"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.other_button = buttons.addButton(tr("Enter another key"), QDialogButtonBox.ButtonRole.RejectRole)
        self._wire(buttons)
        layout.addWidget(buttons)

    def _wire(self, buttons: QDialogButtonBox) -> None:
        """Make Enter another key the default (with the focus) and connect the answers."""
        self.keep_button.setAutoDefault(False)
        self.other_button.setDefault(True)
        self.other_button.setFocus()
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
