"""When careful mode may help a finished transcription (architecture §3.3 "Careful advice").

The worker reports what repeats in each transcript and its highest compression ratio
(contracts 1.2 `JobResult.checks`) and decides nothing. The desktop judges the report here,
with the thresholds of `batches/constants.py`: a finished `ok` transcription in normal mode
with something over them is "careful advised", and a careful retry batch can take it, unless
a retry batch that is not cleaned up already retries it. A worker older than 1.2 reports
nothing, so its transcriptions are never advised.
"""

import logging
from dataclasses import dataclass
from typing import Literal, cast

from pydantic import ValidationError

from transcribe_contracts.constants import REPEAT_KIND_WORDS
from transcribe_ui.batches.constants import (
    ADVICE_MAX_COMPRESSION_RATIO,
    ADVICE_MIN_PHRASE_REPEATS,
    ADVICE_MIN_SEGMENT_REPEATS,
    ADVICE_MIN_WORD_REPEATS,
    DEFAULT_MODE,
    JOB_OK,
    REPEAT_KINDS,
)
from transcribe_ui.batches.payloads import RetryOrigin, StoredChecks, StoredRepeat
from transcribe_ui.batches.responses import JobRepeat

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Advice:
    """What makes careful mode advisable for a transcript: its notable repeats, and a loop-like ratio."""

    # The repeats that reach the thresholds, the most repetitions first.
    repeats: tuple[JobRepeat, ...] = ()
    # The text's highest compression ratio when it is over the limit; else None.
    compression_ratio: float | None = None

    @property
    def found(self) -> bool:
        """Return whether anything makes careful mode advisable."""
        return bool(self.repeats) or self.compression_ratio is not None


def job_advice(checks: StoredChecks | None) -> Advice:
    """Return what makes careful mode advisable for a transcript (nothing without reported checks)."""
    if checks is None:
        return Advice()
    notable = [found for found in checks.repeats if _notable(found)]
    notable.sort(key=_most_first)
    ratio = checks.compression_ratio
    loops = ratio is not None and ratio > ADVICE_MAX_COMPRESSION_RATIO
    shown = tuple(map(_shown, notable))
    return Advice(repeats=shown, compression_ratio=ratio if loops else None)


def careful_candidate(kind: str, status: str, mode: object) -> bool:
    """Return whether a job could be advised at all: a finished `ok` transcription in normal mode."""
    return kind == "transcribe" and status == JOB_OK and mode == DEFAULT_MODE


def careful_advised(kind: str, status: str, mode: str, advice: Advice) -> bool:
    """Return whether a careful retry may help the job: a finished normal transcription with advice."""
    return careful_candidate(kind, status, mode) and advice.found


def stored_advised(kind: str, status: str, payload: object) -> bool:
    """Return `careful_advised` read from a job row's raw payload, without validating the rest of it.

    The batch list counts the advised jobs of every batch this way (`JobKey.advised`); only a
    candidate's checks are read.
    """
    if not isinstance(payload, dict):
        return False
    if not careful_candidate(kind, status, payload.get("mode")):
        return False
    raw = payload.get("result_checks")
    if raw is None:
        return False
    try:
        checks = StoredChecks.model_validate(raw)
    except ValidationError:
        logger.warning("A job's stored checks cannot be read; it is not advised")
        return False
    return job_advice(checks).found


def read_retry_origin(raw: str) -> RetryOrigin | None:
    """Return a retry batch's stored origin (JSON), or None when it cannot be read (logged; its jobs stay advisable)."""
    try:
        return RetryOrigin.model_validate_json(raw)
    except ValidationError:
        logger.warning("A retry batch's stored origin cannot be read; its jobs stay advisable")
        return None


def _notable(found: StoredRepeat) -> bool:
    """Return whether a repeat reaches its threshold (a repeat of a kind this app does not know never does)."""
    if found.kind not in REPEAT_KINDS:
        return False
    if found.kind == REPEAT_KIND_WORDS:
        limit = ADVICE_MIN_WORD_REPEATS if found.words == 1 else ADVICE_MIN_PHRASE_REPEATS
    else:
        limit = ADVICE_MIN_SEGMENT_REPEATS
    return found.count >= limit


def _most_first(found: StoredRepeat) -> tuple[int, int]:
    return -found.count, found.segment_index


def _shown(found: StoredRepeat) -> JobRepeat:
    return JobRepeat(
        kind=cast("Literal['words', 'segments']", found.kind),
        text=found.text,
        words=found.words,
        count=found.count,
        start_s=found.start_s,
    )
