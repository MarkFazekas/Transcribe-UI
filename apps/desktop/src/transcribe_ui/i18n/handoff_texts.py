"""Texts of a multi-queue run's releases and queued GPUs (plans/secure-gpus.md §5a), for every frontend.

One line per release (`RunProgress.handoffs`), by its reason and state: "RTX PRO 4500 failed its
GPU self-test; the run moved to RTX A5000.", "...; waiting for another GPU.", "...; no other GPU
took over."; and the wait on several GPUs (`RunProgress.queued_gpu_names`).
"""

from collections.abc import Sequence

from transcribe_ui.i18n.catalog import tr
from transcribe_ui.i18n.constants import SEVERAL_GPU_TYPES
from transcribe_ui.runs.responses import RunHandoff


def handoff_text(handoff: RunHandoff) -> str:
    """Return the line of one release: what happened on its GPU, then where the run stands."""
    unknown = tr("an unknown GPU")
    first = _what(handoff.reason, handoff.gpu_name or unknown)
    if handoff.state == "moved":
        moved_to = handoff.moved_to or unknown
        second = tr("the run moved to {gpu}.").format_map({"gpu": moved_to})
    elif handoff.state == "waiting":
        second = tr("waiting for another GPU.")
    else:
        second = tr("no other GPU took over.")
    line = tr("{first}; {second}").format_map({"first": first, "second": second})
    return line[:1].upper() + line[1:]


def _what(reason: str, gpu: str) -> str:
    fields = {"gpu": gpu}
    if reason == "self_test":
        return tr("{gpu} failed its GPU self-test").format_map(fields)
    if reason == "engine_start":
        return tr("{gpu} could not start the transcription engine").format_map(fields)
    if reason == "died":
        return tr("The machine on {gpu} stopped before it was ready").format_map(fields)
    return tr("{gpu} gave the run back").format_map(fields)


def queued_text(gpu_names: Sequence[str]) -> str | None:
    """Return the wait on several GPU types ("queued on 3 GPU types (...)"); None for one or none (today's text)."""
    count = len(gpu_names)
    if count < SEVERAL_GPU_TYPES:
        return None
    fields = {"count": str(count), "names": ", ".join(gpu_names)}
    return tr("Waiting for a machine: queued on {count} GPU types ({names})").format_map(fields)
