"""The check's status line and button states (architecture §3.1 "GUI" "Check").

Qt-free. The buttons follow the job's allowed actions (`BatchSummary.actions`); the page also
disables them while their precondition is in flight (a check, a save, the job's upload) or not
met (choices not applied), and the hint says why.
"""

from dataclasses import dataclass
from pathlib import PurePath

from transcribe_ui.api.classes import ProgressEvent
from transcribe_ui.gui.review.constants import (
    EXCLUDE_ACTION,
    RESOLVE_ACTION,
    REVIEW_ACTION,
    UPLOAD_ACTION,
    ReviewState,
)
from transcribe_ui.gui.review.viewmodel import ReviewModel
from transcribe_ui.i18n.catalog import ntr, tr
from transcribe_ui.i18n.formats import format_number
from transcribe_ui.i18n.texts import progress_text


@dataclass(frozen=True)
class Buttons:
    """Which of the page's buttons show and which can be pressed, with the hint of what blocks them."""

    apply_shown: bool
    apply_enabled: bool
    remove_shown: bool
    remove_enabled: bool
    upload_enabled: bool
    # The upload can start from the check: allowed, and no file needs attention any more.
    upload_ready: bool
    # Choices can change (the combo boxes).
    choose_enabled: bool
    # "Transcribe all shown" and "Extract all shown" apply (choices can change, the embedded-subtitle view has rows).
    bulk_enabled: bool
    check_enabled: bool
    # The filters can change (not while choices wait for Apply).
    filters_enabled: bool
    hint: str


def _allowed(model: ReviewModel, action: str) -> bool:
    detail = model.loader.loaded.detail
    return detail is not None and action in detail.summary.actions


def _uploading(model: ReviewModel) -> bool:
    batch_id = model.loader.batch_id
    return batch_id is not None and model.uploads.busy(batch_id)


def changes_hint() -> str:
    """Return why the filters and the upload wait while choices are not applied."""
    return tr("Apply or discard your changes before changing the filters or uploading.")


def _checked(model: ReviewModel) -> bool:
    """Return whether this entry's check of the files finished (or there was nothing to check)."""
    loaded = model.loader.loaded
    return loaded.checked and loaded.state == "shown"


def _incomplete(model: ReviewModel) -> bool:
    """Return whether files not removed since still need attention."""
    counts = review_counts(model)
    return counts is not None and counts[1] > 0


def _hint(model: ReviewModel) -> str:
    """Return what blocks the page's actions now (the first that applies), or ""."""
    blocked = (
        (_uploading(model), tr("The job is uploading; its review waits until the upload stops.")),
        (model.sender.acting(), tr("Saving…")),
        (model.sender.reviewing(started_only=True), tr("Wait until the files are checked.")),
        (bool(model.editor.draft.keys()), changes_hint()),
        (
            _incomplete(model),
            tr("Choose for the files that need attention, or remove them from the job, before the upload."),
        ),
        (not _checked(model), tr("The upload waits until the files are checked.")),
    )
    return next((text for applies, text in blocked if applies), "")


def buttons(model: ReviewModel) -> Buttons:
    """Return the states of the page's buttons and the hint."""
    free = model.editable()
    pending = bool(model.editor.draft.keys())
    subtitles = model.editor.views.current().tabs["subtitles"].shapes
    review = model.loader.loaded.review
    upload_allowed = _allowed(model, UPLOAD_ACTION)
    incomplete = _incomplete(model)
    upload_enabled = upload_allowed and not pending and free
    return Buttons(
        apply_shown=pending,
        apply_enabled=pending and free and _allowed(model, RESOLVE_ACTION),
        remove_shown=_allowed(model, EXCLUDE_ACTION),
        remove_enabled=bool(model.editor.ticked()) and free,
        upload_enabled=upload_enabled,
        upload_ready=upload_enabled and not incomplete and _checked(model),
        choose_enabled=review is not None and free and _allowed(model, RESOLVE_ACTION),
        bulk_enabled=bool(subtitles) and free and _allowed(model, RESOLVE_ACTION),
        check_enabled=free and _allowed(model, REVIEW_ACTION),
        filters_enabled=not pending,
        hint=_hint(model),
    )


def review_counts(model: ReviewModel) -> tuple[int, int] | None:
    """Return the files in review and those that need attention, without the files removed since (None: no review)."""
    review = model.loader.loaded.review
    if review is None:
        return None
    removed = model.editor.removed
    attention = model.editor.views.current().tabs["attention"].by_item
    removed_attention = sum(1 for item_id in attention if item_id in removed)
    return review.items_in_review - len(removed), review.items_unresolved - removed_attention


def _counts_text(model: ReviewModel) -> str:
    counts = review_counts(model)
    if counts is None:
        loaded_job = model.loader.loaded.detail is not None
        nothing = loaded_job and not _allowed(model, REVIEW_ACTION)
        return tr("No file of this job waits for review.") if nothing else ""
    in_review, unresolved = counts
    if not in_review:
        return tr("No file of this job waits for review.")
    files = ntr("{count} file in review", "{count} files in review", in_review).format(count=format_number(in_review))
    if not unresolved:
        return tr("{files}; every one is ready to upload.").format(files=files)
    attention = ntr("{count} needs attention", "{count} need attention", unresolved)
    return f"{files}; {attention.format(count=format_number(unresolved))}."


def _checking_text(event: ProgressEvent | None) -> str:
    if event is None:
        return tr("Checking the files…")
    if event.path is None:
        return progress_text(event)
    return f"{progress_text(event)}: {PurePath(event.path).name}"


def review_status(model: ReviewModel) -> str:
    """Return the line above the review: the check's progress, a stop, the upload's wait, or the counts."""
    loaded = model.loader.loaded
    texts: dict[ReviewState, str] = {
        "queued": tr("Waiting to check the files; you can keep choosing meanwhile, or stop checking."),
        "checking": _checking_text(loaded.probe),
        "stopped": tr("Checking stopped; continue any time with Check again."),
        "waiting_upload": tr("The job is uploading; its review continues once the upload stops."),
    }
    return texts.get(loaded.state) or _counts_text(model)
