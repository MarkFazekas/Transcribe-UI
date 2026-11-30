"""What the engine process reports: transcripts (times in seconds from the audio start), the GPU and its start."""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, NonNegativeFloat, NonNegativeInt, model_validator

from transcribe_contracts.classes import EngineInfo
from transcribe_contracts.diagnostic import DiagnosticFrame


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

    aligner_s: NonNegativeFloat
    load_s: NonNegativeFloat
    asr_s: NonNegativeFloat
    align_s: NonNegativeFloat
    aligned_segments: NonNegativeInt
    # Highest device-wide GPU memory in use during the step (MiB); None when it could not be read.
    peak_memory_mib: NonNegativeFloat | None = None

    @property
    def busy_s(self) -> float:
        """Return the step's engine seconds: the four phases together."""
        return self.aligner_s + self.load_s + self.asr_s + self.align_s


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


class GpuFacts(EngineModel):
    """The GPU and the CUDA stack the engine runs on (log only); None means unknown."""

    name: str | None = None
    compute_capability: str | None = None
    memory_total_mib: NonNegativeFloat | None = None
    driver: str | None = None
    # Newest CUDA version the driver supports.
    cuda_driver: str | None = None
    # Why NVML could not be read (fully or for some fields); None when everything was read.
    nvml_error: str | None = None
    # Versions the engine reports (torch, the CUDA it was built for, cuDNN, CTranslate2).
    runtime: dict[str, str] = Field(default_factory=dict)
    # Seconds the GPU self-test took at the last successful engine start; None before one.
    self_test_s: NonNegativeFloat | None = None


class ReadyReport(EngineModel):
    """The engine process's "ready" message: what the parent keeps of a started engine."""

    # The settings of normal and careful mode, in that order.
    modes: tuple[EngineInfo, EngineInfo]
    # Versions the engine reports (`GpuFacts.runtime`).
    runtime: dict[str, str]
    # Seconds the GPU self-test took.
    self_test_s: NonNegativeFloat


class StartFailure(EngineModel):
    """The engine process's "start_failed" message: why the engine could not start, for the GPU report.

    Built in the engine process, so the frames are the child's own; every text is sanitized there.
    """

    # Where the start failed: `model_load`, `self_test_decode` or `self_test_torch`.
    stage: str
    # The sanitized error text (the self-test's names the GPU and the step's error).
    error: str
    # Exception types, the error first, then its causes.
    exceptions: tuple[str, ...] = ()
    # The last frames of the error's traceback, innermost last.
    frames: tuple[DiagnosticFrame, ...] = ()
    # Versions the engine module reports, read before the models load (`GpuFacts.runtime`).
    runtime: dict[str, str] = Field(default_factory=dict)
