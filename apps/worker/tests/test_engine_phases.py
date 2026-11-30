"""PhaseClock: laps measured on an injected clock."""

from transcribe_worker.engine.convert import PhaseClock


def test_laps_become_phase_times() -> None:
    """Each lap is the time since the previous one; a phase never ended took no time."""
    readings = iter((0, 1, 3, 6))
    clock = PhaseClock(lambda: next(readings))  # starts at 0

    clock.lap("aligner")  # 1
    clock.lap("load")  # 3
    clock.lap("asr")  # 6

    phases = clock.phases(7)
    assert (phases.aligner_s, phases.load_s, phases.asr_s, phases.align_s, phases.aligned_segments) == (1, 2, 3, 0, 7)
