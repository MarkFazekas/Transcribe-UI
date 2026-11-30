"""The Cloud page: the check banners, then one of its sections (§3.1 "GUI"; requirements T11, Q43).

The sections are the current run, the earlier runs, other computers' jobs and the cloud machines;
the navigation lists them below Cloud (the current run is Cloud's own entry), and one shows at a
time. Binds the sections to the view-models and decides nothing. A failed check of the cloud
shows a banner with its fix and Retry; machines that need attention show a banner that leads to
the cloud machines; without a Runpod key, or with a read-only one, a banner says what this
computer can and cannot do, with a button to the accounts. Each showing of the page asks again
whether the key is set. Another area adds its section by its key (`add_section`); Tab reaches
it after the banners.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import override

from PySide6.QtCore import Qt
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QScrollArea, QVBoxLayout, QWidget

from transcribe_ui.gui.cloud.area import CloudModels
from transcribe_ui.gui.cloud.constants import CLOUD_SECTIONS, MACHINES_SECTION, RUN_SECTION, CloudSection
from transcribe_ui.gui.cloud.ports import Clock, RunLinks
from transcribe_ui.gui.cloud.run_panel import OpenJob, RunPanel
from transcribe_ui.gui.cloud.sections import CheckBanner, HistorySection, KeyBanner, MachinesSection, OnFix
from transcribe_ui.gui.cloud.start_view import StartDialog
from transcribe_ui.gui.dialogs import wrapped_label
from transcribe_ui.gui.focus import chain_after, tab_stops
from transcribe_ui.i18n.catalog import tr


@dataclass(frozen=True)
class PageCallbacks:
    """What the page's links and buttons lead to outside the page."""

    open_job: OpenJob
    # Opens a job's download, its step 5 (Download subtitles... after a final run; its batch id).
    open_download: Callable[[str], object]
    delete_unknown: Callable[[str], object]
    fix: OnFix
    retry_checks: Callable[[], object]
    # Opens the cloud machines through the bus (`open_cloud`), so the navigation follows.
    open_machines: Callable[[], object]


class AttentionBanner(QWidget):
    """Shown while a cloud machine is left over or past its time limit; leads to the cloud machines."""

    def __init__(self, on_show: Callable[[], object], parent: QWidget | None = None) -> None:
        """Hidden until needed; "Show cloud machines" calls `on_show`."""
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        text = tr("A cloud machine is left over or past its time limit and may still cost money.")
        layout.addWidget(wrapped_label(text, self), 1)
        self.show_button = QPushButton(tr("Show cloud machines"), self)
        self.show_button.clicked.connect(on_show)
        layout.addWidget(self.show_button)
        self.setVisible(False)


class CloudPage(QScrollArea):
    """The Cloud page (scrolls when the window is small): the banners, then the section shown.

    The sections are the current run (the page's own navigation entry), the earlier runs, other
    computers' jobs (added by the download area, `add_section`) and the cloud machines; one shows at
    a time (`show_section`, the bus signal `open_cloud`).
    """

    def __init__(
        self,
        models: CloudModels,
        callbacks: PageCallbacks,
        clock: Clock,
        parent: QWidget | None = None,
    ) -> None:
        """Bind the sections to `models`; the run section shows first."""
        super().__init__(parent)
        self._models = models
        self.setWidgetResizable(True)
        # Not a Tab stop of its own, as the other pages' scroll areas (`pages.scrolled`).
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        body = QWidget(self)
        layout = QVBoxLayout(body)
        self.check_banner = CheckBanner(callbacks.retry_checks, callbacks.fix, body)
        self._key_banner = KeyBanner(callbacks.fix, body)
        self.attention = AttentionBanner(callbacks.open_machines, body)
        links = RunLinks(on_start=self.open_start, open_job=callbacks.open_job, open_download=callbacks.open_download)
        self.run_panel = RunPanel(models, clock, links, body)
        self.start_dialog = StartDialog(models.start, callbacks.delete_unknown, callbacks.fix, self)
        self.machines = MachinesSection(models.machines, models.key, body)
        self.history = HistorySection(models.runs, body)
        self._layout = layout
        self._sections: dict[CloudSection, QWidget] = {
            RUN_SECTION: self.run_panel,
            "history": self.history,
            MACHINES_SECTION: self.machines,
        }
        self._shown: CloudSection = RUN_SECTION
        # Told each time another section shows (the navigation selects its entry).
        self._listeners: list[Callable[[], object]] = []
        for widget in (
            self.check_banner,
            self._key_banner,
            self.attention,
            self.run_panel,
            self.history,
            self.machines,
        ):
            layout.addWidget(widget)
        # The spare height goes below the section shown, never into it (a fitted table stays at the top).
        layout.addStretch(1)
        self.setWidget(body)
        for model in (models.machines, models.poll, models.key):
            model.subscribe(self.refresh)
        self.show_section(RUN_SECTION)

    def refresh(self) -> None:
        """Show the banners: the failed check (the machines' check first), the missing key, the machines' attention.

        The attention banner leads to the machines, so it does not show over them.
        """
        models = self._models
        error = models.machines_error() or models.poll.shown_error()
        self.check_banner.show_error(error)
        self._key_banner.show_key(models.key)
        attention = models.machines.attention
        self.attention.setVisible(attention and self._shown != MACHINES_SECTION)

    @property
    def shown(self) -> CloudSection:
        """Return the section shown."""
        return self._shown

    def section(self, key: CloudSection) -> QWidget:
        """Return the section `key`."""
        return self._sections[key]

    def add_section(self, key: CloudSection, section: QWidget) -> None:
        """Show another area's section `key` in its place among the sections (hidden until it is the one shown)."""
        section.setParent(self.widget())
        self._sections[key] = section
        first = self._layout.indexOf(self.attention) + 1
        ordered = [self._sections[name] for name in CLOUD_SECTIONS if name in self._sections]
        for offset, widget in enumerate(ordered):
            self._layout.removeWidget(widget)
            self._layout.insertWidget(first + offset, widget)
        # Given its parent last, its controls would come last on Tab: they follow the banners'.
        banner_stops = tab_stops(self.attention)
        if banner_stops:
            chain_after(banner_stops[-1], tab_stops(section))
        section.setVisible(key == self._shown)

    def on_section_shown(self, listener: Callable[[], object]) -> None:
        """Call `listener` each time another section shows."""
        self._listeners.append(listener)

    def show_section(self, key: str) -> None:
        """Show the section `key` (an unknown key: the current run), scrolled to the top."""
        # `in` narrows the key to a `CloudSection` (the dictionary's keys).
        shown: CloudSection = key if key in self._sections else RUN_SECTION
        self._shown = shown
        for name, section in self._sections.items():
            section.setVisible(name == shown)
        self.verticalScrollBar().setValue(0)
        self.refresh()
        for listener in list(self._listeners):
            listener()

    def check_now(self) -> None:
        """Check the runs and the results now (another area added a job that may have results)."""
        self._models.poll.refresh_now()

    @override
    def showEvent(self, event: QShowEvent) -> None:
        """Ask again whether the Runpod key is set (it may have been stored in Settings meanwhile).

        While what the key may do is not known (a key stored meanwhile, or a probe that failed),
        it is probed again.
        """
        key = self._models.key
        key.check()
        if key.access.access is None:
            key.check_access()
        super().showEvent(event)

    def open_start(self) -> None:
        """Open the start dialog (it plans at once)."""
        self._models.start.show_dialog()
        self.start_dialog.open()
