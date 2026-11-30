"""Conversion of WhisperX result segments into a Transcript, the phase stopwatch and the runtime versions (pure).

WhisperX returns one mapping per segment, `{"start", "end", "text"}` from transcription and,
after alignment, also `"words"`: `{"word", "start"?, "end"?, "score"?}` per word, where a word
the aligner could not place has no times. Times may be numpy scalars or NaN (pandas).
"""

import math
from collections.abc import Callable, Iterable, Mapping
from time import perf_counter
from typing import Literal, SupportsFloat

from transcribe_worker.engine.classes import PhaseTimes, Segment, Transcript, Word


def build_transcript(
    segments: Iterable[Mapping[str, object]],
    language: str,
    *,
    aligned: bool,
    phases: PhaseTimes | None = None,
) -> Transcript:
    """Return the transcript of WhisperX result segments.

    Segments without text or usable times are dropped; words without usable times are kept
    without times; an end before the start is moved to the start. `phases` (log only) is carried along.
    """
    converted = (_segment(raw) for raw in segments)
    kept = tuple(segment for segment in converted if segment is not None)
    return Transcript(language=language, segments=kept, aligned=aligned, phases=phases)


type Phase = Literal["aligner", "load", "asr", "align"]


class PhaseClock:
    """Measures the consecutive phases of one job: each `lap` ends the running phase."""

    def __init__(self, clock: Callable[[], float] = perf_counter) -> None:
        """Start the first phase; `clock` returns seconds (injected for tests)."""
        self._clock = clock
        self._mark = clock()
        self._laps: dict[Phase, float] = {}

    def lap(self, phase: Phase) -> None:
        """End the running phase, named `phase`, and start the next one."""
        now = self._clock()
        self._laps[phase] = now - self._mark
        self._mark = now

    def phases(self, aligned_segments: int) -> PhaseTimes:
        """Return the laps so far (a phase never ended took no time) with the aligned segment count."""
        return PhaseTimes(
            aligner_s=self._laps.get("aligner", 0),
            load_s=self._laps.get("load", 0),
            asr_s=self._laps.get("asr", 0),
            align_s=self._laps.get("align", 0),
            aligned_segments=aligned_segments,
        )


def finish_transcript(
    segments: Iterable[Mapping[str, object]],
    language: str,
    clock: PhaseClock,
    aligned_segments: int | None,
) -> Transcript:
    """Return the transcript of the segments with the clock's phase times.

    `aligned_segments` is how many segments went through alignment, or None when the job ran
    unaligned (then the transcript is unaligned and counts 0 aligned segments).
    """
    return build_transcript(
        segments,
        language,
        aligned=aligned_segments is not None,
        phases=clock.phases(0 if aligned_segments is None else aligned_segments),
    )


# Reads one runtime version (e.g. `torch.__version__`).
type VersionReader = Callable[[], object]


def collect_runtime(readers: Mapping[str, VersionReader]) -> dict[str, str]:
    """Return each reader's version; a reader that fails gives its error, the others still count."""
    return {name: _version(read) for name, read in readers.items()}


def _version(read: VersionReader) -> str:
    try:
        return str(read())
    except Exception as error:  # noqa: BLE001 - one unreadable version must not lose the others
        return f"error: {type(error).__name__}: {error}"


def _segment(raw: Mapping[str, object]) -> Segment | None:
    text = _text(raw.get("text"))
    start = _time(raw.get("start"))
    end = _time(raw.get("end"))
    if not text or start is None or end is None:
        return None
    converted = (_word(word) for word in _word_mappings(raw.get("words")))
    words = tuple(word for word in converted if word is not None)
    latest = max(start, end)
    return Segment(start=start, end=latest, text=text, words=words)


def _word(raw: Mapping[str, object]) -> Word | None:
    text = _text(raw.get("word"))
    if not text:
        return None
    start = _time(raw.get("start"))
    end = _time(raw.get("end"))
    if start is None or end is None:
        return Word(text=text)
    return Word(text=text, start=start, end=max(start, end))


def _word_mappings(raw: object) -> list[Mapping[str, object]]:
    if not isinstance(raw, list):
        return []
    return [word for word in raw if isinstance(word, Mapping)]


def _text(raw: object) -> str:
    return raw.strip() if isinstance(raw, str) else ""


def _time(raw: object) -> float | None:
    """Return a finite time clamped to zero, or None for a missing, NaN or non-numeric value."""
    if isinstance(raw, bool) or not isinstance(raw, SupportsFloat):
        return None
    seconds = float(raw)
    if not math.isfinite(seconds):
        return None
    return max(seconds, 0)


type RawSegment = Mapping[str, object]


def same_text(segments: Iterable[RawSegment], others: Iterable[RawSegment]) -> bool:
    """Return True when both segment lists hold the same letters and digits (case ignored).

    Used to check that alignment lost no text: WhisperX drops aligned parts whose times stay
    NaN, and spacing or punctuation may change.
    """
    return _letters(segments) == _letters(others)


def _letters(segments: Iterable[RawSegment]) -> str:
    texts = [str(segment.get("text", "")) for segment in segments]
    joined = "".join(texts).casefold()
    return "".join(filter(str.isalnum, joined))
