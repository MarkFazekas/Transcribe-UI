"""Golden files: compared byte for byte, regenerated with `UPDATE_SNAPSHOTS=1`.

On a rebase conflict in a golden or snapshot file, regenerate it; never merge it by hand. An
update rewrites only files whose bytes differ, through a temporary file renamed over the old one,
so a test reading a file another xdist worker updates never sees it half written. Updates run
serially (docs/ai/tooling.md): on Windows the rename fails while another process has the file
open.
"""

import os
from pathlib import Path

# Folder of the golden files.
GOLDEN_DIR = Path(__file__).resolve().parent.parent / "golden"
# Folder of the JSON Schema snapshots.
SNAPSHOT_DIR = Path(__file__).resolve().parent.parent / "snapshots"


def updating() -> bool:
    """Return whether golden files and snapshots are being regenerated."""
    return os.environ.get("UPDATE_SNAPSHOTS") == "1"


def assert_matches_file(path: Path, text: str) -> None:
    """Assert the text equals the file's content (written first when updating)."""
    rendered = text.encode("utf-8")
    if updating():
        _write_if_changed(path, rendered)
    assert rendered == path.read_bytes(), f"{path.name} differs; regenerate it with UPDATE_SNAPSHOTS=1"


def _write_if_changed(path: Path, rendered: bytes) -> None:
    """Replace the file with `rendered` unless it holds exactly that (atomically: a reader sees the old or the new)."""
    if path.is_file() and path.read_bytes() == rendered:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_bytes(rendered)
    temporary.replace(path)


def assert_golden(name: str, text: str) -> None:
    """Assert the text equals `golden/<name>`."""
    assert_matches_file(GOLDEN_DIR / name, text)
