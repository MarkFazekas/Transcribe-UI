"""The jobs list: "Show hidden jobs", the jobs table, Open, Hide and Show (architecture §3.1 "GUI").

Binds the widgets to `JobsListModel` and decides nothing: rows and buttons are display data.
"""

from functools import partial

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from transcribe_ui.gui.jobs.constants import CELL_SEPARATOR, NOTES_COLUMN
from transcribe_ui.gui.jobs.display import JobButton, JobRow
from transcribe_ui.gui.jobs.viewmodel import JobsListModel
from transcribe_ui.gui.jobs.widgets import ButtonRow, ErrorBanner
from transcribe_ui.gui.tables import fill_table, row_table, size_columns
from transcribe_ui.i18n.catalog import tr


def _list_columns() -> list[str]:
    return [
        tr("Created"),
        tr("Name"),
        tr("Job"),
        tr("Step"),
        tr("Status"),
        tr("Files"),
        tr("Transcriptions"),
        tr("Languages"),
        tr("Notes"),
    ]


def _list_cells(row: JobRow) -> list[str]:
    return [
        row.created,
        row.name,
        row.batch_id,
        row.stage_text,
        row.status,
        row.files,
        row.transcriptions,
        row.languages,
        CELL_SEPARATOR.join(row.labels),
    ]


class JobsListView(QWidget):
    """The jobs list: "Show hidden jobs", the table (a double click opens a job), Open, Hide and Show."""

    def __init__(self, model: JobsListModel, parent: QWidget | None = None) -> None:
        """Bind to `model`."""
        super().__init__(parent)
        self.model = model
        layout = QVBoxLayout(self)
        self.show_hidden = self._hidden_box()
        layout.addWidget(self.show_hidden)
        self.banner = ErrorBanner(model.reload, self)
        layout.addWidget(self.banner)
        self.table = row_table(_list_columns(), self, stretch=NOTES_COLUMN)
        # A double click first selects its row, so it opens the selected job.
        self.table.cellDoubleClicked.connect(self._open_selected)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self.table, 1)
        buttons = self._actions(layout)
        self.open_button = buttons[0]
        self.button_row = buttons[1]
        # The rows the table shows, and the selected job, kept by id across reloads.
        self._rows: tuple[JobRow, ...] = ()
        self._selected: str | None = None
        model.subscribe(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        """Show the model's rows and error; the selected job stays selected (by id) while it is listed."""
        self.banner.show_error(self.model.error)
        rows = self.model.rows
        if rows != self._rows:
            self._rows = rows
            batch_ids = [row.batch_id for row in rows]
            if self._selected not in batch_ids:
                self._selected = None
            with QSignalBlocker(self.table):
                fill_table(self.table, [_list_cells(row) for row in rows])
                self.table.clearSelection()
                if self._selected is not None:
                    self.table.selectRow(batch_ids.index(self._selected))
            size_columns(self.table)
        self._show_buttons()

    def selected(self) -> str | None:
        """Return the selected job's id, or None."""
        return self._selected

    def _hidden_box(self) -> QCheckBox:
        box = QCheckBox(tr("Show hidden jobs"), self)
        box.toggled.connect(self._toggle_hidden)
        return box

    def _actions(self, layout: QVBoxLayout) -> tuple[QPushButton, ButtonRow]:
        actions = QHBoxLayout()
        open_button = QPushButton(tr("Open"), self)
        open_button.clicked.connect(self._open_selected)
        actions.addWidget(open_button)
        button_row = ButtonRow(self)
        actions.addWidget(button_row)
        actions.addStretch()
        layout.addLayout(actions)
        return open_button, button_row

    def _toggle_hidden(self, shown: bool) -> None:  # noqa: FBT001 -- a Qt slot gets the state positionally
        self.model.include_hidden(shown=shown)

    def _selection_changed(self) -> None:
        row = self.table.currentRow()
        shown = 0 <= row < len(self._rows)
        chosen = bool(self.table.selectedItems()) and shown
        self._selected = self._rows[row].batch_id if chosen else None
        self._show_buttons()

    def _open_selected(self) -> None:
        batch_id = self.selected()
        if batch_id is not None:
            self.model.open_job(batch_id)

    def _show_buttons(self) -> None:
        batch_id = self.selected()
        self.open_button.setEnabled(batch_id is not None)
        buttons = () if batch_id is None else self.model.buttons(batch_id)
        self.button_row.show_buttons(batch_id, buttons, partial(self._press, batch_id))

    def _press(self, batch_id: str | None, button: JobButton) -> None:
        if batch_id is not None:
            self.model.press(batch_id, button.key)
