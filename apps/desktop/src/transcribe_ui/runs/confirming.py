"""The confirmations of `launch_worker` (plan m5 §1 "Launch scope fingerprint", plans/secure-gpus.md §7).

`launch_worker` launches only on the plan the user confirmed: it carries the plan's fingerprint
(the scope, the runtime limit, the test mode, the checked GPUs in order and those above the cost
line), and a different one gives `needs_confirmation` (`launch_plan`) again. A checked GPU more
than `COST_CONFIRM_RATIO` (30%) above the cheapest per 100 h of audio asks a second question
(`launch_gpu_cost`, field `confirm_gpu_cost`), every time; with both missing, both are listed, the
plan's first.
"""

import math

from pydantic import JsonValue

from transcribe_ui.api.classes import Confirmation, NeedsConfirmation
from transcribe_ui.runs.classes import GpuOption, LaunchPlan
from transcribe_ui.runs.constants import (
    CONFIRM_FINGERPRINT_FIELD,
    CONFIRM_GPU_COST_FIELD,
    CONFIRMATION_GPU_COST,
    CONFIRMATION_LAUNCH,
    COST_CONFIRM_RATIO,
    PERCENT,
    SECONDS_PER_HOUR,
)


def checked_options(plan: LaunchPlan) -> tuple[GpuOption, ...]:
    """Return the plan's checked GPU options, in its order (the cheapest first)."""
    return tuple(option for option in plan.gpu_options if option.checked)


def confirmation(plan: LaunchPlan, *, changed: bool) -> Confirmation:
    """Return the confirmation of a launch on this plan (`changed`: it differs from the one confirmed).

    Details: the values the message shows, then the whole plan.
    """
    scope = plan.scope
    cost = plan.cost
    unknown = sum(1 for batch in scope.batches if not batch.known)
    hours = scope.pending_duration_s / SECONDS_PER_HOUR
    names = [option.name for option in checked_options(plan)]
    summary = (
        f"Start one worker for {scope.pending_jobs} job(s) in {len(scope.batches)} batch(es), {hours:.1f} h of "
        f"audio, on {', then '.join(names)}; estimated cost {cost.low_usd:.2f}-{cost.high_usd:.2f} USD."
    )
    parts = [summary]
    if unknown:
        parts.append(f"{unknown} of the batches were uploaded from another computer.")
    if changed:
        parts.insert(
            0,
            "The plan changed since it was confirmed (the work, the runtime limit, the test mode, or the GPUs "
            "and their order).",
        )
    return Confirmation(
        code=CONFIRMATION_LAUNCH,
        field=CONFIRM_FINGERPRINT_FIELD,
        set_to=plan.fingerprint,
        message=" ".join(parts),
        details=_plan_details(plan, unknown, changed=changed),
    )


def _plan_details(plan: LaunchPlan, unknown: int, *, changed: bool) -> dict[str, JsonValue]:
    """Return the details of the plan's confirmation: the values its text shows, then the whole plan."""
    scope = plan.scope
    chosen = checked_options(plan)
    gpu_types: list[JsonValue] = []
    gpu_types.extend(option.gpu_type_id for option in chosen)
    gpu_names: list[JsonValue] = []
    gpu_names.extend(option.name for option in chosen)
    return {
        "changed": changed,
        "jobs": scope.pending_jobs,
        "batches": len(scope.batches),
        "unknown_batches": unknown,
        "audio_s": scope.pending_duration_s,
        "cost_low_usd": plan.cost.low_usd,
        "cost_high_usd": plan.cost.high_usd,
        "gpu_types": gpu_types,
        "gpu_names": gpu_names,
        "plan": plan.model_dump(mode="json"),
    }


def gpu_cost_confirmation(plan: LaunchPlan) -> Confirmation | None:
    """Return the cost question of a plan whose checked GPUs include one above the cost ratio (None: none is)."""
    above = [option for option in checked_options(plan) if option.above_cost_ratio]
    if not above:
        return None
    cheapest = plan.gpu_options[0]
    extra = [_extra_percent(option) for option in above]
    ratio_percent = round((COST_CONFIRM_RATIO - 1) * PERCENT)
    names: list[JsonValue] = []
    names.extend(option.name for option in above)
    figures: list[JsonValue] = []
    figures.extend(option.per_hundred_hours_usd for option in above)
    extras: list[JsonValue] = []
    extras.extend(extra)
    details: dict[str, JsonValue] = {
        "gpu_names": names,
        "per_hundred_hours_usd": figures,
        "extra_percent": extras,
        "cheapest_name": cheapest.name,
        "cheapest_per_hundred_hours_usd": cheapest.per_hundred_hours_usd,
        "ratio_percent": ratio_percent,
    }
    return Confirmation(
        code=CONFIRMATION_GPU_COST,
        field=CONFIRM_GPU_COST_FIELD,
        set_to=plan.fingerprint,
        message=_gpu_cost_message(above, extra, cheapest, ratio_percent),
        details=details,
    )


def _extra_percent(option: GpuOption) -> int:
    """Return how many percent above the cheapest the option is, rounded up (just above the line never shows 30)."""
    return math.ceil((option.cost_ratio - 1) * PERCENT)


def _gpu_cost_message(above: list[GpuOption], extra: list[int], cheapest: GpuOption, ratio_percent: int) -> str:
    """Return the English text of the cost question (one GPU, or several with each one's figures)."""
    against = f"against ${cheapest.per_hundred_hours_usd:.2f}"
    if len(above) == 1:
        subject = f"The {above[0].name} costs"
        only = above[0]
        figures = f"${only.per_hundred_hours_usd:.2f}, +{extra[0]}%, {against}"
    else:
        names = [option.name for option in above]
        earlier = ", the ".join(names[:-1])
        subject = f"The {earlier} and the {names[-1]} cost"
        each = [
            f"{option.name} ${option.per_hundred_hours_usd:.2f}, +{percent}%"
            for option, percent in zip(above, extra, strict=True)
        ]
        figures = f"{'; '.join(each)}; {against}"
    return (
        f"{subject} more than {ratio_percent}% above the {cheapest.name} per 100 h of audio ({figures}). The "
        "machine starts on the first free GPU from the top, so a dearer GPU is used only when the ones above it "
        "are not free. Start anyway?"
    )


def launch_confirmations(
    plan: LaunchPlan, fingerprint: str | None, cost_fingerprint: str | None
) -> NeedsConfirmation | None:
    """Return what a launch on this plan still needs confirmed (None: the plan and its cost question are).

    The plan's confirmation comes first; the cost question is listed whenever a checked GPU is above
    the cost ratio and `confirm_gpu_cost` is not this plan's fingerprint.
    """
    asked: list[Confirmation] = []
    if fingerprint != plan.fingerprint:
        asked.append(confirmation(plan, changed=fingerprint is not None))
    cost_question = gpu_cost_confirmation(plan)
    if cost_question is not None and cost_fingerprint != plan.fingerprint:
        asked.append(cost_question)
    if not asked:
        return None
    return NeedsConfirmation(action="launch_worker", confirmations=tuple(asked))
