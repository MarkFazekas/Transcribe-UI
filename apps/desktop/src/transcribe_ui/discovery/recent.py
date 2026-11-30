"""The folder the user last chose to scan (requirements T1), kept per computer for every frontend.

`scan_tree` with `remember` writes the scanned folder after a scan that succeeded;
`get_recent_folder` answers it while it still is a folder (an unplugged drive or a network share
that is gone answers None: the frontend then opens where it opens by default). The file is
written atomically and durably (as the settings file) and lives apart from the settings. A
frontend asks off its UI thread: a check of a network share that is gone can take a while.
"""

import json
import logging
import os
from functools import partial
from pathlib import Path

from transcribe_ui.api.ports import RequestContext
from transcribe_ui.discovery.classes import GetRecentFolderRequest, GetRecentFolderResponse
from transcribe_ui.discovery.constants import RECENT_FOLDER_KEY, RECENT_TEMP_PREFIX
from transcribe_ui.state.files import remove_stale_temp_files, sync_folder, temp_file, with_sharing_retries

logger = logging.getLogger(__name__)


def remember_folder(kept_in: Path, folder: str) -> None:
    """Keep `folder` as the one last chosen (a failed write is logged: the scan itself succeeded)."""
    document = json.dumps({RECENT_FOLDER_KEY: folder}).encode()
    data_dir = kept_in.parent
    try:
        with temp_file(data_dir, RECENT_TEMP_PREFIX) as (descriptor, temp_path):
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(document)
                stream.flush()
                os.fsync(stream.fileno())
            with_sharing_retries(partial(temp_path.replace, kept_in))
        sync_folder(data_dir)
    except OSError:
        logger.warning("Cannot keep the last chosen folder in %s", kept_in, exc_info=True)
    remove_stale_temp_files(data_dir, RECENT_TEMP_PREFIX)


def recent_folder(kept_in: Path) -> str | None:
    """Return the folder last chosen while it still is a folder, else None (also for a missing or broken file)."""
    try:
        document = json.loads(kept_in.read_bytes())
    except (OSError, ValueError):
        return None
    folder = document.get(RECENT_FOLDER_KEY) if isinstance(document, dict) else None
    if not isinstance(folder, str):
        return None
    try:
        found = Path(folder).is_dir()
    except OSError:
        found = False
    return folder if found else None


def get_recent_folder(_request: GetRecentFolderRequest, context: RequestContext) -> GetRecentFolderResponse:
    """Answer the folder last chosen to scan, while it still is a folder (None otherwise)."""
    return GetRecentFolderResponse(folder=recent_folder(context.ports.state.paths.recent_folder_file))
