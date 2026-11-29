"""Transcript quality: cleaning, and the checks reported with each result (architecture §5.3).

The checks look for the usual Whisper failures (repetition loops, phrases hallucinated over
silence or music) but decide nothing: the worker reports what repeats in a row and the text's
highest compression ratio, and the desktop judges them with its own thresholds, so careful mode
is only ever the user's choice.
"""

import unicodedata
import zlib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import groupby
from operator import itemgetter

from transcribe_contracts.classes import RepeatFinding, RepeatKind, TranscriptChecks
from transcribe_worker.engine.classes import Segment, Transcript
from transcribe_worker.subtitles.constants import (
    COMPRESSION_RATIO_DECIMALS,
    COMPRESSION_WINDOW_CHARS,
    ELLIPSIS,
    KEPT_MARK_CATEGORIES,
    MAX_NGRAM_WORDS,
    MAX_REPEAT_TEXT_CHARS,
    MAX_REPORTED_REPEATS,
    MAX_SEGMENT_REPEATS,
    MIN_COMPRESSION_CHARS,
    MIN_REPORTED_REPEATS,
)

# A run of one n-gram inside a segment's words: where it starts, its words and how often it repeats.
type WordRun = tuple[int, int, int]


def clean(transcript: Transcript) -> Transcript:
    """Return the transcript without empty segments and without repetition loops.

    A loop is a run of at least MAX_SEGMENT_REPEATS consecutive segments whose texts match
    after case, punctuation and whitespace are ignored (empty segments in between do not
    count); only its first segment is kept. Shorter runs are speech ("No. No.") and stay.
    """
    segments = [(_key(segment.text), segment) for segment in transcript.segments]
    spoken = [(key, segment) for key, segment in segments if key]
    kept: list[Segment] = []
    for _, run in groupby(spoken, key=itemgetter(0)):
        run_segments = [segment for _, segment in run]
        is_loop = len(run_segments) >= MAX_SEGMENT_REPEATS
        kept.extend(run_segments[:1] if is_loop else run_segments)
    return transcript.model_copy(update={"segments": tuple(kept)})


def check(transcript: Transcript) -> TranscriptChecks:
    """Return what repeats in the (uncleaned) transcript and its highest compression ratio.

    Repeats are runs of at least MIN_REPORTED_REPEATS: consecutive segments with the same text
    (empty segments in between do not count), and a word or phrase of up to MAX_NGRAM_WORDS
    words repeated in a row inside one segment. At most MAX_REPORTED_REPEATS are reported, the
    most repetitions first.
    """
    segments = transcript.segments
    keys = [_key(segment.text) for segment in segments]
    found = [*_segment_repeats(segments, keys), *_word_repeats(segments, keys)]
    repeats = sorted(found, key=_rank)[:MAX_REPORTED_REPEATS]
    return TranscriptChecks(repeats=tuple(repeats), compression_ratio=_compression_ratio(transcript.text))


def _key(text: str) -> str:
    """Return the text for comparisons: case-folded, NFC, punctuation dropped, whitespace collapsed.

    Letters, digits and combining marks (Indic vowel signs, Thai vowels) are kept, so words stay
    whole. Text made of punctuation only (such as "...") is compared as it is, stripped.
    """
    normalised = unicodedata.normalize("NFC", text.casefold())
    kept = (char if _is_word_char(char) else " " for char in normalised)
    words = "".join(kept).split()
    return " ".join(words) or text.strip()


def _is_word_char(char: str) -> bool:
    return char.isalnum() or unicodedata.category(char) in KEPT_MARK_CATEGORIES


def _compression_ratio(text: str) -> float | None:
    if len(text) < MIN_COMPRESSION_CHARS:
        return None
    ratio = max(_window_ratio(window) for window in _windows(text))
    return round(ratio, COMPRESSION_RATIO_DECIMALS)


def _windows(text: str) -> Iterator[str]:
    """Yield consecutive windows of the text, all full-length (the last one overlaps)."""
    if len(text) <= COMPRESSION_WINDOW_CHARS:
        yield text
        return
    for end in range(COMPRESSION_WINDOW_CHARS, len(text), COMPRESSION_WINDOW_CHARS):
        start = end - COMPRESSION_WINDOW_CHARS
        yield text[start:end]
    yield text[-COMPRESSION_WINDOW_CHARS:]


def _window_ratio(text: str) -> float:
    encoded = text.encode()
    return len(encoded) / len(zlib.compress(encoded))


def _segment_repeats(segments: Sequence[Segment], keys: Sequence[str]) -> Iterator[RepeatFinding]:
    spoken = [(index, key) for index, key in enumerate(keys) if key]
    for key, run in groupby(spoken, key=itemgetter(1)):
        indexes = [index for index, _ in run]
        if len(indexes) >= MIN_REPORTED_REPEATS:
            words = max(1, len(key.split()))
            found = _Run("segments", key, words, len(indexes), indexes[0])
            yield found.finding(segments)


def _word_repeats(segments: Sequence[Segment], keys: Sequence[str]) -> Iterator[RepeatFinding]:
    for index, key in enumerate(keys):
        words = key.split()
        for start, size, count in _word_runs(words):
            text = " ".join(_ngram(words, start, size))
            yield _Run("words", text, size, count, index).finding(segments)


def _word_runs(words: Sequence[str]) -> Iterator[WordRun]:
    """Yield the runs of a repeated n-gram, left to right and not overlapping.

    At each position the run covering the most words wins, the shortest n-gram on a tie, so
    "no no no no no no" is 'no' six times, not 'no no' three times.
    """
    position = 0
    while position < len(words):
        best = _best_run(words, position)
        if best is None:
            position += 1
            continue
        size, count = best
        yield position, size, count
        position += size * count


def _best_run(words: Sequence[str], start: int) -> tuple[int, int] | None:
    best: tuple[int, int] | None = None
    covered = 0
    for size in range(1, MAX_NGRAM_WORDS + 1):
        count = _repetitions(words, start, size)
        if count >= MIN_REPORTED_REPEATS and size * count > covered:
            best, covered = (size, count), size * count
    return best


def _repetitions(words: Sequence[str], start: int, size: int) -> int:
    """Return how often the n-gram of `size` words at `start` repeats in a row from there (0: too few words)."""
    unit = _ngram(words, start, size)
    if len(unit) < size:
        return 0
    count = 1
    while _ngram(words, start + count * size, size) == unit:
        count += 1
    return count


def _ngram(words: Sequence[str], start: int, size: int) -> list[str]:
    end = start + size
    return list(words[start:end])


@dataclass(frozen=True)
class _Run:
    """A repeat found: its kind, text, words, repetitions and (first) segment's index."""

    kind: RepeatKind
    text: str
    words: int
    count: int
    index: int

    def finding(self, segments: Sequence[Segment]) -> RepeatFinding:
        return RepeatFinding(
            kind=self.kind,
            text=_shortened(self.text),
            words=self.words,
            count=self.count,
            segment_index=self.index,
            start_s=segments[self.index].start,
        )


def _shortened(text: str) -> str:
    if len(text) <= MAX_REPEAT_TEXT_CHARS:
        return text
    return text[: MAX_REPEAT_TEXT_CHARS - len(ELLIPSIS)] + ELLIPSIS


def _rank(finding: RepeatFinding) -> tuple[int, int]:
    """Order findings by repetitions (most first), then by place in the transcript."""
    return -finding.count, finding.segment_index
