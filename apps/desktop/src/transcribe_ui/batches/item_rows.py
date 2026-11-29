"""The rows of a new selection (`create_batch`, `edit_batch`): the batch payload, the items and their jobs."""

from sqlalchemy.orm import Session

from transcribe_ui.api.ports import IdSource
from transcribe_ui.batches.classes import BatchComposition
from transcribe_ui.batches.composition import Composition, Languages
from transcribe_ui.batches.constants import CAREFUL_MODE, COMPOSING, DEFAULT_MODE, JOB_PENDING
from transcribe_ui.batches.payloads import (
    BatchPayload,
    ItemPayload,
    ItemPhase,
    JobPayload,
    StoredComposition,
    StoredItemLanguages,
)
from transcribe_ui.state.models import ItemRow, JobRow, Payload


def batch_payload(composition: Composition, request: BatchComposition) -> dict[str, object]:
    """Return the batch payload of the composition, with the request's selection kept."""
    payload = BatchPayload(
        scan_root=composition.scan_root,
        path_flavor="windows" if composition.path_flavor == "windows" else "posix",
        languages=request.languages,
        composition=_stored_composition(request, composition),
    )
    return payload.model_dump(mode="json")


def _stored_languages(path: str, languages: Languages) -> StoredItemLanguages:
    return StoredItemLanguages(path=path, languages=languages)


def _stored_composition(request: BatchComposition, composition: Composition) -> StoredComposition:
    """Return the request's selection as the batch payload keeps it.

    The paths of `item_languages` and `careful_paths` are kept as the scan spells the files, so a
    job reopened in the GUI (which matches paths exactly) finds them whatever the request's case
    and separators were.
    """
    operations = tuple(operation.model_dump(mode="json") for operation in request.operations)
    per_file = [_stored_languages(*entry) for entry in composition.item_languages]
    return StoredComposition(
        scan=request.scan.model_dump(mode="json"),
        operations=operations,
        languages=request.languages,
        item_languages=tuple(per_file),
        careful=request.careful,
        careful_paths=composition.careful_paths,
    )


def add_items(session: Session, batch_id: str, composition: Composition, ids: IdSource) -> None:
    """Insert the composition's items in `composing`, each with a pending `transcribe` job per language.

    The jobs of an item the request marks careful get mode `careful`, the others `normal`.
    """
    members = composition.members
    rows = [_item_row(batch_id, ids.new_id(), new.payload) for new in members]
    session.add_all(rows)
    # The tables have no ORM relationships, so the unit of work does not order inserts by foreign key.
    session.flush()
    for row, new in zip(rows, members, strict=True):
        mode = CAREFUL_MODE if new.careful else DEFAULT_MODE
        job = JobPayload(mode=mode).model_dump(mode="json")
        session.add_all(_job_rows(row.item_id, batch_id, new.languages, job))
    session.flush()


def _item_row(batch_id: str, item_id: str, payload: ItemPayload) -> ItemRow:
    phase: ItemPhase = COMPOSING
    stored = payload.model_dump(mode="json")
    return ItemRow(item_id=item_id, batch_id=batch_id, phase=phase, payload=stored)


def _job_rows(item_id: str, batch_id: str, languages: Languages, job: Payload) -> list[JobRow]:
    rows = []
    for language in sorted(languages):
        row = JobRow(item_id=item_id, batch_id=batch_id, language=language, payload=job)
        row.kind = "transcribe"
        row.status = JOB_PENDING
        rows.append(row)
    return rows
