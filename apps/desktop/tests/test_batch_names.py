"""A batch's name: the default `YYYYMMDD_<folder>`, a name given at creation, `rename_batch` (§3.3 "Names").

The backend owns the default and the checks: the list, the job and `rename_batch` answer the
name; an empty name gives the default back; a name over 80 characters, or with a control
character, is refused as an invalid request; renaming works in every phase and needs no batch
lock.
"""

from datetime import datetime

import pytest

from support.batch_backend import Document, error_code, run, run_ok
from support.batches import FIRST_BATCH_ID, MEDIA, SECOND_BATCH_ID, batch_request, create_request
from support.parity import Leg
from transcribe_ui.api.base import PathFlavor
from transcribe_ui.api.constants import ERROR_INVALID_REQUEST
from transcribe_ui.batches.names import default_name, folder_name
from transcribe_ui.state.constants import BATCH_NAME_LENGTH

# The default name of the first batch: its creation date (from its id) and its scan folder.
FIRST_DEFAULT = f"20261127_{MEDIA}"
# A name the user gives.
GIVEN = "Holiday 2025"
# A creation time late on the day before the date of `FIRST_BATCH_ID`, in UTC.
CREATED = datetime.fromisoformat("2026-11-26T23:30:00+00:00")
# The language of the batches.
LANGUAGE = "en"
# The request renaming a batch.
RENAME = "rename_batch"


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


def test_the_default_name_takes_the_date_of_the_id() -> None:
    """The date comes from the id (the local creation date); without one, from the creation time; `/` adds none."""
    created = CREATED
    names = (
        default_name(FIRST_BATCH_ID, created, "Videos"),
        default_name("adopted", created, "Videos"),
        default_name(FIRST_BATCH_ID, created, ""),
    )
    assert names == ("20261127_Videos", "20261126_Videos", "20261127")


def test_a_new_batch_has_its_default_name(batch_leg: Leg) -> None:
    """Created without a name, the batch is listed and shown with the default name."""
    created = run_ok(batch_leg, create_request(LANGUAGE, confirm_existing_languages=True))
    got = run_ok(batch_leg, batch_request("get_batch"))
    names = (_answered_name(created), _answered_name(got), _names(batch_leg))
    assert names == (FIRST_DEFAULT, FIRST_DEFAULT, [FIRST_DEFAULT])


def test_a_batch_named_at_creation_keeps_its_name(batch_leg: Leg) -> None:
    """`create_batch` with a name stores it (without the spaces around it); a blank name is the default."""
    run_ok(batch_leg, create_request(LANGUAGE, confirm_existing_languages=True, name=f"  {GIVEN} "))
    run_ok(batch_leg, create_request(LANGUAGE, confirm_existing_languages=True, name="   "))
    assert sorted(_names(batch_leg)) == sorted([GIVEN, FIRST_DEFAULT])


def test_rename_and_back_to_the_default(batch_leg: Leg) -> None:
    """`rename_batch` answers the batch with its new name; an empty name gives the default back."""
    run_ok(batch_leg, create_request(LANGUAGE, confirm_existing_languages=True))
    renamed = run_ok(batch_leg, batch_request(RENAME, name=GIVEN))
    listed = _names(batch_leg)
    reset = run_ok(batch_leg, batch_request(RENAME, name=""))
    assert (_answered_name(renamed), listed, _answered_name(reset)) == (GIVEN, [GIVEN], FIRST_DEFAULT)


def test_rename_in_any_phase(batch_leg: Leg) -> None:
    """A batch in review is renamed too (renaming is allowed in every phase)."""
    run_ok(batch_leg, create_request(LANGUAGE, confirm_existing_languages=True))
    run_ok(batch_leg, batch_request("start_review"))
    assert run_ok(batch_leg, batch_request(RENAME, name=GIVEN))["batch"]["phase"] == "reviewing"


def test_rename_needs_no_batch_lock(batch_leg: Leg) -> None:
    """While another request holds the batch's lock (an upload), the batch can still be renamed."""
    run_ok(batch_leg, create_request(LANGUAGE, confirm_existing_languages=True))
    with batch_leg.ports.state.locks.batch(FIRST_BATCH_ID):
        renamed = run_ok(batch_leg, batch_request(RENAME, name=GIVEN))
    assert _answered_name(renamed) == GIVEN


@pytest.mark.parametrize("name", ["x" * (BATCH_NAME_LENGTH + 1), "two\nlines", "tab\tinside"])
def test_a_bad_name_is_refused(batch_leg: Leg, name: str) -> None:
    """A name over 80 characters, or with a control character, is an invalid request; nothing changes."""
    run_ok(batch_leg, create_request(LANGUAGE, confirm_existing_languages=True))
    refused = run(batch_leg, batch_request(RENAME, name=name))
    assert (error_code(refused), _names(batch_leg)) == (ERROR_INVALID_REQUEST, [FIRST_DEFAULT])


def test_renaming_an_unknown_batch_is_refused(batch_leg: Leg) -> None:
    """A batch that does not exist is refused as not found."""
    refused = run(batch_leg, batch_request(RENAME, batch_id=SECOND_BATCH_ID, name=GIVEN))
    assert error_code(refused) == "batch_not_found"
