"""The stored composition, its careful modes, and the batch confirmations (plan m6 M6.1, M8.9).

`create_batch` and `edit_batch` keep the selection they were sent, and `get_batch` returns it, so
"Edit selection" reopens it; `delete_batch` and `exclude_items` ask first and act once the
confirmation is sent back as every frontend does (each field set to its `set_to`).
"""

import json
from contextlib import closing
from pathlib import Path

import pytest

from support.batch_backend import Document, ids_of, run, run_ok
from support.batches import (
    FILM,
    FIRST_BATCH_ID,
    MEDIA_ROOT,
    PODCAST,
    batch_ports,
    batch_request,
    build_batch_tree,
    composition,
    create_request,
    windows_batch_ports,
)
from support.confirm import confirmed_document
from support.parity import Leg, PortsFactory
from transcribe_ui.batches.classes import ItemLanguages
from transcribe_ui.batches.payloads import BatchPayload
from transcribe_ui.batches.responses import BatchDetail, BatchSelection
from transcribe_ui.discovery.classes import ScanSpec
from transcribe_ui.gui.selection.editing import reopened
from transcribe_ui.gui.selection.targets import TargetModel
from transcribe_ui.state.models import BatchRow

# Job modes.
NORMAL = "normal"
CAREFUL = "careful"
# Languages of the batch.
EN = "en"
HU = "hu"
# The podcast's path in other case and with Windows' separators.
PODCAST_RESPELLED = f"{MEDIA_ROOT}\\AUDIO\\{PODCAST.upper()}"
# The podcast's path as the request spells it on the host.
PODCAST_PATH = f"{MEDIA_ROOT}/Audio/{PODCAST}"


def _own(path: str, *languages: str) -> dict[str, object]:
    """Return an `item_languages` entry: the file's own languages."""
    return {"path": path, "languages": list(languages)}


def _confirmed(leg: Leg, document: str) -> dict[str, object]:
    """Send the request, which must ask; send it again confirmed; return the confirmed answer."""
    asked = run(leg, document)
    assert asked.status == "needs_confirmation", asked
    return run_ok(leg, confirmed_document(document, asked))


def _batch(leg: Leg) -> Document:
    """Return the batch as `get_batch` answers it."""
    batch = run_ok(leg, batch_request("get_batch"))["batch"]
    assert isinstance(batch, dict)
    return batch


def _stored(leg: Leg) -> BatchSelection:
    return BatchSelection.model_validate(_batch(leg)["composition"])


def _selection(leg: Leg, fields: dict[str, object], own: tuple[ItemLanguages, ...] = ()) -> BatchSelection:
    """Return the selection of a request's composition fields (`<root>` replaced), as it is stored.

    The scan options and the operations are kept as the request spells them (the backend resolves
    them again); `own`, the stored `item_languages`, names the files as the scan spells them.
    """
    document = json.loads(leg.document(json.dumps(fields)))
    kept = {key: document[key] for key in ("scan", "operations", "languages")}
    return BatchSelection.model_validate({**kept, "item_languages": own})


@pytest.mark.parametrize(
    ("ports", "own_path"),
    [(batch_ports, PODCAST_PATH), (windows_batch_ports, PODCAST_RESPELLED)],
    ids=["host", "windows-respelled"],
)
def test_create_and_edit_keep_the_composition(tmp_path: Path, ports: PortsFactory, own_path: str) -> None:
    """The created batch returns its selection, an edit replaces it, and the stored one reopens as an edit.

    An `item_languages` entry is stored as the scan spells its file, whatever the request's
    spelling (on Windows CI the request's `<root>/media` mixes separators; here also on Linux).
    """
    with closing(Leg.create(tmp_path / "leg", None, build_batch_tree, ports)) as leg:
        _confirmed(leg, create_request(EN, HU, scan_id=None))
        assert _stored(leg) == _selection(leg, composition(EN, HU))
        edited_fields = composition(EN, paths=(f"{MEDIA_ROOT}/Audio",), item_languages=[_own(own_path, EN)])
        run_ok(leg, json.dumps({"action": "edit_batch", "batch_id": FIRST_BATCH_ID, **edited_fields}))
        stored = _stored(leg)
        scanned = (ItemLanguages(path=_item_path(leg, PODCAST), languages=(EN,)),)
        if own_path == PODCAST_RESPELLED:
            # Not vacuous: the request spells the file otherwise than the scan.
            assert scanned[0].path != own_path
        assert stored == _selection(leg, edited_fields, scanned)
        # "Edit selection": the stored composition sent back as it is gives the same batch again.
        reopened_fields = stored.model_dump(mode="json")
        run_ok(leg, json.dumps({"action": "edit_batch", "batch_id": FIRST_BATCH_ID, **reopened_fields}))
        assert _stored(leg) == stored


def _modes(leg: Leg) -> dict[str, set[str]]:
    """Return each file's job modes, by file name."""
    return {member["name"]: {job["mode"] for job in member["jobs"]} for member in _batch(leg)["items"]}


def _item_path(leg: Leg, name: str) -> str:
    """Return the path a batch item has (as the scan reported it), by file name."""
    paths = [member["path"] for member in _batch(leg)["items"] if member["name"] == name]
    assert len(paths) == 1, paths
    return str(paths[0])


def test_careful_choices_make_careful_jobs(batch_leg: Leg) -> None:
    """M8.9: `careful_paths` makes one file's jobs careful, `careful` every file's; stored, kept by the review."""
    podcast = f"{MEDIA_ROOT}/Audio/{PODCAST}"
    _confirmed(batch_leg, create_request(EN, scan_id=None, careful_paths=[podcast]))
    modes = _modes(batch_leg)
    assert modes.pop(PODCAST) == {CAREFUL}
    assert {frozenset(found) for found in modes.values()} == {frozenset((NORMAL,))}
    # Stored as the scan spells the file: the podcast item's own path.
    assert _stored(batch_leg).careful_paths == (_item_path(batch_leg, PODCAST),)
    every = composition(EN, careful=True, confirm_existing_languages=True)
    run_ok(batch_leg, json.dumps({"action": "edit_batch", "batch_id": FIRST_BATCH_ID, **every}))
    run_ok(batch_leg, batch_request("start_review"))
    run_ok(batch_leg, batch_request("review_batch"))
    assert {frozenset(found) for found in _modes(batch_leg).values()} == {frozenset((CAREFUL,))}
    assert _stored(batch_leg).careful


def _windows_leg(tmp_path: Path) -> Leg:
    """Return a batch leg on Windows' path rule (both separators, names in any case); close it."""
    return Leg.create(tmp_path / "leg", None, build_batch_tree, windows_batch_ports)


def _languages(leg: Leg) -> dict[str, list[str]]:
    """Return each file's job languages, by file name."""
    return {member["name"]: [job["language"] for job in member["jobs"]] for member in _batch(leg)["items"]}


def _no_spec(root: str) -> ScanSpec:
    """A job with a stored composition reopens with its own scan, never the settings' one."""
    pytest.fail(f"a stored composition was expected, not the settings' scan of {root}")


def test_reopened_languages_keep_the_scan_spelling(tmp_path: Path) -> None:
    """Asked with another case and separators on Windows, a file keeps its own languages when the job is reopened.

    "Edit selection" matches the reopened entries to the scanned files exactly, so they are
    stored as the scan spells the files.
    """
    own = [_own(PODCAST_RESPELLED, EN)]
    with closing(_windows_leg(tmp_path)) as leg:
        run_ok(leg, create_request(HU, item_languages=own))
        detail = BatchDetail.model_validate(_batch(leg))
        podcast = _item_path(leg, PODCAST)
    job = reopened(detail, _no_spec)
    targets = TargetModel(lambda: None)
    targets.reset(job.languages, job.own)
    assert (podcast == PODCAST_RESPELLED, targets.of(podcast)) == (False, (EN,))


def test_the_later_of_two_spellings_wins(tmp_path: Path) -> None:
    """Two `item_languages` entries naming one file in other case (Windows): the later one counts, stored once."""
    own = [_own(PODCAST_PATH, EN), _own(PODCAST_RESPELLED, EN, HU)]
    with closing(_windows_leg(tmp_path)) as leg:
        run_ok(leg, create_request(HU, item_languages=own))
        jobs = _languages(leg)[PODCAST]
        stored = [(entry.path, entry.languages) for entry in _stored(leg).item_languages]
        podcast = _item_path(leg, PODCAST)
    assert (jobs, stored) == ([EN, HU], [(podcast, (EN, HU))])


def test_delete_asks_then_deletes(batch_leg: Leg) -> None:
    """`delete_batch` answers with its confirmation (nothing deleted), then deletes once confirmed."""
    _confirmed(batch_leg, create_request(EN, HU))
    asked = run(batch_leg, batch_request("delete_batch"))
    assert asked.status == "needs_confirmation"
    confirmation = asked.confirmations[0]
    assert (confirmation.field, confirmation.set_to, confirmation.details["phase"]) == ("confirm", True, "composing")
    assert run_ok(batch_leg, batch_request("get_batch"))["batch"]
    deleted = run_ok(batch_leg, confirmed_document(batch_request("delete_batch"), asked))
    assert deleted["batch_id"] == FIRST_BATCH_ID
    listed = run_ok(batch_leg, json.dumps({"action": "list_batches", "include_hidden": True}))
    assert not listed["batches"]


def test_exclusion_asks_then_excludes(batch_leg: Leg) -> None:
    """`exclude_items` in review asks (no audio to delete yet), then removes the item once confirmed."""
    _confirmed(batch_leg, create_request(EN, HU))
    run_ok(batch_leg, batch_request("start_review"))
    film = ids_of(batch_leg)[FILM]
    document = batch_request("exclude_items", item_ids=[film])
    asked = run(batch_leg, document)
    assert asked.status == "needs_confirmation"
    details = asked.confirmations[0].details
    assert (details["items"], details["deletes_uploaded_audio"]) == (1, False)
    assert FILM in ids_of(batch_leg)
    run_ok(batch_leg, confirmed_document(document, asked))
    assert FILM not in ids_of(batch_leg)


def test_unreadable_composition_is_left_out(batch_leg: Leg) -> None:
    """A stored selection with a language no longer known still lists; its detail has no composition."""
    _confirmed(batch_leg, create_request(EN, HU))
    with batch_leg.ports.state.session() as session:
        row = session.get(BatchRow, FIRST_BATCH_ID)
        assert row is not None
        payload = BatchPayload.model_validate(row.payload)
        assert payload.composition is not None
        unknown = payload.composition.model_copy(update={"languages": ("xx",)})
        row.payload = payload.model_copy(update={"composition": unknown}).model_dump(mode="json")
    listed = run_ok(batch_leg, json.dumps({"action": "list_batches"}))["batches"]
    assert [summary["batch_id"] for summary in listed] == [FIRST_BATCH_ID]
    batch = run_ok(batch_leg, batch_request("get_batch"))["batch"]
    assert isinstance(batch, dict)
    assert batch["composition"] is None
