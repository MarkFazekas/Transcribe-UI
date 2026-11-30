"""What the main window and the areas share: the executor, the bus and the shared view-models."""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from transcribe_ui.api.backend import Backend
from transcribe_ui.api.classes import AppearanceChoice
from transcribe_ui.gui.activity import Activity
from transcribe_ui.gui.bridge import QtExecutor
from transcribe_ui.gui.closing import QuitNow
from transcribe_ui.gui.job_names import JobNames
from transcribe_ui.gui.runpod_access import RunpodAccess
from transcribe_ui.gui.selection.saving import AfterRelease, at_once
from transcribe_ui.gui.settings.restart import RestartRequest
from transcribe_ui.gui.signals import GuiSignals, StartupHooks
from transcribe_ui.gui.writer_lock import WriterLockGate
from transcribe_ui.i18n.constants import DEFAULT_LANGUAGE, Language

# Paints the GUI in the scheme and tint of the appearance settings (`gui/appearance.py`).
type ApplyAppearance = Callable[[AppearanceChoice], None]


def _never_active() -> bool:
    return False


def _keep_appearance(_choice: AppearanceChoice) -> None:
    """Default of `apply_appearance`: the window keeps the platform's look (tests without `run_gui`)."""


@dataclass
class GuiContext:
    """What the window and the areas share."""

    executor: QtExecutor
    signals: GuiSignals
    hooks: StartupHooks
    activity: Activity
    lock: WriterLockGate
    # Folder of the GUI log ("Open log folder").
    log_dir: Path
    quit_now: QuitNow = field(default_factory=QuitNow)
    # Whether a run is not final (the cloud page sets it); the close question then adds the cloud note.
    run_active: Callable[[], bool] = _never_active
    # Whether the GUI starts again once the window closed (after a language change).
    restart: RestartRequest = field(default_factory=RestartRequest)
    # The language the `system` setting shows, from the OS language read once at start-up.
    system_language: Language = DEFAULT_LANGUAGE
    # Paints the GUI in the scheme of the `appearance` setting (`gui/appearance.py`; set by `run_gui`).
    apply_appearance: ApplyAppearance = _keep_appearance
    # Runs a callback once the check (step 2) lets go of a job, for Save selection (set by the check page).
    after_release: AfterRelease = at_once
    # The names of this computer's jobs the window has seen, for texts that only have a job's id.
    job_names: JobNames = field(default_factory=JobNames)
    # What the stored Runpod key may do (read-only: watch-only mode); shared by the Cloud page and Settings.
    runpod_access: RunpodAccess = field(init=False)

    def __post_init__(self) -> None:
        """Create the shared Runpod key access over the executor."""
        self.runpod_access = RunpodAccess(self.executor)


def build_context(
    backend: Backend,
    quit_now: QuitNow | None = None,
    system_language: Language = DEFAULT_LANGUAGE,
    apply_appearance: ApplyAppearance = _keep_appearance,
) -> GuiContext:
    """Return the executor, the bus and the shared view-models of a window over `backend`."""
    executor = QtExecutor(backend)
    return GuiContext(
        executor=executor,
        signals=GuiSignals(),
        hooks=StartupHooks(),
        activity=Activity(executor),
        lock=WriterLockGate(executor),
        log_dir=backend.log_dir,
        quit_now=QuitNow() if quit_now is None else quit_now,
        system_language=system_language,
        apply_appearance=apply_appearance,
    )
