"""The accounts section: a field per credential, where each is set, Save and Test (architecture §3.6).

Fields never show a stored value (none ever reaches the GUI): they start empty with an
example as placeholder and are cleared once what was typed is stored or discarded. The
endpoint, the bucket and the access key ID show what is typed; the secret access key and the
Runpod API key hide it, with an eye that shows it on request (hidden again once cleared).

A typed read-only Runpod key is asked about in a dialog (the view shown at the time opens it):
Keep read-only key, or Enter another key (the default), which empties the field and focuses it.
"""

from dataclasses import dataclass
from functools import partial

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from transcribe_ui.credentials.constants import CREDENTIAL_ORDER, R2_CREDENTIALS, SHOWN_CREDENTIALS
from transcribe_ui.gui.accent import PrimaryButton
from transcribe_ui.gui.dialogs import wrapped_label
from transcribe_ui.gui.settings.account_texts import (
    CheckRow,
    credential_label,
    credential_placeholders,
    keyring_note,
    r2_permission_note,
    runpod_optional_note,
)
from transcribe_ui.gui.settings.accounts import AccountRow, AccountsState, AccountsViewModel
from transcribe_ui.gui.settings.constants import FORM_FIELD, OPTIONAL_CREDENTIAL
from transcribe_ui.gui.settings.credential_widgets import PermissionsSection, RevealAction
from transcribe_ui.gui.settings.widgets import error_line, fit_texts, show_text
from transcribe_ui.i18n.catalog import tr
from transcribe_ui.i18n.credential_texts import read_only_text


@dataclass(frozen=True)
class CredentialField:
    """The widgets of one credential."""

    edit: QLineEdit
    source: QLabel
    error: QLabel
    # The eye of a hidden credential (None: shown as typed).
    reveal: RevealAction | None


# The widgets of each credential, by credential name.
type Fields = dict[str, CredentialField]


@dataclass(frozen=True)
class AccountControls:
    """The section's notes, buttons and results."""

    keyring_label: QLabel
    load_label: QLabel
    message_label: QLabel
    test_button: QPushButton
    save_button: QPushButton
    checks_label: QLabel


def _field(name: str, parent: QWidget) -> CredentialField:
    edit = QLineEdit(parent)
    # Hidden, with the eye that shows it (to check what was pasted, white space included).
    reveal = None if name in SHOWN_CREDENTIALS else RevealAction(edit)
    fit_texts(edit, credential_placeholders(name))
    return CredentialField(edit, wrapped_label("", parent), error_line(parent), reveal)


def _group(title: str, names: tuple[str, ...], fields: Fields, note: QWidget) -> QGroupBox:
    group = QGroupBox(title)
    rows = QFormLayout(group)
    for name in names:
        field = fields[name]
        rows.addRow(credential_label(name), field.edit)
        rows.addRow("", field.source)
        rows.addRow("", field.error)
    rows.addRow(note)
    return group


def _controls(parent: QWidget, *, primary_save: bool) -> AccountControls:
    save = tr("Save")
    return AccountControls(
        keyring_label=wrapped_label("", parent),
        load_label=wrapped_label("", parent),
        message_label=wrapped_label("", parent),
        test_button=QPushButton(tr("Test"), parent),
        save_button=PrimaryButton(save, parent) if primary_save else QPushButton(save, parent),
        checks_label=wrapped_label("", parent),
    )


def _buttons(controls: AccountControls) -> QHBoxLayout:
    row = QHBoxLayout()
    row.addWidget(controls.message_label, 1)
    row.addWidget(controls.test_button)
    row.addWidget(controls.save_button)
    return row


def _message_text(shown: AccountsState) -> str:
    """Return the message line; a problem of no field is said here, since no field is marked."""
    form_problem = shown.errors.get(FORM_FIELD, "")
    return f"{shown.message} {form_problem}".strip()


def _check_line(check: CheckRow) -> str:
    return f"{check.service}: {check.outcome_label}. {check.text}"


def _checks_text(shown: AccountsState) -> str:
    if shown.checking:
        return tr("Testing the accounts...")
    return "\n".join(map(_check_line, shown.checks))


def _paint_field(field: CredentialField, row: AccountRow, *, saving: bool) -> None:
    if not row.typed and field.edit.text():
        # Stored or discarded: what was typed is not kept in the field (a secret's eye hides it again).
        field.edit.clear()
    # Nothing is typed while a store is in flight.
    field.edit.setEnabled(not saving)
    field.edit.setPlaceholderText(row.placeholder)
    show_text(field.source, row.source)
    show_text(field.error, row.error)


class ReadOnlyQuestion(QDialog):
    """Was a read-only Runpod key meant? What it allows and what not; Keep read-only key, or Enter another key."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Keep read-only key accepts; Enter another key (the default, also Esc) rejects."""
        super().__init__(parent)
        self.setWindowTitle(tr("Read-only Runpod key"))
        layout = QVBoxLayout(self)
        layout.addWidget(wrapped_label(read_only_text(), self))
        buttons = QDialogButtonBox(self)
        self.keep_button = buttons.addButton(tr("Keep read-only key"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.other_button = buttons.addButton(tr("Enter another key"), QDialogButtonBox.ButtonRole.RejectRole)
        self.keep_button.setAutoDefault(False)
        self.other_button.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class AccountsView(QWidget):
    """The credentials, bound to an `AccountsViewModel`; also the wizard's first step."""

    def __init__(self, model: AccountsViewModel, parent: QWidget | None = None, *, primary_save: bool = True) -> None:
        """Build the fields and follow `model`; `primary_save`: Save is the page's primary button (not in the wizard)."""
        super().__init__(parent)
        self._model = model
        self.fields: Fields = {name: _field(name, self) for name in CREDENTIAL_ORDER}
        self.permissions = PermissionsSection(self)
        self.controls = _controls(self, primary_save=primary_save)
        self.question: ReadOnlyQuestion | None = None
        self._lay_out()
        for name, field in self.fields.items():
            field.edit.textEdited.connect(partial(model.type_value, name))
        self.controls.save_button.clicked.connect(self._save)
        self.controls.test_button.clicked.connect(model.test)
        model.subscribe(self._repaint)
        self._repaint()

    def _lay_out(self) -> None:
        controls = self.controls
        layout = QVBoxLayout(self)
        layout.addWidget(wrapped_label(runpod_optional_note(), self))
        layout.addWidget(controls.keyring_label)
        layout.addWidget(controls.load_label)
        r2_note = wrapped_label(r2_permission_note(), self)
        layout.addWidget(_group(tr("R2 storage (required)"), R2_CREDENTIALS, self.fields, r2_note))
        runpod = _group(tr("Runpod (optional)"), (OPTIONAL_CREDENTIAL,), self.fields, self.permissions)
        layout.addWidget(runpod)
        layout.addLayout(_buttons(controls))
        layout.addWidget(controls.checks_label)
        layout.addStretch()

    def _save(self) -> None:
        # Not connected to `save` itself: `clicked` would pass its flag as `on_stored`.
        self._model.save()

    def _repaint(self) -> None:
        shown = self._model.shown
        controls = self.controls
        keyring = "" if shown.status is None else keyring_note(shown.status.keyring)
        show_text(controls.keyring_label, keyring)
        show_text(controls.load_label, shown.load_error)
        for row in shown.rows():
            _paint_field(self.fields[row.name], row, saving=shown.busy)
        controls.message_label.setText(_message_text(shown))
        controls.save_button.setEnabled(shown.can_save)
        controls.test_button.setEnabled(not shown.checking)
        show_text(controls.checks_label, _checks_text(shown))
        if shown.read_only_question and self.question is None and self.isVisible():
            self._ask_read_only()

    def _ask_read_only(self) -> None:
        """Ask whether the typed read-only key was meant (window-modal; answered once)."""
        question = ReadOnlyQuestion(self)
        question.accepted.connect(self._model.key_check.keep)
        question.rejected.connect(self._enter_another_key)
        question.finished.connect(self._question_closed)
        self.question = question
        question.open()

    def _enter_another_key(self) -> None:
        self._model.key_check.enter_another()
        self.fields[OPTIONAL_CREDENTIAL].edit.setFocus()

    def _question_closed(self) -> None:
        self.question = None
