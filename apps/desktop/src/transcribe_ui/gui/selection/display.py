"""Display texts of the New job page (architecture §3.1 "GUI").

Qt-free, presentation only: the subtitles a file already has (from the scan's sidecars), the
media kind, sizes, the scan's state, the selection's totals (from the latest preview), the
warnings and why the job cannot be created yet. Nothing here decides what is selected.
"""

from typing import TYPE_CHECKING

from transcribe_contracts.classes import MediaKind
from transcribe_ui.discovery.classes import ScanCounts, ScanFile, ScanWarning, SelectionCounts, Sidecar
from transcribe_ui.gui.selection.constants import BYTES_PER_UNIT_STEP, LANGUAGE_SEPARATOR, ScanStatus
from transcribe_ui.i18n.catalog import ntr, tr
from transcribe_ui.i18n.formats import format_number
from transcribe_ui.i18n.texts import code_text

if TYPE_CHECKING:
    from transcribe_ui.gui.selection.ticks import TickModel
    from transcribe_ui.gui.selection.viewmodel import NewJobModel

# A warning as the page lists it: its text and its path.
type WarningRow = tuple[str, str]


def _languages(sidecars: tuple[Sidecar, ...], *, forced: bool) -> list[str]:
    """Return the distinct known languages of the forced (or not forced) sidecars, sorted."""
    found = {sidecar.language for sidecar in sidecars if sidecar.forced == forced}
    return sorted(language for language in found if language is not None)


def subtitles_text(scanned: ScanFile) -> str:
    """Return the subtitles a file already has: its languages, the forced ones marked, then the unknown ones."""
    sidecars = scanned.subtitles
    parts = _languages(sidecars, forced=False)
    for language in _languages(sidecars, forced=True):
        parts.append(tr("{language} (forced)").format(language=language))
    unknown = len([sidecar for sidecar in sidecars if sidecar.language is None])
    if unknown == 1:
        parts.append(tr("unknown language"))
    elif unknown:
        parts.append(tr("unknown language ({count})").format(count=unknown))
    return LANGUAGE_SEPARATOR.join(parts)


def subtitles_tooltip(scanned: ScanFile) -> str:
    """Return the names of a file's subtitle files, one per line."""
    return "\n".join(sidecar.name for sidecar in scanned.subtitles)


def kind_text(kind: MediaKind) -> str:
    """Return the name of a media kind."""
    return tr("Video") if kind == "video" else tr("Audio")


def size_text(size_bytes: int) -> str:
    """Return a size in decimal units (bytes, kB, MB, GB, TB) as the active language writes numbers."""
    units: tuple[str, ...] = (tr("{size} B"), tr("{size} kB"), tr("{size} MB"))
    units += (tr("{size} GB"), tr("{size} TB"))
    shown = float(size_bytes)
    step = 0
    last = len(units) - 1
    while shown >= BYTES_PER_UNIT_STEP and step < last:
        shown /= BYTES_PER_UNIT_STEP
        step += 1
    decimals = 1 if step else 0
    return units[step].format(size=format_number(shown, decimals))


def targets_text(languages: tuple[str, ...], *, own: bool, careful: bool = False) -> str:
    """Return the languages a selected file is transcribed into (its own ones marked), and careful mode."""
    joined = LANGUAGE_SEPARATOR.join(languages)
    shown = tr("{languages} (this file)").format(languages=joined) if own else joined
    return tr("{languages}, careful").format(languages=shown) if careful else shown


def careful_tooltip() -> str:
    """Return the tooltip of the careful-mode boxes: what careful mode is and when it is worth it."""
    return tr(
        "Careful mode decodes more strictly, so it repeats and makes up less over music, noise and long "
        "silences, but it takes about three times the GPU time (and cost). Use it for files known to be "
        "hard, or for files a finished job's page suggests. Normal mode is right for most files.",
    )


def _found_text(counts: ScanCounts) -> str:
    total = counts.video_files + counts.audio_files
    if not total:
        return tr("No audio or video files in this folder.")
    text = ntr(
        "Found {count} media file ({video} video, {audio} audio).",
        "Found {count} media files ({video} video, {audio} audio).",
        total,
    )
    video = format_number(counts.video_files)
    audio = format_number(counts.audio_files)
    return text.format(count=format_number(total), video=video, audio=audio)


def _scanning_text(found: int) -> str:
    if not found:
        return tr("Scanning the folder…")
    text = ntr(
        "Scanning the folder… {count} media file found so far.",
        "Scanning the folder… {count} media files found so far.",
        found,
    )
    return text.format(count=format_number(found))


def scan_text(status: ScanStatus, found: int, counts: ScanCounts | None) -> str:
    """Return the line about the scan: what to do, its progress, its outcome (a failure shows its error instead)."""
    if status == "scanning":
        return _scanning_text(found)
    if status == "stopped":
        return tr("The scan was stopped; scan again any time.")
    if status == "ready" and counts is not None:
        return _found_text(counts)
    return tr("Choose a folder to list its audio and video files.") if status == "idle" else ""


def totals_text(counts: SelectionCounts | None) -> str:
    """Return the selection's totals from the latest preview ("" before it answered)."""
    if counts is None:
        return ""
    if not counts.files:
        return tr("Nothing is selected.")
    text = ntr(
        "{count} file selected ({video} video, {audio} audio), {size}.",
        "{count} files selected ({video} video, {audio} audio), {size}.",
        counts.files,
    )
    return text.format(
        count=format_number(counts.files),
        video=format_number(counts.video_files),
        audio=format_number(counts.audio_files),
        size=size_text(counts.size_bytes),
    )


def warning_rows(warnings: tuple[ScanWarning, ...]) -> tuple[WarningRow, ...]:
    """Return each warning as its text (from the catalog) and its path."""
    rows = []
    for warning in warnings:
        text = code_text("scan_warning", warning.code, {}, warning.message)
        rows.append((text, warning.path))
    return tuple(rows)


def shown_warnings(model: "NewJobModel") -> tuple[WarningRow, ...]:
    """Return the warnings to list: the latest preview's (they start with the scan's), the scan's before it answered."""
    ticks = model.ticks
    scanned = model.scan.scanned
    if ticks.counts is not None:
        return warning_rows(ticks.warnings)
    return () if scanned is None else warning_rows(scanned.index.tree.warnings)


def _selection_hint(ticks: "TickModel") -> str | None:
    """Return why the selection cannot be saved: a preview on its way or failed, or nothing selected."""
    counts = ticks.counts
    if ticks.busy:
        return tr("Updating the selection…")
    if ticks.error is not None:
        return tr("The selection could not be updated; retry it.")
    if not ticks.operations or (counts is not None and not counts.files):
        return tr("Tick the files to transcribe.")
    return None


def save_hint(model: "NewJobModel") -> str | None:
    """Return why the job cannot be created (or saved) now, or None when it can."""
    if model.scan.scanned is None:
        return tr("Choose a folder, then tick the files to transcribe.")
    hint = _selection_hint(model.ticks)
    if hint is not None:
        return hint
    if not model.targets.languages:
        return tr("Choose at least one language to transcribe into.")
    return tr("Saving…") if model.saver.busy() else None
