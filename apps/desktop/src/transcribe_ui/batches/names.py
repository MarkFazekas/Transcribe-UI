"""A batch's name, shown instead of its id: the user's, or the default `YYYYMMDD_<folder>` (§3.3).

The default is the batch's local creation date (from its id, `batch_YYYYMMDD_...`) and the name
of the folder its files were chosen in (its scan root): `20261127_Videos`. A drive or share root
gives its drive letter or share name, `/` the date alone. The name the user gave (`rename_batch`)
replaces it; an empty name gives the default back.
"""

from datetime import datetime
from pathlib import PurePath, PurePosixPath, PureWindowsPath
from typing import Literal

from transcribe_ui.batches.constants import BATCH_ID_DATE, NAME_DATE_FORMAT, NAME_SEPARATOR
from transcribe_ui.batches.payloads import BatchPayload
from transcribe_ui.state.models import BatchRow


def folder_name(scan_root: str, path_flavor: Literal["windows", "posix"]) -> str:
    """Return the name of the scan folder: its last part, a root's drive letter or share name, or ""."""
    path: PurePath = PureWindowsPath(scan_root) if path_flavor == "windows" else PurePosixPath(scan_root)
    if path.name:
        return path.name
    # `D:\\` -> `D`; `\\\\server\\share\\` -> `share`; `/` -> "".
    drive = path.drive.rstrip(r":\/").replace("\\", "/")
    return drive.rsplit("/", 1)[-1]


def default_name(batch_id: str, created_at: datetime, folder: str) -> str:
    """Return the default name of a batch: its creation date, then its folder's name (`20261127_Videos`)."""
    found = BATCH_ID_DATE.match(batch_id)
    date = found.group(1) if found else created_at.strftime(NAME_DATE_FORMAT)
    return f"{date}{NAME_SEPARATOR}{folder}" if folder else date


def batch_name(row: BatchRow, payload: BatchPayload) -> str:
    """Return the name a batch is shown with: the user's, else its default name."""
    if row.name:
        return row.name
    return default_name(row.batch_id, row.created_at, folder_name(payload.scan_root, payload.path_flavor))
