"""A batch's default name, `YYYYMMDD_<folder>`, shown while the user gave none (architecture §3.3 "Names").

The default is the batch's local creation date (from its id, `batch_YYYYMMDD_...`) and the name of
the folder its files were chosen in (its scan root): `20261127_Videos`. A drive or share root
gives its drive letter or share name, `/` the date alone. It always passes `BatchName`, so the
GUI and the CLI can send it back as it is: a character a name may not hold (a control character,
a line or paragraph separator, an invisible format character) becomes a space, and a long
folder's name is cut so the name keeps to `BATCH_NAME_LENGTH`.
"""

import unicodedata
from pathlib import PurePath, PurePosixPath, PureWindowsPath
from typing import Literal

from transcribe_ui.batches.constants import BATCH_ID_DATE_LENGTH, BATCH_ID_PREFIX, NAME_SEPARATOR
from transcribe_ui.state.constants import BATCH_NAME_LENGTH, BATCH_NAME_REFUSED_CATEGORIES


def folder_name(scan_root: str, path_flavor: Literal["windows", "posix"]) -> str:
    """Return the name of the scan folder: its last part, a root's drive letter or share name, or ""."""
    path: PurePath = PureWindowsPath(scan_root) if path_flavor == "windows" else PurePosixPath(scan_root)
    if path.name:
        return path.name
    # `D:\\` -> `D`; `\\\\server\\share\\` -> `share`; `/` -> "".
    drive = path.drive.rstrip(r":\/").replace("\\", "/")
    return drive.rsplit("/", 1)[-1]


def _shown(character: str) -> str:
    return " " if unicodedata.category(character) in BATCH_NAME_REFUSED_CATEGORIES else character


def default_name(batch_id: str, folder: str) -> str:
    """Return the default name of a batch: its creation date, then its folder's name (`20261127_Videos`)."""
    date = batch_id.removeprefix(BATCH_ID_PREFIX)[:BATCH_ID_DATE_LENGTH]
    room = BATCH_NAME_LENGTH - len(date) - len(NAME_SEPARATOR)
    cleaned = "".join(map(_shown, folder)).strip()
    shown = cleaned[:room].strip()
    return f"{date}{NAME_SEPARATOR}{shown}" if shown else date
