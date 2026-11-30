"""The job flow: which step is current, which steps can be opened, the one next step and Back (plan m8 §M8.14).

Qt-free; the single source of the step bar, the sidebar's steps of the open job and every step
page's action row. It renders the backend's `BatchSummary` (its `stage`, `actions` and labels)
and what only the window knows (whether a cloud run is live, whether this window uploads the
job now); it decides nothing the backend decides.

The state table (architecture §3.1 "Job flow"; "r" = can be opened, read only):

- no job yet: step 1 current, only 1; no primary of the flow (New job's own Create job);
- `composing` (stage `files`): 1; Continue to review on step 1;
- `reviewing` (stage `check`): 1r, 2; Start upload on step 2, Back to 1;
- `uploading` (stage `upload`): 1r, 2r, 3; Resume upload on step 3 unless the upload runs here
  (then none; Stop sits on the left), Back to 2;
- `uploading` with files back in review (stage `check`): 1r, 2, 3r; Resume upload on step 2;
- `ready` (stage `transcription`): 1r to 3r, 4, and 5 while `subtitles_ready`; on step 4 Start
  transcription..., or Open the run while a live run covers the job, or Start disabled with a
  hint while the job `waits_for_current_run`;
- `transcribed` (stage `download`): 1r to 5; Download on step 5;
- `downloaded`, `cleaned`, removed from the cloud (stage `done`): 1r to 5, landing on 5;
- adopted: steps 2 and 3 happened on another computer and cannot be opened; step 5 opens from the
  start (Download on another computer's job adopted it to download it, Q45);
- hidden: as its phase.

A step shown before the current one has Next (to the next step that can be opened) as its
primary; a step after it has none. Step 5, the download page, has Download whenever the job
allows a download (`plan_download`): also for a `ready` job's subtitles so far and to download a
finished job again (requirements Q45). Back is the step before the shown one that can be opened.
"""

from collections.abc import Callable
from dataclasses import dataclass

from transcribe_ui.batches.responses import BatchStage, BatchSummary
from transcribe_ui.gui.steps.constants import (
    ADOPTED_LABEL,
    CHECK_STEP,
    DOWNLOAD_STEP,
    STEPS,
    SUBTITLES_READY_LABEL,
    UPLOAD_STEP,
    StepKey,
    StepState,
)
from transcribe_ui.gui.steps.primaries import Primary, WindowState, current_primary, download_primary
from transcribe_ui.i18n.catalog import tr
from transcribe_ui.i18n.texts import code_text


@dataclass(frozen=True)
class FlowStep:
    """One step of a job: its title, where it stands, and whether it can be opened (else why not)."""

    key: StepKey
    number: int
    title: str
    state: StepState
    reachable: bool
    hint: str


@dataclass(frozen=True)
class StepActions:
    """What the job flow gives a step page's action row: Back and the primary, and what pressing it does."""

    back: Callable[[], object] | None = None
    primary: Primary | None = None
    press: Callable[[], object] | None = None


@dataclass(frozen=True)
class JobFlow:
    """A job's steps, its current step (None: done, past every step) and the primary of its current step."""

    steps: tuple[FlowStep, ...]
    current: StepKey | None
    current_primary: Primary | None
    # The download page's primary: Download while the job allows a download, else None.
    download_primary: Primary | None = None

    @property
    def landing(self) -> StepKey:
        """Return the step the job opens at: its current step, the last one once it is done."""
        return STEPS[-1] if self.current is None else self.current

    def step(self, key: StepKey) -> FlowStep:
        """Return the step `key`."""
        return self.steps[STEPS.index(key)]

    def reachable(self, key: StepKey) -> bool:
        """Return whether the step `key` can be opened."""
        return self.step(key).reachable

    def back(self, shown: StepKey) -> StepKey | None:
        """Return the step Back opens from `shown`: the nearest one before it that can be opened (None: none)."""
        before = STEPS.index(shown)
        earlier = [step.key for step in self._reachable() if step.number <= before]
        return earlier[-1] if earlier else None

    def forward(self, shown: StepKey) -> StepKey | None:
        """Return the nearest step after `shown` that can be opened (None: none)."""
        after = STEPS.index(shown) + 1
        later = [step.key for step in self._reachable() if step.number > after]
        return later[0] if later else None

    def primary(self, shown: StepKey) -> Primary | None:
        """Return the primary of the step page `shown`: the current step's action, Next before it, none after it.

        The check of an upload that stopped (or whose files were checked again) resumes the upload
        itself: its check is what the upload waits for, so one click goes on.
        """
        if shown == DOWNLOAD_STEP:
            return self.download_primary
        resumes = shown == CHECK_STEP and self.current == UPLOAD_STEP
        if shown == self.current or (resumes and _resumes(self.current_primary)):
            return self.current_primary
        current = self.current
        before_current = current is None or _before(shown, current)
        if before_current and self.forward(shown) is not None:
            return Primary("next", tr("Next"))
        return None

    def _reachable(self) -> list[FlowStep]:
        return [step for step in self.steps if step.reachable]


def _resumes(primary: Primary | None) -> bool:
    return primary is not None and primary.key == "resume_upload"


def _before(step: StepKey, other: StepKey) -> bool:
    return STEPS.index(step) < STEPS.index(other)


def _title(key: StepKey) -> str:
    return code_text("batch_stage", key)


def _key_at(index: int) -> StepKey | None:
    """Return the step at `index` (None past the last: done)."""
    return STEPS[index] if index < len(STEPS) else None


def _stage_index(stage: BatchStage | None) -> int:
    """Return the index of the step of `stage`: the first without a job, past the last once `done`."""
    if stage is None:
        return 0
    return STEPS.index(stage) if stage in STEPS else len(STEPS)


def _current_index(summary: BatchSummary | None, window: WindowState) -> int:
    """Return the index of the job's step: the first without a job, past the last once `done`.

    While this window uploads the job, it is at the upload, also before its summary says so.
    """
    index = _stage_index(None if summary is None else summary.stage)
    if summary is not None and window.upload_running:
        return max(index, STEPS.index(UPLOAD_STEP))
    return index


def _unreachable_hint(key: StepKey, summary: BatchSummary | None) -> str:
    """Return why a step cannot be opened ("": it can)."""
    adopted = summary is not None and ADOPTED_LABEL in summary.labels
    if adopted and key in {CHECK_STEP, UPLOAD_STEP}:
        return tr("Done on another computer.")
    hints: dict[StepKey, str] = {
        "files": tr("Available once the job is created."),
        "check": tr("Available after Continue to review."),
        "upload": tr("Available once the upload starts."),
        "transcription": tr("Available after the upload."),
        "download": tr("Available once subtitles are ready."),
    }
    return hints[key]


def _reachable(index: int, current: int, summary: BatchSummary | None) -> bool:
    key = STEPS[index]
    if summary is None:
        return index == 0
    adopted = ADOPTED_LABEL in summary.labels
    if adopted and key in {CHECK_STEP, UPLOAD_STEP}:
        return False
    # An adopted job was taken over to be downloaded: its download opens before its results are read.
    if key == DOWNLOAD_STEP and (adopted or SUBTITLES_READY_LABEL in summary.labels):
        return True
    return index <= current


def _state(index: int, current: int) -> StepState:
    if index < current:
        return "done"
    return "current" if index == current else "upcoming"


def job_flow(summary: BatchSummary | None, window: WindowState | None = None) -> JobFlow:
    """Return the flow of a job (None: a job not created yet) as the window knows it."""
    known = WindowState() if window is None else window
    current = _current_index(summary, known)
    steps = []
    for index, key in enumerate(STEPS):
        reachable = _reachable(index, current, summary)
        steps.append(
            FlowStep(
                key=key,
                number=index + 1,
                title=_title(key),
                state=_state(index, current),
                reachable=reachable,
                hint="" if reachable else _unreachable_hint(key, summary),
            ),
        )
    current_key = _key_at(current)
    primary = current_primary(summary, known, current_key)
    download = None if summary is None else download_primary(summary)
    return JobFlow(tuple(steps), current_key, primary, download)


def _shown_step(index: int, current: int) -> FlowStep:
    """Return the step at `index` of a job at the step `current`, only to show it (it opens nothing)."""
    key = STEPS[index]
    title = _title(key)
    state = _state(index, current)
    return FlowStep(key, index + 1, title, state, reachable=False, hint="")


def stage_flow(stage: BatchStage | None) -> JobFlow:
    """Return the steps of a job at `stage` (None: not created yet) only to show them: none can be opened from it."""
    current = _stage_index(stage)
    indexes = range(len(STEPS))
    steps = tuple(_shown_step(index, current) for index in indexes)
    return JobFlow(steps, _key_at(current), None)
