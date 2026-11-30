"""The folder last chosen to scan (requirements T1): `scan_tree` with `remember`, then `get_recent_folder`.

Over the seeded backend: a remembered scan keeps its folder, a scan without `remember` does not
replace it, a folder that is gone answers null (the frontend then opens where it opens by
default), and so does an unreadable file. Nothing needs the database.
"""

import json
from pathlib import Path

from support.fakes import seeded_ports
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.classes import Response
from transcribe_ui.discovery.classes import GetRecentFolderResponse, ScanTreeResponse


def _send(backend: Backend, document: dict[str, object]) -> Response:
    return backend.execute_json(json.dumps(document))


def _recent(backend: Backend) -> str | None:
    response = _send(backend, {"action": "get_recent_folder"})
    assert isinstance(response, GetRecentFolderResponse)
    return response.folder


def _scan(backend: Backend, folder: Path, *, remember: bool) -> None:
    response = _send(backend, {"action": "scan_tree", "root": str(folder), "remember": remember})
    assert isinstance(response, ScanTreeResponse)


def test_a_remembered_scan_keeps_its_folder(tmp_path: Path) -> None:
    """The chosen folder comes back; a scan the user did not choose keeps the one before; a gone folder is null."""
    ports = seeded_ports(tmp_path / "state")
    backend = Backend(ports)
    chosen = tmp_path / "Lectures"
    other = tmp_path / "Other"
    chosen.mkdir()
    other.mkdir()
    assert _recent(backend) is None
    _scan(backend, chosen, remember=True)
    _scan(backend, other, remember=False)
    assert _recent(backend) == str(chosen)
    assert not ports.state.paths.database_file.exists()
    chosen.rmdir()
    assert _recent(backend) is None


def test_an_unreadable_file_answers_null(tmp_path: Path) -> None:
    """A broken file is no folder: null, not an error."""
    ports = seeded_ports(tmp_path / "state")
    kept_in = ports.state.paths.recent_folder_file
    kept_in.parent.mkdir(parents=True, exist_ok=True)
    kept_in.write_text("not json", encoding="utf-8")
    assert _recent(Backend(ports)) is None
