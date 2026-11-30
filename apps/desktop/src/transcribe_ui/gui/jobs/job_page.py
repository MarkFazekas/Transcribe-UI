"""The job page: one job at one of its five steps (plan m8 §M8.14, §M8.15; architecture §3.1 "GUI").

The job's header and the page of the step shown: the job's table for steps 1 and 4
(`JobDetailsView`), the check and the upload, which the review area adds, and the download,
which the download area adds. Its step header goes to the window's step bar. The navigator
(`gui/jobs/navigator.py`) says which step shows and what Back and the primary do; the page
decides nothing. The jobs list is the navigation's Jobs entry, so the page has no button of
its own to it.
"""

from collections.abc import Callable
from typing import override

from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import QVBoxLayout, QWidget

from transcribe_ui.gui.action_bar import ActionBar, OnPress
from transcribe_ui.gui.activity import ActivityEntry
from transcribe_ui.gui.jobs.details import JobButtons, JobDetailsView, split_buttons, step_buttons
from transcribe_ui.gui.jobs.header import JobHeaderView, OnRename
from transcribe_ui.gui.jobs.navigator import JobNavigator, flow_actions
from transcribe_ui.gui.jobs.viewmodel import JobPageModel
from transcribe_ui.gui.jobs.widgets import ErrorBanner
from transcribe_ui.gui.stacks import PageStack, hidden_height_for_width
from transcribe_ui.gui.steps.constants import StepKey
from transcribe_ui.gui.steps.flow import JobFlow, StepActions
from transcribe_ui.gui.steps.view import StepHeader


class StepPage(QWidget):
    """A page of a step another area adds to the job page (the check, the upload, the download), ending in its action row."""

    action_bar: ActionBar

    def show_step(self, batch_id: str, actions: StepActions, *, entered: bool) -> None:
        """Show the job `batch_id` with the flow's Back and primary; `entered`: the user just came to the step."""
        raise NotImplementedError

    def shows_entry(self, entry: ActivityEntry) -> bool:  # noqa: ARG002 -- a page that shows one overrides it
        """Return whether the page shows the activity entry itself (the panel then hides its row); by default none."""
        return False

    def forget_job(self, batch_id: str) -> None:
        """The job `batch_id` was deleted: drop what the page keeps of it; by default nothing."""

    def show_job_buttons(self, buttons: JobButtons, on_press: OnPress) -> None:
        """Show the job's own buttons of the step (`STEP_BUTTONS`); a click calls `on_press` with the button's key.

        By default only those kept apart (Delete, the cleanups): the page's own group has its own buttons.
        """
        _others, destructive = split_buttons(buttons)
        self.action_bar.destructive.show_buttons(destructive, on_press)

    @override
    def heightForWidth(self, width: int) -> int:
        """Return the page's height for `width`; none while another step shows (`gui/stacks.py`)."""
        return hidden_height_for_width(self, super().heightForWidth(width))


class StepStack(PageStack):
    """The page of the step shown: the job's table (steps 1, 4) or a page another area adds (sized by it alone)."""

    def __init__(self, model: JobPageModel, parent: QWidget) -> None:
        """Start with the job's table."""
        super().__init__(parent)
        self._model = model
        self.details = JobDetailsView(model, self)
        self.add_page(self.details)
        self.pages: dict[StepKey, StepPage] = {}
        # Told each time the activity entries the shown page shows itself may have changed (`shows_entry`).
        self.focus_listeners: list[Callable[[], object]] = []
        # Whether the stack was visible, the page it showed and its job, when the listeners were last told.
        self._focus: tuple[bool, int, str | None] | None = None

    def add_step_page(self, step: StepKey, page: StepPage) -> None:
        """Show `page` for `step` instead of the job's table."""
        self.pages[step] = page
        self.add_page(page)

    def show_page(self, page: QWidget) -> None:
        """Show `page` (the job's table or a step page)."""
        self.setCurrentWidget(page)
        self._focus_moved()

    def shows_entry(self, entry: ActivityEntry) -> bool:
        """Return whether the step page shown shows the activity entry itself (its job's upload or download)."""
        shown = self.currentWidget()
        return self.isVisible() and isinstance(shown, StepPage) and shown.shows_entry(entry)

    @override
    def showEvent(self, event: QShowEvent) -> None:
        """Back on the job page: the step page shows its activity entries again."""
        super().showEvent(event)
        if not event.spontaneous():
            self._focus_moved()

    @override
    def hideEvent(self, event: QHideEvent) -> None:
        """The job page was left: the activity panel shows every entry again."""
        super().hideEvent(event)
        if not event.spontaneous():
            self._focus_moved()

    def _focus_moved(self) -> None:
        # Told only when what the stack shows changed: a reload of the same step tells nobody.
        shown = id(self.currentWidget())
        focus = (self.isVisible(), shown, self._model.batch_id)
        if focus == self._focus:
            return
        self._focus = focus
        for listener in list(self.focus_listeners):
            listener()


class JobPageView(QWidget):
    """One job at one of its steps: the job's header, the step's page; its step header goes to the step bar.

    Steps 1 and 4 are the job's table (`JobDetailsView`); the review area adds the check and the
    upload pages, the download area the download (`add_step_page`). The navigator
    (`gui/jobs/navigator.py`) says which step shows.
    """

    def __init__(
        self,
        model: JobPageModel,
        navigator: JobNavigator,
        on_rename: OnRename,
        parent: QWidget | None = None,
    ) -> None:
        """Bind to `model` and `navigator`; Rename calls `on_rename` (`JobCommands.rename`)."""
        super().__init__(parent)
        self.model = model
        self.navigator = navigator
        layout = QVBoxLayout(self)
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
        """Return the job's table with its action row (steps 1 and 4)."""
        return self.stack.details

    @property
    def pages(self) -> dict[StepKey, StepPage]:
        """Return the pages other areas added, by step."""
        return self.stack.pages

    @property
    def action_bar(self) -> ActionBar:
        """Return the action row of the step shown."""
        shown = self.stack.currentWidget()
        return shown.action_bar if isinstance(shown, StepPage) else self.details.action_bar

    def add_step_page(self, step: StepKey, page: StepPage) -> None:
        """Show `page` for `step` (the check, the upload, the download) instead of the job's table."""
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
            self.stack.show_page(self.details)
        else:
            page.show_step(self.model.batch_id or "", actions, entered=entered)
            primary = actions.primary
            primary_key = None if primary is None else primary.key
            buttons = step_buttons(self.model.buttons, step, primary_key)
            page.show_job_buttons(buttons, self.model.press)
            self.stack.show_page(page)
        for listener in list(self._listeners):
            listener()

    @override
    def hideEvent(self, event: QHideEvent) -> None:
        """The user left the job page: opening the shown step again enters it again."""
        super().hideEvent(event)
        if not event.spontaneous():
            self.navigator.leave()
