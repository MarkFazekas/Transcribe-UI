"""Display data of the start dialog's GPUs and of the wait for a machine (plans/secure-gpus.md §7, part A4).

Qt-free. The GPUs, their order, figures and which is required come from the backend's plan
(`LaunchPlan.gpu_options`); only presentation is decided here: the texts of a row, the mark of a
speed that is not measured with its line below the grid, the lines that explain the order, and
the wait for a machine in whole hours within the backend's bounds (architect, 2026-11-30).
"""

import math
from dataclasses import dataclass

from transcribe_ui.gui.cloud.constants import WAIT_STEP_S
from transcribe_ui.gui.cloud.display import money
from transcribe_ui.i18n.catalog import tr
from transcribe_ui.i18n.formats import format_number
from transcribe_ui.runpod.classes import SpeedSource
from transcribe_ui.runs.classes import GpuOption, LaunchPlan, WaitBounds


@dataclass(frozen=True)
class GpuRow:
    """One GPU of the start dialog's grid."""

    gpu_type_id: str
    name: str
    # Its memory ("24 GB"), price per hour, cost of 100 h of audio (with its speed's mark), and the
    # cost range of the jobs being started on it.
    memory: str
    price: str
    per_hundred_hours: str
    jobs_cost: str
    checked: bool
    # The cheapest: always used, so its box is checked and cannot be changed.
    required: bool


def _marked(cost: str, source: SpeedSource) -> str:
    """Return the cost of 100 h of audio with the mark of its speed's source (none for a measured speed)."""
    if source == "article":
        return tr("{cost}*").format(cost=cost)
    if source == "derived":
        return tr("{cost} (rough)").format(cost=cost)
    return cost


def _row(option: GpuOption) -> GpuRow:
    per_hundred = _marked(money(option.per_hundred_hours_usd), option.speed_source)
    jobs = option.cost
    jobs_range = {"low": money(jobs.low_usd), "high": money(jobs.high_usd)}
    return GpuRow(
        gpu_type_id=option.gpu_type_id,
        name=option.name,
        memory=tr("{size} GB").format(size=format_number(option.vram_gb)),
        price=tr("{price}/h").format(price=money(option.price_per_hour_usd)),
        per_hundred_hours=tr("100 h of audio ≈ {cost}").format(cost=per_hundred),
        jobs_cost=tr("These jobs: {low} to {high}").format_map(jobs_range),
        checked=option.checked,
        required=option.required,
    )


def gpu_rows(plan: LaunchPlan) -> tuple[GpuRow, ...]:
    """Return the plan's GPUs as the grid shows them, in the plan's order (the cheapest per 100 h of audio first)."""
    return tuple(_row(option) for option in plan.gpu_options)


def gpu_notes(plan: LaunchPlan) -> tuple[str, ...]:
    """Return the lines below the grid: one per speed mark shown, then how the order and the start work."""
    sources = {option.speed_source for option in plan.gpu_options}
    marks = (
        ("article", tr("* Speed from Runpod's measurements, not yet measured by this app.")),
        (
            "derived",
            tr(
                "(rough) Speed estimated from similar GPUs, a rough estimate; it decides this GPU's place in the order."
            ),
        ),
    )
    shown = [line for source, line in marks if source in sources]
    shown.append(tr("Ordered by the cost of 100 h of audio; the cheapest is always used."))
    shown.append(
        tr(
            "The machine starts on the first free GPU from the top; if none is free, it waits for all the checked "
            "GPUs and takes the first that frees up.",
        ),
    )
    return tuple(shown)


def wait_hours(bounds: WaitBounds) -> tuple[int, int]:
    """Return the least and the most whole hours of waiting for a machine within the backend's bounds."""
    least = max(1, math.ceil(bounds.min_s / WAIT_STEP_S))
    most = max(least, bounds.max_s // WAIT_STEP_S)
    return least, most


def hours_of(seconds: int, bounds: WaitBounds) -> int:
    """Return a wait in seconds as whole hours (rounded) within `wait_hours`."""
    least, most = wait_hours(bounds)
    return min(most, max(least, round(seconds / WAIT_STEP_S)))
