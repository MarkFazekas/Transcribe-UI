"""The start dialog's choices: the GPUs, the wait for a machine, test mode; and the cost question (plans/secure-gpus.md §7).

Bind to `StartModel` and decide nothing: the GPUs' rows, their order, which box is checked or
required and the lines below the grid are the plan's display data (`gpu_display.py`), the wait's
bounds the backend's; a box's click and test mode plan again through the model, and the cost
question's answer goes back to it.
"""

from functools import partial

from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGridLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from transcribe_ui.gui.cloud.gpu_display import GpuRow
from transcribe_ui.gui.cloud.start import StartModel
from transcribe_ui.gui.dialogs import wrapped_label
from transcribe_ui.i18n.catalog import tr

# The GPUs' rows, and the lines below their grid.
type GpuRows = tuple[GpuRow, ...]
type Lines = tuple[str, ...]


def _cells(row: GpuRow) -> tuple[str, ...]:
    return (row.memory, row.price, row.per_hundred_hours, row.jobs_cost)


def _identity(row: GpuRow) -> tuple[str, bool]:
    """Return what a row's widgets are built for: the GPU and whether it is required."""
    return row.gpu_type_id, row.required


class GpuSection(QWidget):
    """A grid of the GPUs, one row each in the plan's order (a box, memory, price, cost), and the lines below it."""

    def __init__(self, model: StartModel, parent: QWidget) -> None:
        """Bind to `model`; start empty."""
        super().__init__(parent)
        self._model = model
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(tr("GPUs"), self))
        self._grid_holder = QWidget(self)
        self._grid = QGridLayout(self._grid_holder)
        self._grid.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._grid_holder)
        self.notes = wrapped_label("", self)
        layout.addWidget(self.notes)
        # Each GPU's box and the labels of its figures, by its type id.
        self.boxes: dict[str, QCheckBox] = {}
        self.figures: dict[str, tuple[QLabel, ...]] = {}
        # The GPUs shown, in order, and which is required: the grid is rebuilt only when they change,
        # so a click keeps its box (and the focus) while the plan comes back.
        self._shown: tuple[tuple[str, bool], ...] = ()

    def show_gpus(self, rows: GpuRows, notes: Lines, *, enabled: bool) -> None:
        """Show the rows and the lines below them; `enabled`: the boxes can change (never the required one)."""
        self.setVisible(bool(rows))
        shown = tuple(_identity(row) for row in rows)
        if shown != self._shown:
            self._shown = shown
            self._build(rows)
        for row in rows:
            self._show_row(row, enabled=enabled)
        self.notes.setText("\n".join(notes))

    def _show_row(self, row: GpuRow, *, enabled: bool) -> None:
        box = self.boxes[row.gpu_type_id]
        # The user's choice, not the shown plan's: a click stays while its plan is on its way.
        chosen = self._model.form.gpu_types
        box.setChecked(row.required or row.gpu_type_id in chosen)
        box.setEnabled(enabled and not row.required)
        labels = self.figures[row.gpu_type_id]
        for label, text in zip(labels, _cells(row), strict=True):
            label.setText(text)

    def _build(self, rows: GpuRows) -> None:
        figures = [label for labels in self.figures.values() for label in labels]
        for widget in (*self.boxes.values(), *figures):
            self._grid.removeWidget(widget)
            widget.deleteLater()
        self.boxes = {}
        self.figures = {}
        for index, row in enumerate(rows):
            self._add_row(index, row)

    def _add_row(self, index: int, row: GpuRow) -> None:
        box = QCheckBox(row.name, self._grid_holder)
        box.setAccessibleName(row.name)
        if row.required:
            box.setToolTip(tr("The cheapest GPU is always used."))
        box.clicked.connect(partial(self._clicked, row.gpu_type_id))
        self._grid.addWidget(box, index, 0)
        self.boxes[row.gpu_type_id] = box
        labels = tuple(QLabel(self._grid_holder) for _cell in _cells(row))
        for column, label in enumerate(labels, start=1):
            self._grid.addWidget(label, index, column)
        self.figures[row.gpu_type_id] = labels

    def _clicked(self, gpu_type_id: str, *_qt_arguments: object) -> None:
        box = self.boxes.get(gpu_type_id)
        if box is not None:
            self._model.choose_gpu(gpu_type_id, checked=box.isChecked())


class StartOptions(QWidget):
    """The GPUs, how many hours Runpod may wait for a free machine, and test mode under "Advanced"."""

    def __init__(self, model: StartModel, parent: QWidget) -> None:
        """Bind to `model`."""
        super().__init__(parent)
        self._model = model
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.gpus = GpuSection(model, self)
        layout.addWidget(self.gpus)
        self.wait = QSpinBox(self)
        self.wait.setSuffix(tr(" h"))
        self.wait.valueChanged.connect(self._wait_chosen)
        self.advanced = QPushButton(tr("Advanced"), self)
        self.advanced.setCheckable(True)
        self.test_mode = self._test_mode_box()
        layout.addLayout(self._form())

    def show_form(self) -> None:
        """Show the GPUs, the wait's bounds and the chosen wait, and test mode (none can change while starting)."""
        model = self._model
        form = model.form
        enabled = model.phase != "launching"
        view = form.view
        if view is None:
            self.gpus.show_gpus((), (), enabled=enabled)
        else:
            self.gpus.show_gpus(view.gpus, view.gpu_notes, enabled=enabled)
        least, most = form.wait_hours()
        # Shown, not chosen: setting the bounds and the value must not count as the user's choice.
        blocked = self.wait.blockSignals(True)  # noqa: FBT003 -- Qt's API takes the flag positionally
        self.wait.setRange(least, most)
        self.wait.setValue(form.hours)
        self.wait.blockSignals(blocked)
        self.wait.setEnabled(enabled)
        self.test_mode.setChecked(form.test_mode)
        self.test_mode.setEnabled(enabled)

    def _form(self) -> QFormLayout:
        form = QFormLayout()
        form.addRow(tr("Wait for a free cloud machine at most"), self.wait)
        form.addRow(self.advanced)
        form.addRow(self.test_mode)
        return form

    def _test_mode_box(self) -> QCheckBox:
        box = QCheckBox(tr("Test mode: a 2-hour limit, and the machine stays on until then for SSH"), self)
        box.clicked.connect(self._test_mode_clicked)
        box.setVisible(False)
        self.advanced.toggled.connect(box.setVisible)
        return box

    def _wait_chosen(self, hours: int) -> None:
        self._model.form.choose_hours(hours)

    def _test_mode_clicked(self, checked: bool) -> None:  # noqa: FBT001 -- a Qt slot gets the state positionally
        self._model.plan_again(test_mode=checked)


def _question_box(text: str, parent: QWidget) -> QMessageBox:
    """Return the cost question's box: "Start anyway" (its accept role) or "Back" (the default)."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(tr("Start transcription"))
    box.setText(text)
    box.addButton(tr("Start anyway"), QMessageBox.ButtonRole.AcceptRole)
    back = box.addButton(tr("Back"), QMessageBox.ButtonRole.RejectRole)
    # A stray Enter must not start a dearer machine.
    box.setDefaultButton(back)
    box.setEscapeButton(back)
    return box


class CostQuestionBox:
    """The cost question over the start dialog while the model asks it: "Start anyway" or "Back" (the default)."""

    def __init__(self, model: StartModel, dialog: QWidget) -> None:
        """Ask over `dialog`; the answer goes to `model`."""
        self._model = model
        self._dialog = dialog
        # The question's box while it is open, else None.
        self.box: QMessageBox | None = None

    def ask(self) -> None:
        """Open the question while the model asks it and the dialog shows (one box at a time); else close it."""
        question = self._model.form.cost_question
        if question is None:
            # The model no longer asks (it planned again): the open box goes, answering nothing.
            self._drop()
            return
        if self.box is not None or not self._dialog.isVisible():
            return
        box = _question_box(question.message, self._dialog)
        box.finished.connect(partial(self._answered, box))
        self.box = box
        box.open()

    def dismiss(self) -> None:
        """Close an open question as Back (the dialog closes)."""
        if self.box is not None:
            self.box.reject()

    def _drop(self) -> None:
        box = self.box
        self.box = None
        if box is not None:
            box.reject()

    def _answered(self, box: QMessageBox, *_qt_arguments: object) -> None:
        box.deleteLater()
        if box is not self.box:
            # Dropped: the model no longer asks.
            return
        self.box = None
        clicked = box.clickedButton()
        role = QMessageBox.ButtonRole.RejectRole if clicked is None else box.buttonRole(clicked)
        self._model.answer_cost(start=role == QMessageBox.ButtonRole.AcceptRole)
