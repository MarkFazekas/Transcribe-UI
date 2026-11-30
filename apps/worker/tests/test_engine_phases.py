"""PhaseClock (laps measured on an injected clock) and finish_transcript (its phase times and aligned count)."""

from itertools import repeat

from transcribe_worker.engine.convert import PhaseClock, finish_transcript


def test_laps_become_phase_times() -> None:
    """Each lap is the time since the previous one; a phase never ended took no time."""
    readings = iter((0, 1, 3, 6))
    clock = PhaseClock(lambda: next(readings))  # starts at 0

    clock.lap("aligner")  # 1
    clock.lap("load")  # 3
    clock.lap("asr")  # 6

    phases = clock.phases(7)
    assert (phases.aligner_s, phases.load_s, phases.asr_s, phases.align_s, phases.aligned_segments) == (1, 2, 3, 0, 7)


def test_unaligned_transcript_has_no_aligned_segments() -> None:
    """`None` aligned segments: the transcript is unaligned and its phases count 0 aligned segments."""
    transcript = finish_transcript([], "hu", PhaseClock(repeat(0).__next__), None)
    assert transcript.phases is not None
    assert (transcript.aligned, transcript.phases.aligned_segments) == (False, 0)


def test_aligned_transcript_counts_its_segments() -> None:
    """An integer count: the transcript is aligned and its phases carry the count."""
    transcript = finish_transcript([], "hu", PhaseClock(repeat(0).__next__), 4)
    assert transcript.phases is not None
    assert (transcript.aligned, transcript.phases.aligned_segments) == (True, 4)
