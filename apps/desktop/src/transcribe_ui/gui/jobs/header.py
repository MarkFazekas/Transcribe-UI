"""The header of the job page: the job's name with Rename, its id, status, counts and labels (M8.13)."""

from collections.abc import Callable
from functools import partial

from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from transcribe_ui.batches.responses import BatchDetail
from transcribe_ui.gui.dialogs import wrapped_label
from transcribe_ui.gui.jobs.commands import rename_request
from transcribe_ui.gui.jobs.constants import CELL_SEPARATOR
from transcribe_ui.gui.jobs.display import JobRow, advice_summary
from transcribe_ui.i18n.catalog import tr

# Called with the job's id, the typed name (empty: its default name back) and what to do once it is stored.
type OnRename = Callable[[str, str, Callable[[], object]], object]


class NameLine(QWidget):
    """The job's name in a field, with Rename.

    The field shows the job's name (the user's, or its default); Rename (or Enter) sends the
    typed name while it differs from the shown one and makes a request (`rename_request`); an
    empty name gives the job its default name back. A reload keeps a name being typed (the field
    modified since it was shown, until the backend stored that name; one typed while it was sent
    stays); another job, or the same one opened again from the list, starts afresh.
    """

    def __init__(self, on_rename: OnRename, parent: QWidget | None = None) -> None:
        """Start empty and disabled; Rename calls `on_rename` with the job's id and the typed name."""
        super().__init__(parent)
        self._on_rename = on_rename
        # The job's name as last shown, and its id ("" before a job is loaded).
        self._shown_name = ""
        self._batch_id = ""
        self.field = self._name_field()
        self.rename_button = QPushButton(tr("Rename"), self)
        self.rename_button.clicked.connect(self._rename)
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(self.field, 1)
        line.addWidget(self.rename_button)
        self._edited()

    def show_name(self, name: str, batch_id: str) -> None:
        """Show the job's name, unless the user is typing another name for the same job (the field is modified)."""
        if batch_id != self._batch_id or not self.field.isModified():
            self.field.setText(name)
        self._shown_name = name
        self._batch_id = batch_id
        self._edited()

    def loading(self, batch_id: str) -> None:
        """A job loads: start afresh if it is another one than the line shows (nothing typed is kept)."""
        if batch_id != self._batch_id:
            self.leave()
            self._batch_id = batch_id
            self._edited()

    def leave(self) -> None:
        """The page left its job (back to the list): forget the job and anything typed for it."""
        self.field.setText("")
        self._shown_name = ""
        self._batch_id = ""
        self._edited()

    def _name_field(self) -> QLineEdit:
        # No length limit of its own (Qt counts UTF-16 units): the request's check disables Rename.
        field = QLineEdit(self)
        field.setPlaceholderText(tr("The job's name (empty: the date and the folder's name)"))
        field.setAccessibleName(tr("Name of the job"))
        field.textChanged.connect(self._edited)
        field.returnPressed.connect(self._rename)
        return field

    def _edited(self, *_text: object) -> None:
        typed = self.field.text()
        # Edited by the user (an untouched name is never sent back) and different from the shown one.
        edited = bool(self._batch_id) and self.field.isModified()
        changed = edited and typed.strip() != self._shown_name
        request = rename_request(self._batch_id, typed) if changed else None
        self.rename_button.setEnabled(request is not None)

    def _rename(self) -> None:
        if self.rename_button.isEnabled():
            typed = self.field.text()
            stored = partial(self._stored, self._batch_id, typed)
            self._on_rename(self._batch_id, typed, stored)

    def _stored(self, batch_id: str, sent: str) -> None:
        # Stored: the reload that follows shows the stored name (trimmed, or the default for an empty
        # one), unless the line shows another job by now, or another name was typed meanwhile (what
        # is typed stays).
        if batch_id == self._batch_id and self.field.text() == sent:
            self.field.setModified(False)


class JobHeaderView(QWidget):
    """The job's name with Rename, its id and creation time, its status and counts, its labels, and the careful advice."""

    def __init__(self, on_rename: OnRename, parent: QWidget) -> None:
        """Start empty; Rename calls `on_rename` with the job's id and the typed name."""
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.name = NameLine(on_rename, self)
        layout.addWidget(self.name)
        self.title = QLabel(self)
        layout.addWidget(self.title)
        self.summary = wrapped_label("", self)
        layout.addWidget(self.summary)
        self.labels = wrapped_label("", self)
        layout.addWidget(self.labels)
        # The note on the transcriptions careful mode may help (hidden without one).
        self.advice = wrapped_label("", self)
        self.advice.hide()
        layout.addWidget(self.advice)

    def show_advice(self, detail: BatchDetail | None) -> None:
        """Show the note on the transcriptions careful mode may help (hidden without one)."""
        advice = advice_summary(detail)
        self.advice.setText(advice)
        self.advice.setVisible(bool(advice))

    def show_job(self, header: JobRow | None, batch_id: str | None) -> None:
        """Show a loaded job, or only the id of one still loading."""
        if header is None:
            self.title.setText(batch_id or "")
            self.summary.setText("")
            self.labels.setText("")
            self.name.loading(batch_id or "")
            return
        self.name.show_name(header.name, header.batch_id)
        title = tr("Job {batch_id}, created {created}")
        named = {"batch_id": header.batch_id, "created": header.created}
        self.title.setText(title.format_map(named))
        summary = tr("Status: {status}. Files: {files}. Transcriptions: {transcriptions}. Languages: {languages}.")
        fields = {
            "status": header.status,
            "files": header.files,
            "transcriptions": header.transcriptions,
            "languages": header.languages,
        }
        self.summary.setText(summary.format_map(fields))
        self.labels.setText(CELL_SEPARATOR.join(header.labels))
