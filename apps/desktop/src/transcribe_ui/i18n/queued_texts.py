"""Texts of a multi-queue run's failed GPUs and queued GPUs (plans/secure-gpus.md §5a), for every frontend.

One line per GPU that failed before any pod claimed the run (`RunProgress.failed_gpus`): "RTX PRO
4500 failed its GPU self-test.", "... could not start the transcription engine."; and the wait on
several GPUs (`RunProgress.queued_gpu_names`).
"""

from collections.abc import Sequence

from transcribe_contracts.constants import POD_FAILURE_ENGINE_START, POD_FAILURE_SELF_TEST
from transcribe_ui.i18n.catalog import tr
from transcribe_ui.i18n.constants import SEVERAL_GPU_TYPES
from transcribe_ui.runs.responses import FailedGpu


def failed_gpu_text(failed: FailedGpu) -> str:
    """Return the line of one failed GPU, by why it failed (an unknown reason generically)."""
    fields = {"gpu": failed.gpu_name or tr("an unknown GPU")}
    if failed.reason == POD_FAILURE_SELF_TEST:
        line = tr("{gpu} failed its GPU self-test.").format_map(fields)
    elif failed.reason == POD_FAILURE_ENGINE_START:
        line = tr("{gpu} could not start the transcription engine.").format_map(fields)
    else:
        line = tr("{gpu} could not work on the run.").format_map(fields)
    return line[:1].upper() + line[1:]


def queued_text(gpu_names: Sequence[str]) -> str | None:
    """Return the wait on several GPU types ("queued on 3 GPU types (...)"); None for one or none (today's text)."""
    count = len(gpu_names)
    if count < SEVERAL_GPU_TYPES:
        return None
    fields = {"count": str(count), "names": ", ".join(gpu_names)}
    return tr("Waiting for a machine: queued on {count} GPU types ({names})").format_map(fields)
