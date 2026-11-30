"""The start dialog's plan: what is waiting, the cost across the checked GPUs, the time limit, one row per job.

Binds to the plan's display data (`plan_display.py`) and decides nothing; another computer's job
has "Delete from cloud", which calls the dialog's callback after the click returns.
"""

from collections.abc import Callable
from functools import partial

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from transcribe_ui.gui.cloud.constants import PLAN_ACTION_COLUMN, PLAN_STRETCH_COLUMN
from transcribe_ui.gui.cloud.plan_display import PlanBatchRow, PlanView
from transcribe_ui.gui.dialogs import wrapped_label
from transcribe_ui.gui.tables import fill_table, keep_columns_shown, row_table, size_columns
from transcribe_ui.i18n.catalog import tr

# Asks to delete another computer's job from the cloud (its batch id).
type DeleteUnknown = Callable[[str], object]


def _batch_columns() -> list[str]:
    return [
        tr("Job"),
        tr("From"),
        tr("Files"),
        tr("Transcriptions"),
        tr("Audio"),
        "",
    ]


def _batch_cells(row: PlanBatchRow) -> list[str]:
    return [row.name, row.origin, row.files, row.transcriptions, row.audio, ""]


def _summary(view: PlanView) -> str:
    if view.empty:
        return tr("Nothing is waiting for transcription: upload a job first.")
    return view.summary


def _cost(view: PlanView) -> str:
    shown = [view.cost, view.time_limit]
    if view.price_note:
        shown.insert(1, view.price_note)
    return " ".join(shown)


class PlanSection(QWidget):
    """The plan: what is waiting, the cost and the time limit, one row per job, the objects skipped."""

    def __init__(self, on_delete_unknown: DeleteUnknown, parent: QWidget) -> None:
        """Start empty; "Delete from cloud" on another computer's job calls `on_delete_unknown`."""
        super().__init__(parent)
        self._on_delete_unknown = on_delete_unknown
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.summary = wrapped_label("", self)
        self._cost = wrapped_label("", self)
        self.table = row_table(_batch_columns(), self, stretch=PLAN_STRETCH_COLUMN, fit=True)
        self._skipped = wrapped_label("", self)
        for widget in (self.summary, self._cost, self.table, self._skipped):
            layout.addWidget(widget)
        self.delete_buttons: dict[str, QPushButton] = {}
        self._rows: tuple[PlanBatchRow, ...] | None = None

    def show_plan(self, view: PlanView | None) -> None:
        """Show a plan (nothing while none is known)."""
        self.setVisible(view is not None)
        if view is None:
            return
        self.summary.setText(_summary(view))
        self._cost.setText(_cost(view))
        self._fill(view.batches)
        # Without jobs the summary says that nothing waits: no empty table under it.
        self.table.setVisible(bool(view.batches))
        skipped = (tr("The cloud machine skips these objects:"), *view.unreadable)
        self._skipped.setText("\n".join(skipped))
        self._skipped.setVisible(bool(view.unreadable))

    def _fill(self, rows: tuple[PlanBatchRow, ...]) -> None:
        # Rebuilt only when a row changed, so a click during a reload keeps its button.
        if rows == self._rows:
            return
        self._rows = rows
        fill_table(self.table, [_batch_cells(row) for row in rows])
        self.delete_buttons = {}
        for index, row in enumerate(rows):
            if not row.known:
                button = QPushButton(tr("Delete from cloud"), self.table)
                button.clicked.connect(partial(self._ask_delete, row.batch_id))
                self.table.setCellWidget(index, PLAN_ACTION_COLUMN, button)
                self.delete_buttons[row.batch_id] = button
        # The column of the buttons shows only while another computer's job has one (no empty column).
        self.table.setColumnHidden(PLAN_ACTION_COLUMN, not self.delete_buttons)
        size_columns(self.table)
        # The dialog is never narrower than the jobs: its height then does not change with its width,
        # so its minimum and its size hint agree (no geometry the window system has to correct).
        keep_columns_shown(self.table)

    def _ask_delete(self, batch_id: str, *_qt_arguments: object) -> None:
        # After the click returns: the handler may plan again and rebuild the table (and this button).
        QTimer.singleShot(0, self, partial(self._on_delete_unknown, batch_id))
