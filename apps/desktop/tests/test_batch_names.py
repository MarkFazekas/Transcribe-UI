"""A batch's name: the default `YYYYMMDD_<folder>`, a name given at creation, `rename_batch` (§3.3 "Names").

The backend owns the default and the checks: the list, the job and `rename_batch` answer the
name; an empty name gives the default back; a name over 80 characters, or with a control, format
or separator character, is refused as an invalid request; the default always passes those
checks; renaming works in every phase and needs no batch lock; the default follows the scan
folder of `edit_batch`; a stored payload of an odd shape still lists, with the date alone.
"""

import json

import pytest
from pydantic import JsonValue

from support.batch_backend import Document, error_code, run, run_ok
from support.batches import (
    FIRST_BATCH_ID,
    MEDIA,
    MEDIA_ROOT,
    SECOND_BATCH_ID,
    batch_request,
    composition,
    create_request,
)
from support.fakes import FIXED_NOW
from support.parity import Leg
from transcribe_ui.api.base import PathFlavor
from transcribe_ui.api.constants import ERROR_INVALID_REQUEST
from transcribe_ui.batches.classes import RenameBatchRequest
from transcribe_ui.batches.names import default_name, folder_name
from transcribe_ui.state.constants import BATCH_NAME_LENGTH
from transcribe_ui.state.models import BatchRow

# The default name of the first batch: its creation date (from its id) and its scan folder.
FIRST_DEFAULT = f"20261127_{MEDIA}"
# A name the user gives.
GIVEN = "Holiday 2025"
# The date that starts the default names of the seeded batches (their ids').
DATE = "20261127"
# A folder name longer than a name may be.
LONG_FOLDER = "f" * BATCH_NAME_LENGTH
# Persian "books" with a zero-width non-joiner and an emoji joined by a zero-width joiner: format characters a name may hold.
JOINED = "\u06a9\u062a\u0627\u0628\u200c\u0647\u0627 \U0001f469\u200d\U0001f4bb"
# A folder name of emoji (characters outside the basic plane), longer than a name may be.
EMOJI_FOLDER = "\U0001f600" * BATCH_NAME_LENGTH
# The folder inside the media folder an edited selection is scanned in.
MOVIES = "Movies"
# The fixture creating the first batch.
FIRST = "first"
# The language of the batches.
LANGUAGE = "en"
# The request renaming a batch.
RENAME = "rename_batch"


def _created(leg: Leg) -> Document:
    """Create the first batch (its languages confirmed) and return the answer."""
    return run_ok(leg, create_request(LANGUAGE, confirm_existing_languages=True))


@pytest.fixture
def first(batch_leg: Leg) -> Document:
    """Return the answer creating the first batch (`FIRST_BATCH_ID`, its default name `FIRST_DEFAULT`)."""
    return _created(batch_leg)


def _named(summary: Document) -> str:
    name = summary["name"]
    assert isinstance(name, str)
    return name


def _names(leg: Leg) -> list[str]:
    listed = run_ok(leg, '{"action": "list_batches"}')["batches"]
    assert isinstance(listed, list)
    return [_named(summary) for summary in listed]


def _answered_name(document: Document) -> str:
    """Return the name of the batch a response answers (a summary, or a batch with its summary)."""
    batch = document["batch"]
    assert isinstance(batch, dict)
    summary = batch.get("summary", batch)
    assert isinstance(summary, dict)
    return _named(summary)


@pytest.mark.parametrize(
    ("scan_root", "flavor", "folder"),
    [
        ("/home/user/Videos", "posix", "Videos"),
        ("/home/user/Videos/", "posix", "Videos"),
        ("/", "posix", ""),
        ("C:/Users/user/Videos", "windows", "Videos"),
        ("D:/", "windows", "D"),
        ("//server/share/", "windows", "share"),
        ("//server/share/Films", "windows", "Films"),
    ],
)
def test_the_folder_name_of_a_scan_root(scan_root: str, flavor: PathFlavor, folder: str) -> None:
    """The last part of the scan folder; a drive's letter or a share's name for a root; nothing for `/`."""
    assert folder_name(scan_root, flavor) == folder


@pytest.mark.parametrize(
    ("folder", "name"),
    [
        ("Videos", f"{DATE}_Videos"),
        ("", DATE),
        ("two\nlines", f"{DATE}_two lines"),
        ("line\u2028separator", f"{DATE}_line separator"),
        ("\u202eright to left", f"{DATE}_right to left"),
        (LONG_FOLDER, f"{DATE}_{LONG_FOLDER[: BATCH_NAME_LENGTH - len(DATE) - 1]}"),
        (JOINED, f"{DATE}_{JOINED}"),
        (EMOJI_FOLDER, f"{DATE}_{EMOJI_FOLDER[: BATCH_NAME_LENGTH - len(DATE) - 1]}"),
    ],
)
def test_the_default_name_is_a_valid_name(folder: str, name: str) -> None:
    """The id's date and the folder's name; a character a name may not hold becomes a space; a long one is cut.

    The default always passes the request's checks, so it can be sent back as it is.
    """
    shown = default_name(FIRST_BATCH_ID, folder)
    request = RenameBatchRequest(action="rename_batch", batch_id=FIRST_BATCH_ID, name=shown)
    assert (shown, request.name) == (name, name)


def _store(leg: Leg, payload: dict[str, JsonValue]) -> None:
    """Store the batch `SECOND_BATCH_ID` with `payload` as it is (a batch of another app version or computer)."""
    with leg.ports.state.session() as session:
        row = BatchRow(batch_id=SECOND_BATCH_ID, phase="composing", audio_deleted=False, hidden=False)
        row.created_at = FIXED_NOW
        row.updated_at = FIXED_NOW
        row.payload = payload
        session.add(row)


def test_a_new_batch_has_its_default_name(batch_leg: Leg, first: Document) -> None:
    """Created without a name, the batch is listed and shown with the default name."""
    got = run_ok(batch_leg, batch_request("get_batch"))
    names = (_answered_name(first), _answered_name(got), _names(batch_leg))
    assert names == (FIRST_DEFAULT, FIRST_DEFAULT, [FIRST_DEFAULT])


def test_a_batch_named_at_creation_keeps_its_name(batch_leg: Leg) -> None:
    """`create_batch` with a name stores it (without the spaces around it); a blank name is the default."""
    run_ok(batch_leg, create_request(LANGUAGE, confirm_existing_languages=True, name=f"  {GIVEN} "))
    run_ok(batch_leg, create_request(LANGUAGE, confirm_existing_languages=True, name="   "))
    assert sorted(_names(batch_leg)) == sorted([GIVEN, FIRST_DEFAULT])


@pytest.mark.usefixtures(FIRST)
def test_rename_and_back_to_the_default(batch_leg: Leg) -> None:
    """`rename_batch` answers the batch with its new name; an empty name gives the default back."""
    renamed = run_ok(batch_leg, batch_request(RENAME, name=GIVEN))
    listed = _names(batch_leg)
    reset = run_ok(batch_leg, batch_request(RENAME, name=""))
    assert (_answered_name(renamed), listed, _answered_name(reset)) == (GIVEN, [GIVEN], FIRST_DEFAULT)


@pytest.mark.usefixtures(FIRST)
def test_rename_in_any_phase(batch_leg: Leg) -> None:
    """A batch in review is renamed too (renaming is allowed in every phase)."""
    run_ok(batch_leg, batch_request("start_review"))
    assert run_ok(batch_leg, batch_request(RENAME, name=GIVEN))["batch"]["phase"] == "reviewing"


@pytest.mark.usefixtures(FIRST)
def test_rename_needs_no_batch_lock(batch_leg: Leg) -> None:
    """While another request holds the batch's lock (an upload), the batch can still be renamed."""
    with batch_leg.ports.state.locks.batch(FIRST_BATCH_ID):
        renamed = run_ok(batch_leg, batch_request(RENAME, name=GIVEN))
    assert _answered_name(renamed) == GIVEN


@pytest.mark.usefixtures(FIRST)
@pytest.mark.parametrize(
    "name",
    [
        "x" * (BATCH_NAME_LENGTH + 1),
        "two\nlines",
        "tab\tinside",
        "line\u2028separator",
        "para\u2029graph",
        "\u202eflip",
    ],
)
def test_a_bad_name_is_refused(batch_leg: Leg, name: str) -> None:
    """Over 80 characters, or a control, bidirectional control or separator character: an invalid request."""
    refused = run(batch_leg, batch_request(RENAME, name=name))
    assert (error_code(refused), _names(batch_leg)) == (ERROR_INVALID_REQUEST, [FIRST_DEFAULT])


def test_renaming_an_unknown_batch_is_refused(batch_leg: Leg) -> None:
    """A batch that does not exist is refused as not found."""
    refused = run(batch_leg, batch_request(RENAME, batch_id=SECOND_BATCH_ID, name=GIVEN))
    assert error_code(refused) == "batch_not_found"


def test_a_windows_scan_root_names_its_folder(batch_leg: Leg) -> None:
    """A batch scanned on Windows (a drive path) gets its folder's name in `get_batch` too."""
    _store(batch_leg, {"scan_root": r"D:\Films\Holiday", "path_flavor": "windows", "languages": [LANGUAGE]})
    got = run_ok(batch_leg, batch_request("get_batch", batch_id=SECOND_BATCH_ID))
    assert _answered_name(got) == f"{DATE}_Holiday"


def test_a_long_default_can_be_sent_back(batch_leg: Leg) -> None:
    """A folder name too long for a name is cut; the listed default is accepted by `rename_batch` as it is."""
    _store(batch_leg, {"scan_root": f"/media/{LONG_FOLDER}", "path_flavor": "posix", "languages": [LANGUAGE]})
    listed = _names(batch_leg)
    renamed = run_ok(batch_leg, batch_request(RENAME, batch_id=SECOND_BATCH_ID, name=listed[0]))
    assert (len(listed[0]), _answered_name(renamed)) == (BATCH_NAME_LENGTH, listed[0])


@pytest.mark.usefixtures(FIRST)
@pytest.mark.parametrize(
    "odd",
    [
        {"scan_root": 1, "path_flavor": "mac", "languages": [LANGUAGE]},
        {"scan_root": "/media/Films", "path_flavor": ["posix"], "languages": [LANGUAGE]},
    ],
)
def test_an_odd_payload_still_lists(batch_leg: Leg, odd: dict[str, JsonValue]) -> None:
    """A stored payload without a scan folder of the known shape lists with the date alone; the others as ever."""
    _store(batch_leg, odd)
    assert sorted(_names(batch_leg)) == sorted([DATE, FIRST_DEFAULT])


@pytest.mark.usefixtures(FIRST)
def test_joiners_are_allowed_in_a_name(batch_leg: Leg) -> None:
    """Zero-width joiners (Persian, Hindi, emoji sequences) are part of a name, not refused."""
    assert _answered_name(run_ok(batch_leg, batch_request(RENAME, name=JOINED))) == JOINED


@pytest.mark.usefixtures(FIRST)
def test_the_default_follows_an_edited_scan_folder(batch_leg: Leg) -> None:
    """Without a name of its own, a batch whose selection moves to another folder is named after it."""
    folder = f"{MEDIA_ROOT}/{MOVIES}"
    edited = {**composition(LANGUAGE, paths=(folder,), confirm_existing_languages=True), "scan": {"root": folder}}
    run_ok(batch_leg, json.dumps({"action": "edit_batch", "batch_id": FIRST_BATCH_ID, **edited}))
    assert _names(batch_leg) == [f"{DATE}_{MOVIES}"]
