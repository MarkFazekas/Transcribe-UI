"""The Cloud page's next step after a run: Download subtitles... for the jobs the run finished.

Shows the backend's `downloadable_batch_ids` of the current run and decides nothing: one job
opens its download dialog at a click, several are offered in a menu under the button. The dialog
is the job page's own (`open_download`), so the download sends the same requests as from there.
"""

from collections.abc import Callable
from functools import partial

from PySide6.QtWidgets import QMenu, QWidget

from transcribe_ui.gui.accent import PrimaryButton
from transcribe_ui.i18n.catalog import tr

# Opens a job's download dialog (its batch id).
type OpenDownload = Callable[[str], object]


class DownloadStep(PrimaryButton):
    """The Download subtitles... button: hidden while the current run offers no job to download."""

    def __init__(self, on_download: OpenDownload, parent: QWidget) -> None:
        """A click (or a pick in its menu of jobs) calls `on_download` with the job's batch id."""
        super().__init__(tr("Download subtitles..."), parent)
        self._on_download = on_download
        self.batches: tuple[str, ...] = ()
        # The menu of jobs shown by the last click on several (kept for tests).
        self.jobs_menu: QMenu | None = None
        self.clicked.connect(self._clicked)
        self.setVisible(False)

    def show_batches(self, batches: tuple[str, ...]) -> None:
        """Offer the jobs `batches` (none: hide the button)."""
        self.batches = batches
        self.setVisible(bool(batches))

    def _clicked(self, *_qt_arguments: object) -> None:
        if len(self.batches) == 1:
            self._on_download(self.batches[0])
        elif self.batches:
            self._pick_job()

    def _pick_job(self) -> None:
        if self.jobs_menu is not None:
            self.jobs_menu.deleteLater()
        menu = QMenu(self)
        for batch_id in self.batches:
            text = tr("Job {batch_id}").format(batch_id=batch_id)
            menu.addAction(text, partial(self._on_download, batch_id))
        self.jobs_menu = menu
        menu.popup(self.mapToGlobal(self.rect().bottomLeft()))
