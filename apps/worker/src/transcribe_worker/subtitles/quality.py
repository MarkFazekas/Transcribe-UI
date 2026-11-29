"""Transcript quality: cleaning, and the checks reported with each result (architecture §5.3).

The checks look for the usual Whisper failures (repetition loops, phrases hallucinated over
silence or music) but decide nothing: the worker reports what repeats in a row and the text's
highest compression ratio (counted per character, so every script compares alike), and the
desktop judges them with its own thresholds, so careful mode is only ever the user's choice.
"""

import unicodedata
import zlib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import groupby
from operator import itemgetter

from transcribe_contracts.classes import RepeatFinding, TranscriptChecks
from transcribe_contracts.constants import REPEAT_KIND_SEGMENTS, REPEAT_KIND_WORDS
from transcribe_worker.engine.classes import Segment, Transcript
from transcribe_worker.subtitles import constants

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
        is_loop = len(run_segments) >= constants.MAX_SEGMENT_REPEATS
        kept.extend(run_segments[:1] if is_loop else run_segments)
    return transcript.model_copy(update={"segments": tuple(kept)})


def check(transcript: Transcript) -> TranscriptChecks:
    """Return what repeats in the (uncleaned) transcript and its highest compression ratio.

    Repeats are runs of at least MIN_REPORTED_REPEATS: consecutive segments with the same text
    (empty segments in between do not count), and a word or phrase of up to MAX_NGRAM_WORDS
    words repeated in a row inside one segment (inside a reported segment run only in its first
    segment, not once per segment). At most MAX_REPORTED_REPEATS are reported, the most repetitions
    first; `total` counts them all.
    """
    segments = transcript.segments
    keys = [_key(segment.text) for segment in segments]
    runs = list(_segment_runs(keys))
    repeated = {index for indexes in runs for index in indexes[1:]}
    found = [_segment_finding(indexes, keys, segments) for indexes in runs]
    found.extend(_word_repeats(segments, keys, repeated))
    repeats = sorted(found, key=_rank)[: constants.MAX_REPORTED_REPEATS]
    ratio = _compression_ratio(transcript.text)
    return TranscriptChecks(repeats=tuple(repeats), total=len(found), compression_ratio=ratio)


def _key(text: str) -> str:
    """Return the text for comparisons: case-folded, NFC, punctuation dropped, whitespace collapsed.

    Letters, digits and combining marks (Indic vowel signs, Thai vowels) are kept, so words stay
    whole, and so are apostrophes and hyphens between them ("don't", "uh-huh"). Text made of
    punctuation only (such as "...") is compared as it is, stripped.
    """
    normalised = unicodedata.normalize("NFC", text.casefold())
    kept = [_kept_char(normalised, index) for index in range(len(normalised))]
    words = "".join(kept).split()
    return " ".join(words) or text.strip()


def _kept_char(text: str, index: int) -> str:
    """Return the character at `index` as the key keeps it: a word character, or a joiner between two; else a space."""
    char = text[index]
    if _is_word_char(char):
        return char
    before = _word_char_at(text, index - 1)
    after = _word_char_at(text, index + 1)
    return char if char in constants.WORD_JOINERS and before and after else " "


def _word_char_at(text: str, index: int) -> bool:
    return 0 <= index < len(text) and _is_word_char(text[index])


def _is_word_char(char: str) -> bool:
    return char.isalnum() or unicodedata.category(char) in constants.KEPT_MARK_CATEGORIES


def _compression_ratio(text: str) -> float | None:
    if len(text) < constants.MIN_COMPRESSION_CHARS:
        return None
    ratio = max(_window_ratio(window) for window in _windows(text))
    return round(ratio, constants.COMPRESSION_RATIO_DECIMALS)


def _windows(text: str) -> Iterator[str]:
    """Yield full-length windows of the text, half a window apart (the last one ends with the text)."""
    if len(text) <= constants.COMPRESSION_WINDOW_CHARS:
        yield text
        return
    last_start = len(text) - constants.COMPRESSION_WINDOW_CHARS
    for start in range(0, last_start, constants.COMPRESSION_WINDOW_STEP_CHARS):
        end = start + constants.COMPRESSION_WINDOW_CHARS
        yield text[start:end]
    yield text[last_start:]


def _window_ratio(text: str) -> float:
    """Return the window's zlib compression ratio, its characters coded one byte each (`_relabelled`)."""
    encoded = _relabelled(text)
    return len(encoded) / len(zlib.compress(encoded))


def _relabelled(text: str) -> bytes:
    """Return the text with each distinct character coded by its first-seen order, so every script costs alike."""
    codes: dict[str, int] = {}
    coded = bytearray()
    for char in text:
        code = codes.setdefault(char, len(codes))
        if code < constants.RELABEL_ONE_BYTE_CODES:
            coded.append(code)
        else:
            coded.append(constants.RELABEL_ESCAPE)
            coded.extend(code.to_bytes(constants.RELABEL_WIDE_BYTES, "big"))
    return bytes(coded)


def _segment_runs(keys: Sequence[str]) -> Iterator[list[int]]:
    """Yield the indexes of each run of at least MIN_REPORTED_REPEATS consecutive spoken segments with one text."""
    spoken = [(index, key) for index, key in enumerate(keys) if key]
    for _, run in groupby(spoken, key=itemgetter(1)):
        indexes = [index for index, _ in run]
        if len(indexes) >= constants.MIN_REPORTED_REPEATS:
            yield indexes


def _segment_finding(indexes: list[int], keys: Sequence[str], segments: Sequence[Segment]) -> RepeatFinding:
    first = indexes[0]
    key = keys[first]
    words = max(1, len(key.split()))
    return _Run(REPEAT_KIND_SEGMENTS, key, words, len(indexes), first).finding(segments)


def _word_repeats(
    segments: Sequence[Segment],
    keys: Sequence[str],
    skipped: set[int],
) -> Iterator[RepeatFinding]:
    """Yield the word and phrase repeats of every segment outside `skipped` (the later segments of a run)."""
    for index, key in enumerate(keys):
        if index in skipped:
            continue
        words = key.split()
        for start, size, count in _word_runs(words):
            text = " ".join(_ngram(words, start, size))
            yield _Run(REPEAT_KIND_WORDS, text, size, count, index).finding(segments)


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
    for size in range(1, constants.MAX_NGRAM_WORDS + 1):
        count = _repetitions(words, start, size)
        if count >= constants.MIN_REPORTED_REPEATS and size * count > covered:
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

    kind: str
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
    if len(text) <= constants.MAX_REPEAT_TEXT_CHARS:
        return text
    ellipsis = constants.ELLIPSIS
    kept = constants.MAX_REPEAT_TEXT_CHARS - len(ellipsis)
    return text[:kept] + ellipsis


def _rank(finding: RepeatFinding) -> tuple[int, int]:
    """Order findings by repetitions (most first), then by place in the transcript."""
    return -finding.count, finding.segment_index
