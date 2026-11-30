"""Steps 1, 4 and 5 of a job: its files, its transcriptions, its results (plan m8 §M8.14).

One table of the job's transcriptions (a row per file and language), with the columns each step
needs: step 1 the files and their state, step 4 the transcriptions' status, step 5 the results
with the Retry tick boxes. The action row (`gui/action_bar.py`) has the flow's Back and primary,
and the buttons of the job's allowed actions that belong to the step (`STEP_BUTTONS`), the
destructive ones apart. It decides nothing: rows, labels and buttons are display data.
"""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QTableWidgetItem, QVBoxLayout, QWidget

from transcribe_ui.gui.action_bar import ActionBar, BarButton
from transcribe_ui.gui.jobs.constants import (
    DESTRUCTIVE_BUTTONS,
    FILE_COLUMN,
    HIDDEN_COLUMNS,
    PATH_COLUMN,
    RETRY_COLUMN,
    STEP_BUTTONS,
)
from transcribe_ui.gui.jobs.display import JobButton, TranscriptionRow
from transcribe_ui.gui.jobs.viewmodel import JobPageModel
from transcribe_ui.gui.steps.constants import FIRST_STEP, StepKey
from transcribe_ui.gui.steps.flow import StepActions
from transcribe_ui.gui.tables import fill_table, row_table, size_columns
from transcribe_ui.i18n.catalog import tr

# A job's buttons, in order.
type JobButtons = tuple[JobButton, ...]


def _page_columns() -> list[str]:
    return [
        tr("Retry"),
        tr("File"),
        tr("Language"),
        tr("Kind"),
        tr("Status"),
        tr("Reason"),
        tr("File status"),
        tr("Problem"),
        tr("Path"),
    ]


def _transcription_cells(row: TranscriptionRow) -> list[str]:
    return [
        "",
        row.file_name,
        row.language,
        row.kind,
        row.status,
        row.reason,
        row.file_status,
        row.problem,
        row.path,
    ]


def _bar_button(button: JobButton) -> BarButton:
    return BarButton(button.key, button.label, enabled=button.enabled)


def step_buttons(buttons: JobButtons, step: StepKey, primary: str | None) -> JobButtons:
    """Return the job's buttons the step shows, without the one its primary already is."""
    wanted = STEP_BUTTONS.get(step, frozenset()) - {primary}
    return tuple(button for button in buttons if button.key in wanted)


class JobDetailsView(QWidget):
    """The job's transcriptions (the step's columns, Retry tick boxes on step 5) and the step's action row."""

    def __init__(self, model: JobPageModel, parent: QWidget | None = None) -> None:
        """Bind to `model`; the job page sets the step (`show_step`) and the flow's Back and primary."""
        super().__init__(parent)
        self.model = model
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.table = row_table(
            _page_columns(),
            self,
            stretch=PATH_COLUMN,
            middle=frozenset((FILE_COLUMN, PATH_COLUMN)),
        )
        self.table.itemChanged.connect(self._tick_changed)
        layout.addWidget(self.table, 1)
        self.action_bar = ActionBar(self)
        layout.addWidget(self.action_bar)
        self.step: StepKey = FIRST_STEP
        self._actions = StepActions()
        # The rows the table shows: a tick changes no row, so the table is not rebuilt under the click.
        self._shown: tuple[TranscriptionRow, ...] | None = None
        model.subscribe(self.refresh)

    def show_step(self, step: StepKey, actions: StepActions) -> None:
        """Show the step `step` with the flow's Back and primary."""
        self.step = step
        self._actions = actions
        for column in range(self.table.columnCount()):
            hidden = HIDDEN_COLUMNS.get(step, frozenset())
            self.table.setColumnHidden(column, column in hidden)
        self.refresh()

    def refresh(self) -> None:
        """Show the model's transcriptions and the step's buttons."""
        model = self.model
        if model.rows != self._shown:
            self._shown = model.rows
            with QSignalBlocker(self.table):
                self._fill_rows()
            size_columns(self.table)
        primary = self._actions.primary
        primary_key = None if primary is None else primary.key
        wanted = step_buttons(model.buttons, self.step, primary_key)
        shown = [_bar_button(button) for button in wanted]
        destructive = tuple(button for button in shown if button.key in DESTRUCTIVE_BUTTONS)
        others = tuple(button for button in shown if button.key not in DESTRUCTIVE_BUTTONS)
        self.action_bar.secondary.show_buttons(others, self._press)
        self.action_bar.destructive.show_buttons(destructive, self._press)
        self.action_bar.show_flow(self._actions)

    def _fill_rows(self) -> None:
        rows = self.model.rows
        fill_table(self.table, [_transcription_cells(row) for row in rows])
        ticked = set(self.model.ticked())
        for row_index, row in enumerate(rows):
            if row.flagged:
                self._mark_flagged(row_index)
            if row.retry is not None:
                self._add_tick(row_index, ticked=row.retry in ticked)

    def _mark_flagged(self, row_index: int) -> None:
        for column in range(self.table.columnCount()):
            cell = self.table.item(row_index, column)
            if cell is not None:
                font = cell.font()
                font.setBold(True)
                cell.setFont(font)

    def _add_tick(self, row_index: int, *, ticked: bool) -> None:
        tick = QTableWidgetItem()
        tick.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
        tick.setCheckState(Qt.CheckState.Checked if ticked else Qt.CheckState.Unchecked)
        self.table.setItem(row_index, RETRY_COLUMN, tick)

    def _tick_changed(self, cell: QTableWidgetItem) -> None:
        if cell.column() != RETRY_COLUMN:
            return
        job = self.model.rows[cell.row()].retry
        if job is not None:
            checked = cell.checkState() == Qt.CheckState.Checked
            self.model.set_ticked(job, ticked=checked)

    def _press(self, key: str) -> None:
        for button in self.model.buttons:
            if button.key == key:
                self.model.press(button.key)
