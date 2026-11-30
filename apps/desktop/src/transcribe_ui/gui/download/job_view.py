"""One job's download on its step 5: the choices, the custom plan, the plan and the download's progress.

Binds to the job's download view-model and decides nothing: what it shows is `state.dialog_data`.
"""

from collections.abc import Callable

from PySide6.QtWidgets import QPushButton, QWidget

from transcribe_ui.gui.download.chooser import FileChooser
from transcribe_ui.gui.download.constants import CUSTOM
from transcribe_ui.gui.download.long_paths import LongPathsSwitch, long_paths_data
from transcribe_ui.gui.download.panels import CustomPanel, OptionsPanel
from transcribe_ui.gui.download.results import PlanPanel, RunPanel
from transcribe_ui.gui.download.state import DialogData, dialog_data
from transcribe_ui.gui.download.viewmodel import DownloadModel
from transcribe_ui.gui.download.widgets import stacked
from transcribe_ui.i18n.catalog import tr

# Builds the download view of a job (by its batch id) under a parent widget.
type ViewFactory = Callable[[str, QWidget], "DownloadView"]


def tab_titles() -> tuple[str, str]:
    """Return the titles of the download page's tabs: the download, and the job's results."""
    return tr("Download subtitles"), tr("Results")


def waits_for(shown: DialogData) -> str:
    """Return what Download waits for: a missing choice, a running download, or the plan of the current choices."""
    plan = shown.plan
    if plan.hint:
        return plan.hint
    if shown.run.can_cancel:
        return tr("The download is running.")
    if plan.errors:
        return tr("The plan has errors; change the choices.")
    return plan.loading or tr("Download can start once the plan of these choices is shown.")


class DownloadView(QWidget):
    """One job's download: the choices, the custom plan, the plan, and the download's progress."""

    def __init__(self, model: DownloadModel, chooser: FileChooser, parent: QWidget | None = None) -> None:
        """Bind to `model`; the file dialogs come from `chooser`."""
        super().__init__(parent)
        self.model = model
        # Switching Windows' long paths on, which the plan's errors offer; its answers repaint through the model.
        self.long_paths = LongPathsSwitch(model.executor, model.changed)
        self.options = OptionsPanel(model, chooser, self)
        self.custom = CustomPanel(model, chooser, self)
        self.plan_panel = PlanPanel(model, self.long_paths.enable, self)
        self.run_panel = RunPanel(model, self)
        widgets = (self.options, self.custom, self.plan_panel, self.run_panel)
        stacked(self, widgets, self.plan_panel)
        # No default button: Enter in the output folder only ends the typing.
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    def refresh(self) -> DialogData:
        """Show the model's state now; return what is shown."""
        model = self.model
        shown = dialog_data(model)
        self.options.show_form(model.form, shown.levels)
        self.custom.setVisible(model.form.strategy == CUSTOM)
        self.custom.show_files(shown)
        self.plan_panel.show_plan(shown.plan)
        self.plan_panel.long_paths.show_long_paths(long_paths_data(shown.plan.long_paths, self.long_paths))
        self.run_panel.show_run(shown.run)
        return shown
