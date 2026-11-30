"""Puts the section of other computers' jobs into the Cloud page (§3.9 "Adoption"; its entry below Cloud)."""

from typing import TYPE_CHECKING

from transcribe_ui.gui.cloud.constants import OTHERS_SECTION
from transcribe_ui.gui.cloud.view import CloudPage
from transcribe_ui.gui.constants import PAGE_CLOUD
from transcribe_ui.gui.download.others import OtherJobsModel
from transcribe_ui.gui.download.others_view import OtherJobsSection, OthersWindowOutlet

if TYPE_CHECKING:
    from transcribe_ui.gui.shell import MainWindow


def add_other_jobs(window: "MainWindow") -> None:
    """Add the section of other computers' jobs to the Cloud page (its entry below Cloud)."""
    cloud = window.pages.page(PAGE_CLOUD)
    if not isinstance(cloud, CloudPage):
        return
    model = OtherJobsModel(window.context.executor, OthersWindowOutlet(window), cloud.check_now)
    cloud.add_section(OTHERS_SECTION, OtherJobsSection(model))
