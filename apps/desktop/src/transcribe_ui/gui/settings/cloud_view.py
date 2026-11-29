"""The cloud setup section: the Runpod objects' state, Check, Set up / Update and Delete backup volume (§3.7).

Delete backup volume is on the settings page only (not in the first-start wizard); its question
is a dialog with a red Delete button and Cancel as the default. With a read-only Runpod key, Set
up and the delete are disabled and one line says why (watch-only mode, architecture §3.6).
"""

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from transcribe_ui.gui.accent import PrimaryButton
from transcribe_ui.gui.dialogs import DestructiveConfirmation, wrapped_label
from transcribe_ui.gui.feedback import ConfirmationView, ErrorView
from transcribe_ui.gui.settings.cloud_setup import CloudObjectRow, CloudSetupViewModel
from transcribe_ui.gui.settings.constants import CLOUD_COLUMNS
from transcribe_ui.gui.settings.widgets import show_text
from transcribe_ui.i18n.catalog import tr
from transcribe_ui.i18n.credential_texts import write_permission_hint

# Shows an error in the generic error dialog.
type ShowError = Callable[[ErrorView], object]


@dataclass(frozen=True)
class CloudControls:
    """The section's state lines, table and buttons."""

    key_label: QLabel
    # Why Set up and the delete are disabled with a read-only key.
    read_only_label: QLabel
    state_label: QLabel
    table: QTableWidget
    error_label: QLabel
    details_button: QPushButton
    check_button: QPushButton
    setup_button: QPushButton
    delete_button: QPushButton


def _table(parent: QWidget) -> QTableWidget:
    table = QTableWidget(0, CLOUD_COLUMNS, parent)
    headers = [tr("Object"), tr("Name"), tr("State")]
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.horizontalHeader().setStretchLastSection(True)
    return table


def _key_note() -> str:
    return tr(
        "The cloud setup needs the Runpod API key (Settings, Accounts). Without it, this computer uploads and "
        "downloads, and another computer that has the key starts the transcription.",
    )


def _controls(parent: QWidget) -> CloudControls:
    return CloudControls(
        key_label=wrapped_label(_key_note(), parent),
        read_only_label=wrapped_label(write_permission_hint(), parent),
        state_label=wrapped_label("", parent),
        table=_table(parent),
        error_label=wrapped_label("", parent),
        details_button=QPushButton(tr("Details"), parent),
        check_button=QPushButton(tr("Check"), parent),
        setup_button=PrimaryButton(tr("Set up"), parent),
        delete_button=QPushButton(tr("Delete backup volume..."), parent),
    )


def _buttons(controls: CloudControls) -> QHBoxLayout:
    row = QHBoxLayout()
    row.addWidget(controls.details_button)
    row.addWidget(controls.delete_button)
    row.addStretch()
    row.addWidget(controls.check_button)
    row.addWidget(controls.setup_button)
    return row


def _fill(table: QTableWidget, rows: tuple[CloudObjectRow, ...]) -> None:
    table.setRowCount(len(rows))
    for row_index, row in enumerate(rows):
        for column, text in enumerate((row.kind, row.name, row.state)):
            table.setItem(row_index, column, QTableWidgetItem(text))
    table.resizeColumnsToContents()


def _error(model: CloudSetupViewModel) -> ErrorView | None:
    """Return the error shown: of the last check or setup, else of the last delete."""
    return model.error or model.volume.error


def _state_text(model: CloudSetupViewModel) -> str:
    status = model.status
    if model.checking:
        return tr("Checking the cloud setup...")
    if model.message:
        return model.message
    if status is None:
        return ""
    if status.ready:
        return tr("The cloud setup is ready.")
    return tr("The cloud setup is incomplete or outdated; run Set up.")


def _setup_label(model: CloudSetupViewModel) -> str:
    """Return "Set up" before the objects exist, "Update" once they all do."""
    status = model.status
    states = [] if status is None else [found.state for found in status.cloud_objects]
    if status is None or "missing" in states:
        return tr("Set up")
    return tr("Update")


class CloudSetupView(QWidget):
    """The cloud setup, bound to a `CloudSetupViewModel`; also the wizard's second step."""

    def __init__(
        self,
        model: CloudSetupViewModel,
        show_error: ShowError,
        parent: QWidget | None = None,
        *,
        volume_delete: bool = False,
    ) -> None:
        """Build the section and follow `model`; Details shows the error through `show_error`.

        `volume_delete`: offer Delete backup volume (the settings page; the wizard does not).
        """
        super().__init__(parent)
        self._model = model
        self._show_error = show_error
        self._volume_delete = volume_delete
        self._rows: tuple[CloudObjectRow, ...] = ()
        self.controls = _controls(self)
        self.delete_dialog: DestructiveConfirmation | None = None
        self._lay_out()
        self.controls.check_button.clicked.connect(self._check)
        self.controls.setup_button.clicked.connect(model.set_up)
        self.controls.details_button.clicked.connect(self._details)
        self.controls.delete_button.clicked.connect(self._delete)
        if volume_delete:
            model.volume.ask = self._ask_delete
        model.subscribe(self._repaint)
        self._repaint()

    def _lay_out(self) -> None:
        controls = self.controls
        layout = QVBoxLayout(self)
        intro = tr(
            "The cloud setup creates the Runpod objects the transcription needs: a volume for result backups, "
            "the R2 secrets and the worker template. Run it again after the R2 values change.",
        )
        layout.addWidget(wrapped_label(intro, self))
        layout.addWidget(controls.key_label)
        layout.addWidget(controls.read_only_label)
        layout.addWidget(controls.state_label)
        layout.addWidget(controls.table, 1)
        layout.addWidget(controls.error_label)
        layout.addStretch()
        layout.addLayout(_buttons(controls))

    def _check(self) -> None:
        self._model.check()

    def _details(self) -> None:
        error = _error(self._model)
        if error is not None:
            self._show_error(error)

    def _delete(self) -> None:
        self._model.volume.start()

    def _ask_delete(self, question: ConfirmationView, on_confirm: Callable[[], None]) -> None:
        """Show the question of the delete: Cancel is the default, the red Delete confirms."""
        dialog = DestructiveConfirmation(question, tr("Delete"), self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.accepted.connect(on_confirm)
        dialog.finished.connect(self._delete_closed)
        self.delete_dialog = dialog
        dialog.open()

    def _delete_closed(self) -> None:
        self.delete_dialog = None

    def _repaint(self) -> None:
        model = self._model
        controls = self.controls
        rows = model.rows()
        if rows != self._rows:
            self._rows = rows
            _fill(controls.table, rows)
        controls.key_label.setVisible(not model.key_set)
        controls.table.setVisible(bool(rows))
        # A delete under way says so first.
        show_text(controls.state_label, model.volume.message or _state_text(model))
        error = _error(model)
        show_text(controls.error_label, "" if error is None else error.message)
        controls.details_button.setVisible(error is not None)
        self._repaint_buttons()

    def _repaint_buttons(self) -> None:
        """Enable the buttons: all wait while something runs; Set up and the delete need a writing key."""
        model = self._model
        controls = self.controls
        read_only = model.key_set and model.access.read_only
        controls.read_only_label.setVisible(read_only)
        busy = model.checking or model.running or model.volume.deleting
        idle = model.key_set and not busy
        controls.check_button.setEnabled(idle)
        controls.setup_button.setText(_setup_label(model))
        controls.delete_button.setVisible(self._volume_delete)
        hint = write_permission_hint() if read_only else ""
        for button in (controls.setup_button, controls.delete_button):
            button.setEnabled(idle and not read_only)
            button.setToolTip(hint)
