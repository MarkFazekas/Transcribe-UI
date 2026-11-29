"""The areas of the window: each part's install function, called once by the shell (one line each).

An install function registers its area's page (`PageArea.add_page` replaces the placeholder),
connects the bus signals the area handles (`MainWindow.connect_handler` for action signals) and
adds its start-up steps. The shell then answers the action signals nobody handles with "Not
available yet". Then the step headers of the pages of a step go to the window's step bar, and the
open job gets its entry below Jobs in the navigation.
"""

from typing import TYPE_CHECKING

from transcribe_ui.gui.cleanup.install import install_cleanup
from transcribe_ui.gui.cloud.install import install_cloud
from transcribe_ui.gui.download.install import install_download
from transcribe_ui.gui.jobs.install import install_jobs
from transcribe_ui.gui.navigation.job_entry import install_job_entry
from transcribe_ui.gui.review.install import install_review
from transcribe_ui.gui.selection.install import install_selection
from transcribe_ui.gui.settings.install import install_settings

if TYPE_CHECKING:
    from transcribe_ui.gui.shell import MainWindow


def install_areas(window: "MainWindow") -> None:
    """Install every built area in the window, dock the pages' step headers and add the open job's entry."""
    jobs = install_jobs(window)
    review = install_review(window)
    install_settings(window)
    new_job = install_selection(window)
    install_cloud(window)
    install_download(window)
    install_cleanup(window)
    steps = window.pages.step_bar
    steps.adopt(new_job.header.steps, new_job)
    steps.adopt(jobs.page_view.steps, jobs.page_view)
    steps.adopt(review.header.steps, review)
    install_job_entry(window, jobs, review)
