"""Regression tests of the transcript checks' edges (M8.9): windows, scripts, joiners, duplicates, scale."""

import hashlib
import time
from itertools import repeat

import pytest

from transcribe_worker.engine.classes import Segment, Transcript
from transcribe_worker.subtitles.constants import COMPRESSION_WINDOW_CHARS
from transcribe_worker.subtitles.quality import check

# Whisper's own loop limit, which the desktop advises on.
LOOP_LIMIT = 2.4
# Seconds the checks of a huge transcript may take on a slow runner (they take well under one).
SCALE_BUDGET_S = 10.0
# Words of one huge looping segment, and segments of a long transcript.
HUGE_SEGMENT_WORDS = 100_000
MANY_SEGMENTS = 5000
# Natural Thai speech over 500 characters: UTF-8 spends 3 bytes per character, so a byte-based
# ratio would read it as a loop (2.7); counted per character it is ordinary text.
THAI = (
    "สวัสดีครับทุกท่าน วันนี้เราจะมาพูดถึงประวัติศาสตร์ของประเทศไทย ตั้งแต่สมัยสุโขทัยจนถึงปัจจุบัน เรื่องนี้ยาวมาก "
    "แต่ผมสัญญาว่าจะคุ้มค่า คนไทยรุ่นแรกอพยพมาจากทางเหนือ และค่อยๆ ตั้งถิ่นฐานในลุ่มแม่น้ำเจ้าพระยา "
    "ต่อมาอาณาจักรอยุธยาเจริญรุ่งเรืองเป็นเวลากว่าสี่ร้อยปี มีการค้าขายกับชาวต่างชาติมากมาย ทั้งชาวจีน ญี่ปุ่น "
    "โปรตุเกส และฮอลันดา หลังจากกรุงศรีอยุธยาล่มสลาย พระเจ้าตากสินได้กอบกู้เอกราช และตั้งกรุงธนบุรีเป็นราชธานี "
    "จากนั้นจึงย้ายมาที่กรุงเทพมหานครในสมัยรัชกาลที่หนึ่ง ภาษาไทยเองก็เปลี่ยนแปลงไปตามยุคสมัย"
)
# Words of the filler text (more than three windows).
FILLER_WORDS = 300
# A sung word's repetitions in one segment.
SUNG = 12
# CJK unified ideographs: the first, a step co-prime to the span, and the span drawn from.
CJK_FIRST = 0x4E00
CJK_STEP = 7919
CJK_SPAN = 20000
# Characters coded in one byte before the escape (`subtitles.constants.RELABEL_ONE_BYTE_CODES`).
ONE_BYTE_CODES = 255
# "Thank you for watching" in Japanese, a common hallucination over silence.
JAPANESE_THANKS = "ご視聴ありがとうございました。"
# A text of distinct "words" (no repeat at all), and a loop phrase.
DISTINCT = " ".join(hashlib.sha256(str(number).encode()).hexdigest()[:6] for number in range(FILLER_WORDS))
LOOP = "thank you so much for watching "


def _transcript(*texts: str) -> Transcript:
    segments = tuple(Segment(start=float(index), end=float(index + 1), text=text) for index, text in enumerate(texts))
    return Transcript(language="en", segments=segments, aligned=False)


def _ratio(*texts: str) -> float:
    ratio = check(_transcript(*texts)).compression_ratio
    assert ratio is not None
    return ratio


def test_thai_speech_is_no_loop() -> None:
    """The ratio counts characters, not UTF-8 bytes: natural Thai stays below the loop limit."""
    assert len(THAI) > COMPRESSION_WINDOW_CHARS
    assert _ratio(THAI) < LOOP_LIMIT


@pytest.mark.parametrize(
    "length", [COMPRESSION_WINDOW_CHARS, COMPRESSION_WINDOW_CHARS + 1, 2 * COMPRESSION_WINDOW_CHARS]
)
def test_window_edges(length: int) -> None:
    """Texts of one window, one character more and two windows are judged (no window falls off the end)."""
    assert _ratio(DISTINCT[:length]) < LOOP_LIMIT


def test_a_loop_across_a_window_edge_is_seen() -> None:
    """A loop of a window's length straddling the edge of two back-to-back windows is still whole in one."""
    half = COMPRESSION_WINDOW_CHARS // 2
    loop = "".join(repeat(LOOP, COMPRESSION_WINDOW_CHARS // len(LOOP) + 1))[:COMPRESSION_WINDOW_CHARS]
    text = DISTINCT[:half] + loop + DISTINCT[: COMPRESSION_WINDOW_CHARS + half]
    # Split over two windows it would read about 2.6; whole it reads like the loop alone.
    assert _ratio(text) > _ratio(loop) - 1


def test_apostrophes_and_hyphens_stay_in_words() -> None:
    """Reported text keeps "don't" and "uh-huh" whole; a quote around a word is still dropped."""
    reported = check(_transcript("Don't, don't, don't do that!", "Uh-huh uh-huh 'uh-huh' okay")).repeats
    assert sorted((found.text, found.count) for found in reported) == [("don't", 3), ("uh-huh", 3)]


def test_a_segment_loop_is_reported_once() -> None:
    """A run of segments is one finding; a word loop inside it once, from its first segment; `total` counts."""
    looping = "no no no no"
    checks = check(_transcript("Hi.", looping, looping, looping, "Bye. Bye. Bye. Bye."))
    found = [(each.kind, each.text, each.count, each.segment_index) for each in checks.repeats]
    assert found == [("words", "no", 4, 1), ("words", "bye", 4, 4), ("segments", "no no no no", 3, 1)]
    assert checks.total == len(found)


def test_a_long_word_loop_inside_a_short_segment_run() -> None:
    """Three segments of 'la' twelve times: the word loop is reported too, so the desktop can judge it."""
    sung = " ".join(repeat("la", SUNG))
    found = [(each.kind, each.count) for each in check(_transcript(sung, sung, sung)).repeats]
    assert found == [("words", SUNG), ("segments", 3)]


def test_cjk_text_with_many_characters_is_no_loop() -> None:
    """A window of 500 distinct CJK characters (beyond one byte's codes) reads as ordinary text."""
    distinct = "".join(chr(CJK_FIRST + number * CJK_STEP % CJK_SPAN) for number in range(COMPRESSION_WINDOW_CHARS))
    assert len(set(distinct)) > ONE_BYTE_CODES
    assert _ratio(distinct) < LOOP_LIMIT


def test_a_cjk_loop_compresses() -> None:
    """A hallucinated Japanese phrase over and over reads as a loop."""
    looping = "".join(repeat(JAPANESE_THANKS, COMPRESSION_WINDOW_CHARS // len(JAPANESE_THANKS) + 1))
    assert _ratio(looping[:COMPRESSION_WINDOW_CHARS]) > LOOP_LIMIT


def test_huge_transcripts_stay_cheap() -> None:
    """One segment of 100 000 equal words, and 5000 segments, are checked within a generous budget."""
    huge = " ".join(repeat("no", HUGE_SEGMENT_WORDS))
    started = time.monotonic()
    checks = check(_transcript(huge))
    many = check(_transcript(*(f"line {number} of the talk, no no" for number in range(MANY_SEGMENTS))))
    elapsed = time.monotonic() - started
    assert [(found.text, found.count) for found in checks.repeats] == [("no", HUGE_SEGMENT_WORDS)]
    assert (many.total, elapsed < SCALE_BUDGET_S) == (0, True)
