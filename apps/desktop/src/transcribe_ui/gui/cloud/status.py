"""The window's status bar line: the cloud run, the machines and the cloud's checks (plan m6 §1 "Layout").

Qt-free. Each item links back to where it is shown: the run (its stage and the remaining time,
counted down) to the Cloud page, a cloud machine that needs attention to the cloud machines, a
failed check of the cloud to the Cloud page. The jobs' long steps show in the activity panel and
on their step pages only, not here (requirements Q46: one progress per view).
"""

from dataclasses import dataclass
from datetime import datetime

from transcribe_ui.gui.cloud.area import CloudModels
from transcribe_ui.gui.cloud.constants import StatusTarget
from transcribe_ui.gui.cloud.display import countdown_text, is_final
from transcribe_ui.gui.cloud.runs import RunList
from transcribe_ui.i18n.catalog import tr
from transcribe_ui.i18n.texts import code_text


@dataclass(frozen=True)
class StatusItem:
    """One linked item of the status bar line."""

    text: str
    target: StatusTarget


def _run_item(runs: RunList, now: datetime) -> StatusItem | None:
    current = runs.current
    if current is None or is_final(current):
        return None
    stage = code_text("run_stage", current.stage)
    remaining = countdown_text(current.estimated_finish_at, now, measured=current.remaining_measured)
    text = tr("Cloud: {stage}").format(stage=stage)
    if remaining:
        text = tr("Cloud: {stage}, {remaining}").format(stage=stage, remaining=remaining)
    return StatusItem(text, "cloud")


def status_items(models: CloudModels, now: datetime) -> tuple[StatusItem, ...]:
    """Return the status bar's items: the run, the machines' attention, a failed check.

    A failed check is one of the machines (only with a Runpod key), or one of the runs that the next
    check does not simply retry.
    """
    machines = models.machines
    found: list[StatusItem] = []
    run = _run_item(models.runs, now)
    if run is not None:
        found.append(run)
    if machines.attention:
        found.append(StatusItem(tr("A cloud machine needs attention"), "machines"))
    if models.machines_error() is not None or models.poll.shown_error() is not None:
        found.append(StatusItem(tr("The cloud could not be checked"), "cloud"))
    return tuple(found)
