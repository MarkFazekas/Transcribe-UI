"""The rows of an edited selection (`edit_batch`): what the user already decided is kept (requirements Q38).

A file still selected keeps its item: its id, its stored payload (the probe, a problem) with what
the scan says now (`SCANNED_ITEM_FIELDS`), and for each target language it still has, its job
with the resolved choice (kind, track or stream) in the mode the request asks for now. A new
language of a kept item gets a pending job pre-selected from the stored probe, as the review would
pre-select it (`batches/choices.py`), so a file that probes the same in the next review keeps
every choice (`batches/probing.py`) and the new job has one too. Files no longer selected are
deleted with their jobs; newly selected files become new items. Every item ends in `composing`.
A stored file and a selected one are matched by path with the path-flavour rule
(`composition.path_key`).
"""

from dataclasses import dataclass

from sqlalchemy import delete
from sqlalchemy.orm import Session

from transcribe_contracts.classes import TranscriptionMode
from transcribe_ui.api.ports import IdSource
from transcribe_ui.batches.choices import preselected_choice
from transcribe_ui.batches.composition import Composition, NewItem, path_key
from transcribe_ui.batches.constants import COMPOSING, SCANNED_ITEM_FIELDS
from transcribe_ui.batches.item_rows import JobChoice, add_items, job_mode, new_job_rows
from transcribe_ui.batches.payloads import ItemPayload, JobPayload
from transcribe_ui.batches.records import StoredItem, StoredJob, stored_items
from transcribe_ui.discovery.rules import PathRules
from transcribe_ui.state.models import ItemRow, JobRow


@dataclass(frozen=True)
class _Kept:
    """A stored item whose file the edited selection still selects, with the file as selected now."""

    stored: StoredItem
    selected: NewItem

    def payload(self) -> ItemPayload:
        """Return the stored payload with the fields the new scan replaces."""
        scanned = self.selected.payload
        changes = {field: getattr(scanned, field) for field in SCANNED_ITEM_FIELDS}
        return self.stored.payload.model_copy(update=changes)

    def languages(self) -> frozenset[str]:
        """Return the file's target languages in the edited selection."""
        return frozenset(self.selected.languages)


def _kept_choice(job: StoredJob, mode: TranscriptionMode) -> JobPayload:
    """Return the job's choice (track or stream) in the request's mode; nothing else of the old payload stays."""
    chosen = job.payload
    return JobPayload(mode=mode, track_index=chosen.track_index, stream_index=chosen.stream_index)


def _new_choice(payload: ItemPayload, language: str, mode: TranscriptionMode) -> JobChoice:
    """Return the choice of a new language's job: pre-selected from the stored probe, else not chosen yet."""
    probe = payload.probe
    if probe is None:
        return "transcribe", JobPayload(mode=mode)
    return preselected_choice(payload, probe, (language, mode))


def _dropped_jobs(kept: _Kept) -> list[int]:
    """Return the ids of the jobs in languages the file no longer has."""
    languages = kept.languages()
    rows = [job.row for job in kept.stored.jobs]
    return [row.job_id for row in rows if row.language not in languages]


def _keep(session: Session, batch_id: str, kept: _Kept) -> None:
    """Update a kept item's row and its remaining jobs, and add the jobs of its new languages."""
    stored = kept.stored
    payload = kept.payload()
    mode = job_mode(kept.selected)
    languages = kept.languages()
    for job in stored.jobs:
        if job.row.language in languages:
            choice = _kept_choice(job, mode)
            job.row.payload = choice.model_dump(mode="json")
    stored.row.phase = COMPOSING
    stored.row.payload = payload.model_dump(mode="json")
    for language in sorted(languages - stored.languages()):
        choice_of_new = _new_choice(payload, language, mode)
        session.add_all(new_job_rows(stored.item_id, batch_id, (language,), choice_of_new))


def _delete(session: Session, gone: list[StoredItem], kept: list[_Kept]) -> None:
    """Delete the items no longer selected and the jobs of dropped languages, before any row is added.

    The jobs of the deleted items are deleted explicitly too (not left to the foreign key cascade),
    so the session forgets every deleted row: SQLite may give a new job the id of a deleted one.
    """
    item_ids = [member.item_id for member in gone]
    job_ids = [job.row.job_id for member in gone for job in member.jobs]
    for member in kept:
        job_ids.extend(_dropped_jobs(member))
    if job_ids:
        jobs = delete(JobRow).where(JobRow.job_id.in_(job_ids))
        session.execute(jobs)
    if item_ids:
        unselected = delete(ItemRow).where(ItemRow.item_id.in_(item_ids))
        session.execute(unselected)
    session.flush()


def replace_items(session: Session, batch_id: str, composition: Composition, ports: tuple[IdSource, PathRules]) -> None:
    """Replace the batch's items with the composition's, keeping the items of files still selected.

    `ports` are the id source of new items and the path rule that matches a stored file with a
    selected one. The caller holds the batch lock and has checked the batch's phase in this
    transaction.
    """
    ids, rules = ports
    members = stored_items(session, batch_id)
    stored = {path_key(rules, member.payload.path): member for member in members}
    kept: list[_Kept] = []
    added: list[NewItem] = []
    for selected in composition.members:
        found = stored.pop(path_key(rules, selected.payload.path), None)
        if found is None:
            added.append(selected)
        else:
            kept.append(_Kept(found, selected))
    _delete(session, list(stored.values()), kept)
    for member in kept:
        _keep(session, batch_id, member)
    session.flush()
    add_items(session, batch_id, added, ids)
