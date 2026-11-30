"""The GPUs checked at the last start (plans/secure-gpus.md §7), kept per computer for every frontend.

`launch_worker` with `remember` writes the checked GPU type ids (the cheapest included) once it
answers with a run, whatever its outcome (the user started); a `needs_confirmation` or an error
writes nothing. `get_recent_gpus` answers the stored ids that are still candidates (none stored,
or a file that cannot be read: an empty list), so a frontend can open the start with the same
GPUs checked. It reads only the file and the candidate list of the Runpod port: no database, no
network. The file is written atomically and durably, apart from the settings (request handling
never reads the settings). A failed write is only logged: the launch itself succeeded.
"""

import json
import logging
import os
from functools import partial
from pathlib import Path

from transcribe_ui.api.ports import RequestContext
from transcribe_ui.runs.classes import GetRecentGpusRequest
from transcribe_ui.runs.constants import RECENT_GPUS_KEY, RECENT_GPUS_TEMP_PREFIX
from transcribe_ui.runs.responses import GetRecentGpusResponse
from transcribe_ui.state.files import remove_stale_temp_files, sync_folder, temp_file, with_sharing_retries

logger = logging.getLogger(__name__)


def remember_gpus(kept_in: Path, gpu_types: tuple[str, ...]) -> None:
    """Keep the checked GPU type ids for the next start (a failed write is logged: the launch itself succeeded)."""
    document = json.dumps({RECENT_GPUS_KEY: list(gpu_types)}).encode()
    try:
        _write(kept_in, document)
    except OSError:
        logger.warning("Cannot keep the checked GPUs in %s", kept_in, exc_info=True)


def _write(kept_in: Path, document: bytes) -> None:
    """Write the file atomically and durably, then remove stale temp files of earlier writes.

    Raises:
        OSError: The file could not be written (or a stale temp file not listed).
    """
    data_dir = kept_in.parent
    with temp_file(data_dir, RECENT_GPUS_TEMP_PREFIX) as (descriptor, temp_path):
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(document)
            stream.flush()
            os.fsync(stream.fileno())
        with_sharing_retries(partial(temp_path.replace, kept_in))
    sync_folder(data_dir)
    remove_stale_temp_files(data_dir, RECENT_GPUS_TEMP_PREFIX)


def recent_gpus(kept_in: Path) -> tuple[str, ...]:
    """Return the GPU type ids kept at the last start, in their order (empty for a missing or broken file)."""
    try:
        document = json.loads(kept_in.read_bytes())
    except (OSError, ValueError, RecursionError):  # RecursionError: a corrupt file nested too deep
        return ()
    kept = document.get(RECENT_GPUS_KEY) if isinstance(document, dict) else None
    if not isinstance(kept, list):
        return ()
    return tuple(gpu_type for gpu_type in kept if isinstance(gpu_type, str))


def get_recent_gpus(_request: GetRecentGpusRequest, context: RequestContext) -> GetRecentGpusResponse:
    """Answer the GPUs checked at the last start that are still candidates (an empty list: none kept)."""
    ports = context.ports
    candidates = {candidate.gpu_type_id for candidate in ports.runpod.gpus}
    kept = recent_gpus(ports.state.paths.recent_gpus_file)
    shown = dict.fromkeys(gpu_type for gpu_type in kept if gpu_type in candidates)
    return GetRecentGpusResponse(gpu_types=tuple(shown))
