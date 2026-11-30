"""The Cloud page's next step after a run: Download subtitles... for the jobs the run finished.

Shows the current run's offered jobs (`download_display.py`, from the backend's
`downloadable_batches`) and decides nothing: one job opens its download (the job's step 5,
`open_step`) at a click, several are offered in a menu under the button, each named by its name,
its files and its languages (an `&` in a name is shown as it is, not as a shortcut mark).
"""

from collections.abc import Callable
from functools import partial

from PySide6.QtWidgets import QMenu, QWidget

from transcribe_ui.gui.accent import PrimaryButton
from transcribe_ui.gui.cloud.download_display import DownloadOffer, download_offers
from transcribe_ui.i18n.catalog import tr
from transcribe_ui.runs.responses import RunProgress

# Opens a job's download, its step 5 (its batch id).
type OpenDownload = Callable[[str], object]


class DownloadStep(PrimaryButton):
    """The Download subtitles... button: hidden while the current run offers no job to download."""

    def __init__(self, on_download: OpenDownload, parent: QWidget) -> None:
        """A click (or a pick in its menu of jobs) calls `on_download` with the job's batch id."""
        super().__init__(tr("Download subtitles..."), parent)
        self._on_download = on_download
        self.offers: tuple[DownloadOffer, ...] = ()
        # The menu of jobs shown by the last click on several (kept for tests).
        self.jobs_menu: QMenu | None = None
        self.clicked.connect(self._clicked)
        self.setVisible(False)

    def show_run(self, progress: RunProgress | None) -> None:
        """Offer the jobs the shown run offers to download (none: hide the button)."""
        self.show_offers(() if progress is None else download_offers(progress))

    def show_offers(self, offers: tuple[DownloadOffer, ...]) -> None:
        """Offer the jobs `offers` (none: hide the button)."""
        self.offers = offers
        self.setVisible(bool(offers))

    def _clicked(self, *_qt_arguments: object) -> None:
        if len(self.offers) == 1:
            self._on_download(self.offers[0].batch_id)
        elif self.offers:
            self._pick_job()

    def _pick_job(self) -> None:
        if self.jobs_menu is not None:
            self.jobs_menu.deleteLater()
        menu = QMenu(self)
        for offer in self.offers:
            # `&&` shows an `&` of a job's name; a single one would mark a shortcut.
            shown = offer.text.replace("&", "&&")
            menu.addAction(shown, partial(self._on_download, offer.batch_id))
        self.jobs_menu = menu
        menu.popup(self.mapToGlobal(self.rect().bottomLeft()))
