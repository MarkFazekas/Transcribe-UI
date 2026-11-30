"""The folder the user last chose to scan (requirements T1), kept per computer for every frontend.

`scan_tree` with `remember` writes the scanned folder after a scan that succeeded;
`get_recent_folder` answers it while it still is a folder (an unplugged drive or a network share
that is gone answers None: the frontend then opens where it opens by default). The file is
written atomically and lives apart from the settings.
"""

import json
import logging
import os
from functools import partial
from pathlib import Path

from transcribe_ui.api.ports import RequestContext
from transcribe_ui.discovery.classes import GetRecentFolderRequest, GetRecentFolderResponse
from transcribe_ui.state.constants import RECENT_FOLDER_KEY
from transcribe_ui.state.files import temp_file, with_sharing_retries

logger = logging.getLogger(__name__)


def remember_folder(kept_in: Path, folder: str) -> None:
    """Keep `folder` as the one last chosen (a failed write is logged: the scan itself succeeded)."""
    document = json.dumps({RECENT_FOLDER_KEY: folder}).encode()
    try:
        kept_in.parent.mkdir(parents=True, exist_ok=True)
        with temp_file(kept_in.parent) as (descriptor, temp_path):
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(document)
            with_sharing_retries(partial(temp_path.replace, kept_in))
    except OSError:
        logger.warning("Cannot keep the last chosen folder in %s", kept_in, exc_info=True)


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
