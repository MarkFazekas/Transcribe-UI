"""The start dialog (step 3 of a job): the plan, the GPUs, the wait for a machine, test mode, Start (§3.1 "GUI").

Binds to `StartModel` and decides nothing: the plan, its jobs (another computer's with "Delete
from cloud"), the GPUs, the wait's bounds and whether Start applies are display data; an error
shows in the dialog with its fix and Retry, the cost question in a question box over it.
"""

from typing import override

from PySide6.QtWidgets import QDialogButtonBox, QLabel, QVBoxLayout, QWidget

from transcribe_ui.gui.accent import PrimaryButton
from transcribe_ui.gui.cloud.plan_section import DeleteUnknown, PlanSection
from transcribe_ui.gui.cloud.sections import CheckBanner, OnFix
from transcribe_ui.gui.cloud.start import StartModel
from transcribe_ui.gui.cloud.start_options import CostQuestionBox, StartOptions
from transcribe_ui.gui.dialogs import wrapped_label
from transcribe_ui.gui.feedback import Fix
from transcribe_ui.gui.fitting import FittedDialog
from transcribe_ui.i18n.catalog import tr


def _phase_text(phase: str) -> str:
    texts = {
        "planning": tr("Checking what is waiting for transcription..."),
        "launching": tr("Starting the cloud machine... You can close this window; the Cloud page shows the run."),
    }
    return texts.get(phase, "")


def _changed_notice(parent: QWidget) -> QLabel:
    """Return the note that the plan Start answered with replaced the one shown."""
    text = tr("The work or the GPUs changed since you saw it. Check the new plan, then press Start again.")
    return wrapped_label(text, parent)


class StartDialog(FittedDialog):
    """Start transcription: what the cloud machine would do, for how much, and how long it may wait.

    As large as the plan asks (whole job names), within the screen (T12).
    """

    def __init__(
        self,
        model: StartModel,
        on_delete_unknown: DeleteUnknown,
        on_fix: OnFix,
        parent: QWidget | None = None,
    ) -> None:
        """Bind to `model`; "Delete from cloud" calls `on_delete_unknown`, an error's fix `on_fix`."""
        super().__init__(parent)
        self.model = model
        self._on_fix = on_fix
        self._phase = wrapped_label("", self)
        self.changed_notice = _changed_notice(self)
        self.plan = PlanSection(on_delete_unknown, self)
        self.options = StartOptions(model, self)
        self._cost_question = CostQuestionBox(model, self)
        self.error = CheckBanner(model.retry, self._fix, self)
        self.start_button = PrimaryButton(tr("Start"), self)
        self._build()

    @property
    def cost_question(self) -> QWidget | None:
        """Return the cost question's box while it is open, else None."""
        return self._cost_question.box

    def refresh(self) -> None:
        """Show the phase, the plan, the choices, the error and Start; close once the run started."""
        model = self.model
        if model.phase == "launched":
            if self.isVisible():
                self.accept()
            return
        self._show_reopened()
        self._show_phase()
        self.plan.show_plan(model.form.view)
        self.options.show_form()
        self.error.show_error(model.error)
        self.start_button.setEnabled(model.can_start)
        self._cost_question.ask()

    @override
    def done(self, outcome: int) -> None:
        """Close the dialog (Close, Esc, or the run started); a launch in flight still reaches the Cloud page."""
        # An open cost question is answered Back: nothing more is started.
        self._cost_question.dismiss()
        if self.model.phase != "launched":
            self.model.close()
        super().done(outcome)

    def _build(self) -> None:
        self.setWindowTitle(tr("Start transcription"))
        layout = QVBoxLayout(self)
        intro = wrapped_label(
            tr("One cloud machine transcribes every job that is uploaded and waiting, then stops itself."),
            self,
        )
        notes = (self._phase, self.changed_notice)
        for widget in (intro, *notes, self.plan, self.options, self.error):
            layout.addWidget(widget)
        layout.addWidget(self._buttons())
        self.model.subscribe(self.refresh)
        self.refresh()

    def _buttons(self) -> QDialogButtonBox:
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.addButton(self.start_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.start_button.clicked.connect(self.model.start)
        # Enter starts only as the default button, never because Start has the focus.
        self.start_button.setAutoDefault(False)
        # The box, not its Close: PySide invalidated the kept Python wrapper of the Close button
        # (which the box creates itself) while the button lived on, so it is looked up when needed.
        self._button_box = buttons
        buttons.rejected.connect(self.reject)
        return buttons

    def _fix(self, fix: Fix) -> None:
        # A fix that opens a page closes the dialog first (it would cover the page); Retry keeps it.
        if fix.kind != "retry":
            self.reject()
        self._on_fix(fix)

    def _show_reopened(self) -> None:
        # Reopened by the model (a Start answered with a changed plan after a close): a stray Enter
        # must not start a paid machine, so Start is not the default there and Close has the focus.
        model = self.model
        self.start_button.setDefault(not model.reopened)
        if model.reopened and model.phase != "closed" and not self.isVisible():
            self.open()
            close = self._button_box.button(QDialogButtonBox.StandardButton.Close)
            if close is not None:
                close.setFocus()

    def _show_phase(self) -> None:
        model = self.model
        running = ""
        if model.phase == "ready" and model.run_active():
            running = tr("A transcription is running: Start waits until it ends or is stopped on the Cloud page.")
        texts = (_phase_text(model.phase), model.notice, running)
        shown = [text for text in texts if text]
        self._phase.setText(" ".join(shown))
        self._phase.setVisible(bool(shown))
        self.changed_notice.setVisible(model.form.plan_changed)
