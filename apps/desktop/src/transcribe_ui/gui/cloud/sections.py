"""The Cloud page's other sections: the cloud machines list, the run history, the check and key banners.

Bind to the view-models and decide nothing: rows, texts and which machine has a stop button are
display data; a click calls a view-model or the page's callback.
"""

from collections.abc import Callable
from functools import partial

from PySide6.QtWidgets import QGroupBox, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from transcribe_ui.gui.cloud.constants import (
    HISTORY_ACTION_COLUMN,
    HISTORY_STRETCH_COLUMN,
    MACHINE_ACTION_COLUMN,
    MACHINE_STRETCH_COLUMN,
)
from transcribe_ui.gui.cloud.display import HistoryRow, history_row
from transcribe_ui.gui.cloud.key import RunpodKey, missing_key_text, needs_key_hint
from transcribe_ui.gui.cloud.machines import MachinesModel
from transcribe_ui.gui.cloud.plan_display import MachineRow
from transcribe_ui.gui.cloud.runs import RunList
from transcribe_ui.gui.dialogs import open_file, wrapped_label
from transcribe_ui.gui.feedback import ErrorView, Fix
from transcribe_ui.gui.tables import fill_table, row_table, size_columns
from transcribe_ui.gui.texts import cloud_section_title, fix_label
from transcribe_ui.i18n.catalog import tr
from transcribe_ui.i18n.credential_texts import read_only_text

# What a button does.
type Action = Callable[[], object]
# Carries out an error's fix.
type OnFix = Callable[[Fix], object]


def _machine_columns() -> list[str]:
    return [
        tr("Kind"),
        tr("Name"),
        tr("Status (Runpod)"),
        tr("Run"),
        tr("Role"),
        "",
    ]


def _machine_cells(row: MachineRow) -> list[str]:
    return [row.kind, row.name, row.status, row.run_id, row.role, ""]


def _history_columns() -> list[str]:
    return [
        tr("Started"),
        tr("Run"),
        tr("Status"),
        tr("Outcome"),
        tr("Elapsed"),
        tr("Cost"),
        tr("Test mode"),
        "",
    ]


def _history_cells(row: HistoryRow) -> list[str]:
    return [
        row.created,
        row.run_id,
        row.stage_text,
        row.end_reason,
        row.elapsed,
        row.cost,
        row.test_mode,
        "",
    ]


class MachinesSection(QGroupBox):
    """The app's live cloud machines (Check), each straggler or overdue one with Terminate or Cancel.

    Without a Runpod key, Check and the stops are disabled and the section says why.
    """

    def __init__(self, model: MachinesModel, key: RunpodKey, parent: QWidget | None = None) -> None:
        """Bind to `model` and `key`."""
        super().__init__(cloud_section_title("machines"), parent)
        self.model = model
        self.key = key
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.check_button = QPushButton(tr("Check"), self)
        self.check_button.clicked.connect(self._check)
        top.addWidget(self.check_button)
        self.state = wrapped_label("", self)
        top.addWidget(self.state, 1)
        layout.addLayout(top)
        self.table = row_table(_machine_columns(), self, stretch=MACHINE_STRETCH_COLUMN, fit=True)
        layout.addWidget(self.table)
        self._shown: tuple[MachineRow, ...] | None = None
        self.stop_buttons: dict[str, QPushButton] = {}
        for source in (model, key):
            source.subscribe(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        """Show the machines, the check's state and the stop buttons."""
        model = self.model
        missing = self.key.missing
        self.check_button.setEnabled(not model.checking and not missing)
        self.check_button.setToolTip(needs_key_hint() if missing else "")
        self.state.setText(self._state_text())
        listed = model.checked and model.error is None and not missing
        self.table.show_empty_text(tr("No cloud machine of the app is running.") if listed else "")
        if model.rows != self._shown:
            self._shown = model.rows
            self._fill()
        blocked = self.key.blocks_writes
        for row in model.rows:
            button = self.stop_buttons.get(row.entry.entry_id)
            if button is not None:
                button.setEnabled(not model.stopping(row) and not blocked)
                button.setToolTip(self.key.write_hint())

    def _state_text(self) -> str:
        model = self.model
        if self.key.missing:
            return needs_key_hint()
        if model.checking:
            return tr("Checking the cloud machines...")
        if model.error is not None:
            return model.error.message
        states = (
            (not model.checked, tr("Not checked yet.")),
            (model.attention, self._attention_text()),
        )
        return next((text for applies, text in states if applies), "")

    def _attention_text(self) -> str:
        if self.key.read_only:
            # This computer cannot stop it: say who can, never suggest a stop.
            return tr(
                "A machine is left over or past its time limit and may still cost money; a computer with a Runpod "
                "key with write permission can stop it.",
            )
        return tr("A machine is left over or past its time limit: stop it, so it costs no more.")

    def _fill(self) -> None:
        rows = self.model.rows
        fill_table(self.table, [_machine_cells(row) for row in rows])
        self.stop_buttons = {}
        for index, row in enumerate(rows):
            if row.action_label is not None:
                button = QPushButton(row.action_label, self.table)
                button.clicked.connect(partial(self.model.stop, row))
                self.table.setCellWidget(index, MACHINE_ACTION_COLUMN, button)
                self.stop_buttons[row.entry.entry_id] = button
        # The column of the buttons shows only while a machine has one (no empty column).
        self.table.setColumnHidden(MACHINE_ACTION_COLUMN, not self.stop_buttons)
        size_columns(self.table)

    def _check(self) -> None:
        self.model.check()


def _open_log(row: HistoryRow, *_qt_arguments: object) -> None:
    if row.worker_log is not None:
        open_file(row.worker_log)


def _open_reports(row: HistoryRow, *_qt_arguments: object) -> None:
    for report in row.gpu_reports:
        open_file(report)


def history_buttons(row: HistoryRow, parent: QWidget) -> QWidget:
    """Return a run's action cell: Worker log and GPU report (Q49), each only when the run kept that file."""
    cell = QWidget(parent)
    layout = QHBoxLayout(cell)
    layout.setContentsMargins(0, 0, 0, 0)
    if row.worker_log is not None:
        log_button = QPushButton(tr("Worker log"), cell)
        log_button.clicked.connect(partial(_open_log, row))
        layout.addWidget(log_button)
    if row.gpu_reports:
        # Every report of the run (one per GPU that failed; mostly one).
        report_button = QPushButton(tr("GPU report"), cell)
        report_button.clicked.connect(partial(_open_reports, row))
        layout.addWidget(report_button)
    return cell


class HistorySection(QGroupBox):
    """The latest runs: when, outcome, elapsed time and cost (to the end, else the last check), the kept files."""

    def __init__(self, runs: RunList, parent: QWidget | None = None) -> None:
        """Bind to `runs`."""
        super().__init__(cloud_section_title("history"), parent)
        self.runs = runs
        layout = QVBoxLayout(self)
        self.table = row_table(_history_columns(), self, stretch=HISTORY_STRETCH_COLUMN, fit=True)
        self.table.show_empty_text(tr("No run yet."))
        # No run has a kept file yet: no button column.
        self.table.hideColumn(HISTORY_ACTION_COLUMN)
        layout.addWidget(self.table)
        self.rows: tuple[HistoryRow, ...] = ()
        runs.subscribe(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        """Show the runs (the table is rebuilt only when a row changed)."""
        rows = tuple(history_row(progress) for progress in self.runs.runs)
        if rows == self.rows:
            return
        self.rows = rows
        fill_table(self.table, [_history_cells(row) for row in rows])
        for index, row in enumerate(rows):
            if row.has_buttons:
                self.table.setCellWidget(index, HISTORY_ACTION_COLUMN, history_buttons(row, self.table))
        # The column of the buttons shows only while a run has a kept file (no empty column).
        buttons = [shown for shown in rows if shown.has_buttons]
        self.table.setColumnHidden(HISTORY_ACTION_COLUMN, not buttons)
        size_columns(self.table)


class CheckBanner(QWidget):
    """A failed check of the cloud (start-up or poll) with its fix and Retry; hidden while there is none."""

    def __init__(self, on_retry: Action, on_fix: OnFix, parent: QWidget | None = None) -> None:
        """Hidden until an error is shown; Retry calls `on_retry`, the fix `on_fix`."""
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.message = wrapped_label("", self)
        layout.addWidget(self.message, 1)
        self.fix_button = QPushButton(self)
        self.fix_button.clicked.connect(self._fix)
        layout.addWidget(self.fix_button)
        self.retry_button = QPushButton(tr("Retry"), self)
        self.retry_button.clicked.connect(self._retry)
        layout.addWidget(self.retry_button)
        self._on_retry = on_retry
        self._on_fix = on_fix
        self._error: ErrorView | None = None
        self.setVisible(False)

    def show_error(self, error: ErrorView | None) -> None:
        """Show the error's text and fix, or hide the banner."""
        self._error = error
        self.setVisible(error is not None)
        if error is None:
            return
        self.message.setText(error.message)
        fix = error.fix
        self.fix_button.setVisible(fix is not None and fix.kind != "retry")
        if fix is not None:
            self.fix_button.setText(fix.label)

    def _fix(self) -> None:
        fix = None if self._error is None else self._error.fix
        if fix is not None:
            self._on_fix(fix)

    def _retry(self) -> None:
        self._on_retry()
        fix = None if self._error is None else self._error.fix
        if fix is not None and fix.kind == "retry":
            # `app_busy`: the writer lock is probed too, so its notice learns that the other process let go.
            self._on_fix(fix)


class KeyBanner(QWidget):
    """Shown while this computer has no Runpod key, or a read-only one: what it can and cannot do, and the accounts."""

    def __init__(self, on_fix: OnFix, parent: QWidget | None = None) -> None:
        """Hidden until needed; "Open accounts" calls `on_fix` with the accounts fix."""
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.message = wrapped_label(missing_key_text(), self)
        layout.addWidget(self.message, 1)
        self.accounts_button = QPushButton(fix_label("accounts"), self)
        self.accounts_button.clicked.connect(self._open_accounts)
        layout.addWidget(self.accounts_button)
        self._on_fix = on_fix
        self.setVisible(False)

    def show_key(self, key: RunpodKey) -> None:
        """Show the note of a missing or read-only key, or hide the banner."""
        self.setVisible(key.blocks_writes)
        self.message.setText(read_only_text() if key.read_only else missing_key_text())

    def _open_accounts(self) -> None:
        self._on_fix(Fix("accounts", fix_label("accounts")))
