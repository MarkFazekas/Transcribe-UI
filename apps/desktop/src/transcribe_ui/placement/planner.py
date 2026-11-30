"""The placement planner: strategies 1-4 of architecture §3.5 as a validated plan.

Pure apart from the injected probe (existing targets, the original folder, link resolution):
the same jobs, options, rules and probe answers give the same plan. Nothing is written; a plan
with errors must not be carried out.
"""

from collections import Counter
from collections.abc import Sequence
from pathlib import PurePath
from typing import TYPE_CHECKING

from transcribe_ui.api.errors import Details
from transcribe_ui.discovery.rules import PathRules
from transcribe_ui.placement.classes import (
    OutcomeOptions,
    PlacementJob,
    PlacementOptions,
    PlacementOutcome,
    PlacementPlan,
    PlanError,
    PlanErrorCode,
    PlannedPlacement,
)
from transcribe_ui.placement.constants import (
    ERROR_DUPLICATE_TARGET,
    ERROR_NAME_TOO_LONG,
    ERROR_NO_LOCAL_SOURCES,
    ERROR_OUTPUT_NOT_ABSOLUTE,
    ERROR_OUTSIDE_SCAN_ROOT,
    ERROR_PATH_TOO_LONG,
    ERROR_SCAN_ROOT_INVALID,
    ERROR_SOURCE_PATH_INVALID,
    ERROR_TARGET_NOT_A_FILE,
    ERROR_TARGET_UNREADABLE,
    FLAT_STRATEGIES,
    LONG_PATHS_DETAIL,
    MAX_NAME_LENGTH,
    WRITING_OUTCOMES,
)
from transcribe_ui.placement.drafts import Draft, Source, closest_levels, resolve_collisions, source_of
from transcribe_ui.placement.naming import (
    TargetNames,
    is_clean_absolute,
    path_too_long_message,
    source_pure,
    target_names,
)
from transcribe_ui.placement.probe import PlacementProbe

if TYPE_CHECKING:
    from pydantic import JsonValue


def job_file(job: PlacementJob) -> str:
    """Return the name of a job's media file (no folders: see `PlanError`)."""
    return PurePath(job.source_path.replace("\\", "/")).name


def job_label(job: PlacementJob) -> str:
    """Return how messages name a job: its file name and language."""
    return f"{job_file(job)} ({job.language})"


def job_error(code: PlanErrorCode, message: str, job: PlacementJob, details: Details | None = None) -> PlanError:
    """Return a plan error about one job (details: its file's name and language, then `details`)."""
    text = f"{job_label(job)}: {message}"
    shown: dict[str, JsonValue] = {"file": job_file(job), "language": job.language}
    shown.update(details or {})
    return PlanError(
        code=code,
        message=text,
        item_id=job.item_id,
        language=job.language,
        details=shown,
    )


def output_error() -> PlanError:
    """Return the error of an output folder that is not an absolute path."""
    return PlanError(code=ERROR_OUTPUT_NOT_ABSOLUTE, message="The output folder is not an absolute path.")


def result_outcome(job: PlacementJob, options: OutcomeOptions) -> PlacementOutcome | None:
    """Return the outcome of a job whose subtitle is not placed (no result, failed, empty), or None."""
    if job.subtitle == "pending":
        return "not_finished"
    if job.subtitle == "failed":
        return "skip_failed"
    if job.subtitle == "empty" and not options.include_empty:
        return "skip_empty"
    return None


def target_outcome(
    target: PurePath,
    options: OutcomeOptions,
    probe: PlacementProbe,
    *,
    needs_folder: bool,
) -> PlacementOutcome:
    """Return what a download does with a placeable subtitle's target."""
    if needs_folder and not probe.folder_exists(str(target.parent)):
        return "skip_folder_missing"
    kind = probe.target_kind(str(target))
    if kind in {"missing", "unreadable"}:
        # An unreadable target is a plan error (`target_errors`), never a skip.
        return "place"
    return "overwrite" if options.overwrite else "skip_existing"


def name_errors(target: str | None, job: PlacementJob, names: TargetNames) -> list[PlanError]:
    """Return the problems of a target's name and path, whatever the job's outcome.

    Names are fixed per job (requirements "Subtitle download options"), so a name that cannot be written now cannot be written later either.
    """
    if target is None:
        return []
    errors: list[PlanError] = []
    name = names.pure(target).name
    if names.length(name) > MAX_NAME_LENGTH:
        message = f"the name {name!r} is longer than {MAX_NAME_LENGTH}"
        limits: Details = {"name": name, "max_length": MAX_NAME_LENGTH}
        errors.append(job_error(ERROR_NAME_TOO_LONG, message, job, limits))
    if names.path_too_long(target):
        state: Details = {LONG_PATHS_DETAIL: names.long_paths}
        errors.append(job_error(ERROR_PATH_TOO_LONG, path_too_long_message(names.long_paths), job, state))
    return errors


def target_errors(entry: PlannedPlacement, job: PlacementJob, probe: PlacementProbe) -> list[PlanError]:
    """Return the problems of what is at a writing entry's target: unreadable, or a folder to overwrite."""
    target = entry.target_path
    if entry.outcome not in WRITING_OUTCOMES or target is None:
        return []
    kind = probe.target_kind(target)
    if kind == "unreadable":
        return [job_error(ERROR_TARGET_UNREADABLE, "the target cannot be checked (no permission)", job)]
    if entry.outcome == "overwrite" and kind == "other":
        return [job_error(ERROR_TARGET_NOT_A_FILE, "the target exists and is not a file", job)]
    return []


def duplicate_errors(
    jobs: Sequence[PlacementJob],
    keys: Sequence[object | None],
) -> list[PlanError]:
    """Return an error for each entry whose target key another entry shares, whatever its outcome.

    Names are fixed per job (requirements "Subtitle download options"), so two jobs on one target collide even before both have a subtitle.
    """
    counts = Counter(key for key in keys if key is not None)
    errors: list[PlanError] = []
    for job, key in zip(jobs, keys, strict=True):
        if key is not None and counts[key] > 1:
            errors.append(job_error(ERROR_DUPLICATE_TARGET, "another job has the same target", job))
    return errors


def _flat_levels(source: Source, options: PlacementOptions) -> frozenset[int]:
    if options.strategy == "flat":
        return frozenset()
    if options.folder_levels:
        return frozenset(level for level in options.folder_levels if level <= source.depth)
    return closest_levels(source.depth, options.folder_count)


def _draft(source: Source, options: PlacementOptions, output: PurePath | None, names: TargetNames) -> Draft:
    if not source.valid:
        return Draft(source=source, folder=None)
    if options.strategy == "next_to_media":
        return Draft(source=source, folder=source.folder)
    outside_root = source.relative is None and options.strategy != "flat"
    if output is None or outside_root:
        return Draft(source=source, folder=None)
    if options.strategy == "mirror":
        folders = map(names.sanitised, source.relative or ())
        return Draft(source=source, folder=output.joinpath(*folders))
    return Draft(source=source, folder=output, levels=_flat_levels(source, options))


def _entry(draft: Draft, options: PlacementOptions, names: TargetNames, probe: PlacementProbe) -> PlannedPlacement:
    job = draft.source.job
    target = draft.target(names)
    outcome = result_outcome(job, options)
    if outcome is None and target is not None:
        next_to_media = options.strategy == "next_to_media"
        outcome = target_outcome(target, options, probe, needs_folder=next_to_media)
    return PlannedPlacement(
        item_id=job.item_id,
        language=job.language,
        source_path=job.source_path,
        target_path=None if target is None else str(target),
        # Without a target the plan has an error, so "place" is never carried out.
        outcome=outcome or "place",
        renamed_by=tuple(draft.renamed_by),
    )


def _entry_errors(draft: Draft, entry: PlannedPlacement, names: TargetNames, probe: PlacementProbe) -> list[PlanError]:
    job = draft.source.job
    if not draft.source.valid:
        message = "the source path is not absolute, or a part below the scan root is no single name"
        return [job_error(ERROR_SOURCE_PATH_INVALID, message, job)]
    if draft.folder is None:
        return [job_error(ERROR_OUTSIDE_SCAN_ROOT, "the file is not below the scan root", job)]
    errors = name_errors(entry.target_path, job, names)
    errors.extend(target_errors(entry, job, probe))
    return errors


def _plan_errors(
    drafts: Sequence[Draft],
    entries: Sequence[PlannedPlacement],
    names: TargetNames,
    probe: PlacementProbe,
) -> tuple[PlanError, ...]:
    errors: list[PlanError] = []
    for planned, entry in zip(drafts, entries, strict=True):
        errors.extend(_entry_errors(planned, entry, names, probe))
    jobs = [draft.source.job for draft in drafts]
    keys = [draft.key(names) for draft in drafts]
    errors.extend(duplicate_errors(jobs, keys))
    return tuple(errors)


def _output(options: PlacementOptions, names: TargetNames) -> PurePath | None:
    # next_to_media ignores an output folder.
    if options.strategy == "next_to_media" or options.output_folder is None:
        return None
    return names.pure(options.output_folder)


def _setup_error(output: PurePath | None, root: PurePath) -> PlanError | None:
    if output is not None and not output.is_absolute():
        return output_error()
    if not is_clean_absolute(root):
        message = "The scan root is not an absolute path or contains '..'."
        return PlanError(code=ERROR_SCAN_ROOT_INVALID, message=message)
    return None


def plan_placement(
    jobs: Sequence[PlacementJob],
    scan_root: str,
    options: PlacementOptions,
    rules: PathRules | TargetNames,
    probe: PlacementProbe,
) -> PlacementPlan:
    """Return the plan of placing the jobs' subtitles with a strategy of §3.5 (one entry per job, in order).

    `rules` are the target OS's; a `TargetNames` also gives the batch's own path flavour, in which
    the sources and the scan root are split (the OS that scanned it; else the target's).
    """
    names = target_names(rules)
    output = _output(options, names)
    root = source_pure(names, scan_root)
    setup_error = _setup_error(output, root)
    if setup_error is not None:
        return PlacementPlan(entries=(), errors=(setup_error,))
    sources = (source_of(job, root, names) for job in jobs)
    drafts = [_draft(source, options, output, names) for source in sources]
    resolve_collisions(drafts, names, by_folders=options.strategy in FLAT_STRATEGIES)
    entries = [_entry(draft, options, names, probe) for draft in drafts]
    errors = _plan_errors(drafts, entries, names, probe)
    return PlacementPlan(entries=tuple(entries), errors=errors)


def refuse_next_to_media() -> PlacementPlan:
    """Return the plan of `next_to_media` for another computer's batch: refused, its media are on that computer."""
    message = "The job was uploaded from another computer: its media files are not on this one."
    return PlacementPlan(entries=(), errors=(PlanError(code=ERROR_NO_LOCAL_SOURCES, message=message),))
