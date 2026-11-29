"""The careful advice's thresholds and its readers, as units (architecture §3.3 "Careful advice")."""

import pytest

from transcribe_ui.batches import constants
from transcribe_ui.batches.actions import job_flags
from transcribe_ui.batches.advice import job_advice, stored_advised
from transcribe_ui.batches.payloads import JobPayload, StoredChecks, StoredRepeat

WORDS = "words"
SEGMENTS = "segments"
# A ratio over the limit, the limit itself, and repeat counts of the ordering check.
LOOPING_RATIO = 2.6
LIMIT_RATIO = 2.4
MORE, FEWER = 12, 9
LATER_S = 5.0
# A count far over every threshold.
MANY = 99
# The thresholds as documented: one word 8 times, a phrase 5 times, a segment 4 times, a ratio over 2.4.
DOCUMENTED = (8, 5, 4, LIMIT_RATIO)
NORMAL_RATIO = 1.8
TRANSCRIBE = "transcribe"
OK = "ok"


def _repeat(kind: str, words: int, count: int, start_s: float = 1.0) -> StoredRepeat:
    return StoredRepeat(kind=kind, text="x " * words, words=words, count=count, segment_index=0, start_s=start_s)


def _checks(*repeats: StoredRepeat, ratio: float | None = NORMAL_RATIO) -> StoredChecks:
    return StoredChecks(repeats=repeats, compression_ratio=ratio)


def test_the_documented_thresholds() -> None:
    """The constants are the thresholds the architecture names."""
    found = (
        constants.ADVICE_MIN_WORD_REPEATS,
        constants.ADVICE_MIN_PHRASE_REPEATS,
        constants.ADVICE_MIN_SEGMENT_REPEATS,
        constants.ADVICE_MAX_COMPRESSION_RATIO,
    )
    assert found == DOCUMENTED


@pytest.mark.parametrize(
    ("repeat", "notable"),
    [
        pytest.param(_repeat(WORDS, 1, 7), False, id="word-7"),
        pytest.param(_repeat(WORDS, 1, 8), True, id="word-8"),
        pytest.param(_repeat(WORDS, 2, 4), False, id="phrase-4"),
        pytest.param(_repeat(WORDS, 6, 5), True, id="phrase-5"),
        pytest.param(_repeat(SEGMENTS, 3, 3), False, id="segments-3"),
        pytest.param(_repeat(SEGMENTS, 1, 4), True, id="segments-4"),
        pytest.param(_repeat("phonemes", 1, MANY), False, id="unknown-kind"),
    ],
)
def test_repeat_thresholds(repeat: StoredRepeat, *, notable: bool) -> None:
    """Each kind has its threshold; a kind this app does not know (an open set) is never notable."""
    assert job_advice(_checks(repeat)).found is notable


def test_ratio_alone_and_order() -> None:
    """A ratio over the limit advises on its own; repeats are shown most repetitions first, whatever the order."""
    ratio_only = job_advice(_checks(ratio=LOOPING_RATIO))
    assert (ratio_only.found, ratio_only.repeats, ratio_only.compression_ratio) == (True, (), LOOPING_RATIO)
    assert job_advice(_checks(ratio=LIMIT_RATIO)).compression_ratio is None
    shown = job_advice(_checks(_repeat(WORDS, 1, FEWER), _repeat(WORDS, 1, MORE, start_s=LATER_S)))
    assert [repeat.count for repeat in shown.repeats] == [MORE, FEWER]


def test_only_finished_normal_jobs() -> None:
    """A careful job, an unfinished one, and one a retry batch already retries are never advised."""
    checks = _checks(_repeat(WORDS, 1, 10))
    normal = JobPayload(mode="normal", result_checks=checks)
    careful = JobPayload(mode="careful", result_checks=checks)
    advised = [
        job_flags(TRANSCRIBE, OK, normal).careful_advised,
        job_flags(TRANSCRIBE, OK, careful).careful_advised,
        job_flags(TRANSCRIBE, "pending", normal).careful_advised,
        job_flags(TRANSCRIBE, OK, normal, retried=True).careful_advised,
    ]
    assert advised == [True, False, False, False]


@pytest.mark.parametrize(
    ("payload", "advised"),
    [
        pytest.param({"mode": "normal", "result_checks": _checks(_repeat(WORDS, 1, 9)).model_dump()}, True, id="ok"),
        pytest.param({"mode": "normal", "result_checks": {"repeats": "not a list"}}, False, id="invalid"),
        pytest.param({"mode": "careful", "result_checks": {"repeats": "never read"}}, False, id="careful"),
        pytest.param({"mode": "normal", "result_checks": None}, False, id="not-reported"),
        pytest.param(["not", "an", "object"], False, id="not-an-object"),
    ],
)
def test_the_batch_list_reads_raw_payloads(payload: object, *, advised: bool) -> None:
    """The list reads each payload leniently: unreadable checks advise nothing and fail nothing."""
    assert stored_advised(TRANSCRIBE, OK, payload) is advised
