"""Transcript returned by a transcription engine (times in seconds from the audio start)."""

from time import perf_counter
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, NonNegativeFloat, NonNegativeInt, model_validator


class EngineModel(BaseModel):
    """Base of the engine models: immutable, unknown fields refused."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Word(EngineModel):
    """One recognised word; times are None when alignment could not place it."""

    text: str
    start: NonNegativeFloat | None = None
    end: NonNegativeFloat | None = None

    @property
    def timed(self) -> bool:
        """Return True when the word has start and end times."""
        return self.start is not None

    @model_validator(mode="after")
    def _check_times(self) -> Self:
        if (self.start is None) != (self.end is None):
            msg = "a word has both times or neither"
            raise ValueError(msg)
        return self


class Segment(EngineModel):
    """One stretch of speech as the engine returned it."""

    start: NonNegativeFloat
    end: NonNegativeFloat
    text: str
    words: tuple[Word, ...] = ()


class PhaseTimes(EngineModel):
    """How long the engine spent on each phase of one job (log only; never part of a result)."""

    load_s: NonNegativeFloat
    asr_s: NonNegativeFloat
    align_s: NonNegativeFloat
    aligned_segments: NonNegativeInt


class PhaseClock:
    """Measures the consecutive phases of one job (load, asr, align) with `perf_counter`."""

    def __init__(self) -> None:
        """Start the first phase."""
        self._mark = perf_counter()
        self._laps: dict[str, float] = {}

    def lap(self, phase: Literal["load", "asr", "align"]) -> None:
        """End the running phase, named `phase`, and start the next one."""
        now = perf_counter()
        self._laps[phase] = now - self._mark
        self._mark = now

    def phases(self, aligned_segments: int) -> PhaseTimes:
        """Return the laps so far (a phase never ended took no time) with the aligned segment count."""
        return PhaseTimes(
            load_s=self._laps.get("load", 0),
            asr_s=self._laps.get("asr", 0),
            align_s=self._laps.get("align", 0),
            aligned_segments=aligned_segments,
        )


class Transcript(EngineModel):
    """Whole transcript of one audio file in one language."""

    language: str
    segments: tuple[Segment, ...]
    aligned: bool
    phases: PhaseTimes | None = None

    @property
    def text(self) -> str:
        """Return the full text, segments joined by spaces."""
        texts = (segment.text.strip() for segment in self.segments)
        return " ".join(text for text in texts if text)
