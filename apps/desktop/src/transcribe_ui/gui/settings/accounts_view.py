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
from typing import override

from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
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
from transcribe_ui.gui.settings.key_question import ReadOnlyQuestion
from transcribe_ui.gui.settings.widgets import error_line, fit_texts, show_text
from transcribe_ui.i18n.catalog import tr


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


def _fill_group(group: QGroupBox, names: tuple[str, ...], fields: Fields, note: QWidget) -> None:
    """Move the fields of `names` and the note below them into `group`."""
    rows = QFormLayout(group)
    for name in names:
        field = fields[name]
        rows.addRow(credential_label(name), field.edit)
        rows.addRow("", field.source)
        rows.addRow("", field.error)
    rows.addRow(note)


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


class AccountsView(QWidget):
    """The credentials, bound to an `AccountsViewModel`; also the wizard's first step."""

    def __init__(self, model: AccountsViewModel, parent: QWidget | None = None, *, primary_save: bool = True) -> None:
        """Build the fields and follow `model`; `primary_save`: Save is the page's primary button (not in the wizard)."""
        super().__init__(parent)
        self._model = model
        self.fields: Fields = {name: _field(name, self) for name in CREDENTIAL_ORDER}
        self.permissions = PermissionsSection(self)
        # Made (their fields moved into them) before the buttons: Tab reaches the fields first.
        self._groups = self._make_groups()
        self.controls = _controls(self, primary_save=primary_save)
        self.question: ReadOnlyQuestion | None = None
        self._lay_out()
        for name, field in self.fields.items():
            field.edit.textEdited.connect(partial(model.type_value, name))
        self.controls.save_button.clicked.connect(self._save)
        self.controls.test_button.clicked.connect(model.test)
        model.subscribe(self._repaint)
        self._repaint()

    @override
    def showEvent(self, event: QShowEvent) -> None:
        """Ask a question that arrived while the section was hidden."""
        super().showEvent(event)
        if self._model.shown.read_only_question and self.question is None:
            self._ask_read_only()

    def _make_groups(self) -> tuple[QGroupBox, QGroupBox]:
        """Return the R2 group and the Runpod group, their fields and notes in them."""
        r2 = QGroupBox(tr("R2 storage (required)"), self)
        _fill_group(r2, R2_CREDENTIALS, self.fields, wrapped_label(r2_permission_note(), self))
        runpod = QGroupBox(tr("Runpod (optional)"), self)
        _fill_group(runpod, (OPTIONAL_CREDENTIAL,), self.fields, self.permissions)
        return r2, runpod

    def _lay_out(self) -> None:
        controls = self.controls
        layout = QVBoxLayout(self)
        layout.addWidget(wrapped_label(runpod_optional_note(), self))
        layout.addWidget(controls.keyring_label)
        layout.addWidget(controls.load_label)
        for group in self._groups:
            layout.addWidget(group)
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
        controls.test_button.setEnabled(not (shown.checking or shown.probing_key))
        show_text(controls.checks_label, _checks_text(shown))
        if shown.read_only_question and self.question is None and self.isVisible():
            self._ask_read_only()
        elif not shown.read_only_question and self.question is not None:
            self._close_question()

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

    def _close_question(self) -> None:
        """Close a question the view-model no longer asks (the key changed or was discarded), answering nothing."""
        question = self.question
        self.question = None
        if question is not None:
            # Its accept or reject would answer the question; it is deleted on close.
            question.blockSignals(True)  # noqa: FBT003 -- Qt's API takes the flag positionally.
            question.close()
