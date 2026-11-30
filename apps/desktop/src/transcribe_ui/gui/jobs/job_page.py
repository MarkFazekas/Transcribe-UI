"""The job page: one job at one of its five steps (plan m8 §M8.14; architecture §3.1 "GUI").

All jobs, the job's header, and the page of the step shown: the job's table for steps 1, 4 and 5
(`JobDetailsView`), the check and the upload, which the review area adds. Its step header goes
to the window's step bar. The navigator (`gui/jobs/navigator.py`) says which step shows and what
Back and the primary do; the page decides nothing.
"""

from collections.abc import Callable
from typing import override

from PySide6.QtCore import Qt
from PySide6.QtGui import QHideEvent
from PySide6.QtWidgets import QPushButton, QStackedWidget, QVBoxLayout, QWidget

from transcribe_ui.gui.action_bar import ActionBar
from transcribe_ui.gui.jobs.details import JobDetailsView
from transcribe_ui.gui.jobs.header import JobHeaderView, OnRename
from transcribe_ui.gui.jobs.navigator import JobNavigator, flow_actions
from transcribe_ui.gui.jobs.viewmodel import JobPageModel
from transcribe_ui.gui.jobs.widgets import ErrorBanner
from transcribe_ui.gui.steps.constants import StepKey
from transcribe_ui.gui.steps.flow import JobFlow, StepActions
from transcribe_ui.gui.steps.view import StepHeader
from transcribe_ui.i18n.catalog import tr


class StepPage(QWidget):
    """A page of a step the review area adds to the job page (the check, the upload), ending in its action row."""

    action_bar: ActionBar

    def show_step(self, batch_id: str, actions: StepActions, *, entered: bool) -> None:
        """Show the job `batch_id` with the flow's Back and primary; `entered`: the user just came to the step."""
        raise NotImplementedError


class StepStack(QStackedWidget):
    """The page of the step shown: the job's table (steps 1, 4, 5) or a page the review area adds."""

    def __init__(self, model: JobPageModel, parent: QWidget) -> None:
        """Start with the job's table."""
        super().__init__(parent)
        self.details = JobDetailsView(model, self)
        self.addWidget(self.details)
        self.pages: dict[StepKey, StepPage] = {}

    def add_step_page(self, step: StepKey, page: StepPage) -> None:
        """Show `page` for `step` instead of the job's table."""
        self.pages[step] = page
        self.addWidget(page)


class JobPageView(QWidget):
    """One job at one of its steps: All jobs, the job's header, the step's page; its step header goes to the step bar.

    Steps 1, 4 and 5 are the job's table (`JobDetailsView`); the review area adds the check and the
    upload pages (`add_step_page`). The navigator (`gui/jobs/navigator.py`) says which step shows.
    """

    def __init__(
        self,
        model: JobPageModel,
        navigator: JobNavigator,
        callbacks: tuple[Callable[[], object], OnRename],
        parent: QWidget | None = None,
    ) -> None:
        """Bind to `model` and `navigator`; `callbacks`: "All jobs" and Rename (`JobCommands.rename`)."""
        super().__init__(parent)
        on_back, on_rename = callbacks
        self.model = model
        self.navigator = navigator
        layout = QVBoxLayout(self)
        all_jobs = QPushButton(tr("All jobs"), self)
        all_jobs.clicked.connect(on_back)
        layout.addWidget(all_jobs, 0, Qt.AlignmentFlag.AlignLeft)
        self.header = JobHeaderView(on_rename, self)
        self.banner = ErrorBanner(model.reload, self)
        self.stack = StepStack(model, self)
        for widget in (self.header, self.banner, self.stack):
            layout.addWidget(widget, 1 if widget is self.stack else 0)
        self.steps = StepHeader(self, navigator.go)
        # Told each time the page shows a step (the navigation selects it).
        self._listeners: list[Callable[[], object]] = []
        navigator.view = self
        model.subscribe(self.refresh)
        self.refresh()

    @property
    def details(self) -> JobDetailsView:
        """Return the job's table (steps 1, 4 and 5)."""
        return self.stack.details

    @property
    def pages(self) -> dict[StepKey, StepPage]:
        """Return the pages the review area added, by step."""
        return self.stack.pages

    @property
    def action_bar(self) -> ActionBar:
        """Return the action row of the step shown."""
        shown = self.stack.currentWidget()
        return shown.action_bar if isinstance(shown, StepPage) else self.details.action_bar

    def add_step_page(self, step: StepKey, page: StepPage) -> None:
        """Show `page` for `step` (the check, the upload) instead of the job's table."""
        self.stack.add_step_page(step, page)

    def on_shown(self, listener: Callable[[], object]) -> None:
        """Call `listener` each time the page shows a step."""
        self._listeners.append(listener)

    def refresh(self) -> None:
        """Show the model's job and error, and the shown step again (its buttons follow the job)."""
        model = self.model
        self.header.show_job(model.header, model.batch_id)
        self.header.show_advice(model.detail)
        self.banner.show_error(model.error)
        self.navigator.refresh()

    def show_step(self, step: StepKey, flow: JobFlow, *, entered: bool) -> None:
        """Show `step` of the job in `flow`: its page, its Back and primary, the step bar."""
        actions = flow_actions(self.navigator, step, flow)
        self.steps.show_flow(flow, step)
        page = self.pages.get(step)
        if page is None:
            self.details.show_step(step, actions)
            self.stack.setCurrentWidget(self.details)
        else:
            page.show_step(self.model.batch_id or "", actions, entered=entered)
            self.stack.setCurrentWidget(page)
        for listener in list(self._listeners):
            listener()

    @override
    def hideEvent(self, event: QHideEvent) -> None:
        """The user left the job page: opening the shown step again enters it again."""
        super().hideEvent(event)
        if not event.spontaneous():
            self.navigator.leave()
