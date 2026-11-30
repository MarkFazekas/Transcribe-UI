"""The Cloud page's sections below Cloud in the navigation (requirements T11, Q43).

Cloud's own entry is the current run; below it, always shown, the earlier runs, other
computers' jobs and the cloud machines. Choosing one shows its section (the bus signal
`open_cloud`, so every way to a section goes the same way); choosing Cloud itself shows the
current run. While the Cloud page shows a section below it, that section's entry is selected.
"""

from functools import partial
from typing import TYPE_CHECKING

from transcribe_ui.gui.cloud.constants import CLOUD_SECTIONS, OPEN_CLOUD_SIGNAL, RUN_SECTION
from transcribe_ui.gui.constants import PAGE_CLOUD
from transcribe_ui.gui.navigation.view import SubEntry, Target
from transcribe_ui.gui.texts import cloud_section_title
from transcribe_ui.i18n.catalog import tr

if TYPE_CHECKING:
    from transcribe_ui.gui.cloud.view import CloudPage
    from transcribe_ui.gui.shell import MainWindow


def cloud_entries() -> tuple[SubEntry, ...]:
    """Return the entries below Cloud: every section but the current run (Cloud's own entry)."""
    entries = []
    for section in CLOUD_SECTIONS:
        if section != RUN_SECTION:
            title = cloud_section_title(section)
            # Screen readers name the page too: the entry's indent does not reach them.
            spoken = tr("Cloud: {section}").format(section=title)
            entries.append(SubEntry((PAGE_CLOUD, section), title, spoken, title))
    return tuple(entries)


def _selected(page: "CloudPage") -> Target | None:
    return None if page.shown == RUN_SECTION else (PAGE_CLOUD, page.shown)


def _refresh(window: "MainWindow", page: "CloudPage") -> None:
    window.pages.navigation.show_sub_entries(PAGE_CLOUD, cloud_entries(), _selected(page))


def _chosen(window: "MainWindow", key: str, target: object) -> None:
    if key == PAGE_CLOUD and isinstance(target, tuple):
        _page, section = target
        getattr(window.context.signals, OPEN_CLOUD_SIGNAL).emit(str(section))


def _page_chosen(window: "MainWindow", key: str) -> None:
    if key == PAGE_CLOUD:
        getattr(window.context.signals, OPEN_CLOUD_SIGNAL).emit(RUN_SECTION)


def install_cloud_entries(window: "MainWindow", page: "CloudPage") -> None:
    """Keep the Cloud page's sections below Cloud; choosing one shows it, choosing Cloud shows the current run."""
    refresh = partial(_refresh, window, page)
    page.on_section_shown(refresh)
    navigation = window.pages.navigation
    navigation.sub_entry_chosen.connect(partial(_chosen, window))
    navigation.page_entry_chosen.connect(partial(_page_chosen, window))
    window.context.signals.open_cloud.connect(page.show_section)
    refresh()
