"""Puts the Cloud area into the window: the page, the status bar line, the bus and the start-up checks.

Start-up (plan m6 §1 "Start-up sequence", `gui/cloud/startup.py`): the run list, then whether a
Runpod key is set and, with one, `reconcile_cloud`; then `refresh_status` with or without the key.
A change of jobs elsewhere starts the poll again if it stopped. The close question learns from
the run list whether a run is not final.
"""

from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING

from transcribe_ui.gui.cloud.area import build_models
from transcribe_ui.gui.cloud.constants import DELETE_UNKNOWN_SIGNAL, MACHINES_SECTION
from transcribe_ui.gui.cloud.outlet import CloudWindowOutlet
from transcribe_ui.gui.cloud.ports import Clock, TimerFactory
from transcribe_ui.gui.cloud.startup import register_startup
from transcribe_ui.gui.cloud.status_view import StatusLine
from transcribe_ui.gui.cloud.timers import QtTimer
from transcribe_ui.gui.cloud.view import CloudPage, PageCallbacks
from transcribe_ui.gui.constants import PAGE_CLOUD
from transcribe_ui.gui.texts import page_title

if TYPE_CHECKING:
    from transcribe_ui.gui.cloud.area import CloudModels
    from transcribe_ui.gui.shell import MainWindow


def utc_now() -> datetime:
    """Return the current moment in UTC (the countdown's clock)."""
    return datetime.now(UTC)


def _retry_checks(models: "CloudModels") -> None:
    """Retry of a failed check: the cloud machines (only with a Runpod key), then the runs and results."""
    if not models.key.missing:
        models.machines.check()
    models.poll.refresh_now()


def install_cloud(window: "MainWindow", timers: TimerFactory | None = None, clock: Clock = utc_now) -> CloudPage:
    """Register the Cloud page and its status bar line, connect the bus, add the start-up checks."""
    context = window.context
    outlet = CloudWindowOutlet(window)
    make_timer = partial(QtTimer, parent=window) if timers is None else timers
    models = build_models(context.executor, outlet, make_timer, context.runpod_access)
    callbacks = PageCallbacks(
        open_job=context.signals.open_job.emit,
        open_download=outlet.open_download,
        delete_unknown=partial(outlet.emit, DELETE_UNKNOWN_SIGNAL),
        fix=outlet.fix,
        retry_checks=partial(_retry_checks, models),
        open_machines=partial(context.signals.open_cloud.emit, MACHINES_SECTION),
    )
    page = CloudPage(models, callbacks, clock, window)
    window.pages.add_page(PAGE_CLOUD, page_title(PAGE_CLOUD), page, needs_database=True)
    line = StatusLine(models, clock, outlet.follow_link, window)
    window.statusBar().addPermanentWidget(line, 1)
    signals = context.signals
    window.connect_handler("start_transcription", page.open_start)
    signals.plan_invalidated.connect(models.start.plan_again)
    signals.runs_changed.connect(models.runs.on_runs_changed)
    signals.batches_changed.connect(models.on_batches_changed)
    register_startup(context.hooks, models)
    context.run_active = models.runs.run_active
    return page
