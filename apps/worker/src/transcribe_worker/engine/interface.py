"""What the pipeline needs from a transcription engine, and what the engine process reads from the GPU."""

from pathlib import Path
from typing import Protocol

from transcribe_contracts.classes import EngineInfo
from transcribe_worker.engine.classes import GpuFacts, Transcript


class Transcriber(Protocol):
    """A loaded transcription engine; one instance transcribes many files one after the other.

    Implementations keep the speech model loaded between calls and the alignment model of the
    last language; a call with another language releases the previous alignment model first.
    The module that defines one may also define `runtime_versions() -> dict[str, str]` (the
    versions of its stack, log only), which the engine process calls before building it.
    """

    def settings(self, *, careful: bool) -> EngineInfo:
        """Return the settings recorded with every result of the given mode."""

    def self_test_decode(self) -> None:
        """Run the GPU self-test's first step: the speech model's decode on a little silence.

        Raises:
            Exception: The GPU cannot run it (e.g. no kernels for its architecture); no job could.
        """

    def self_test_torch(self) -> None:
        """Run the GPU self-test's second step: the torch kernels the alignment needs, once.

        Raises:
            Exception: The GPU cannot run them; no aligned job could.
        """

    def transcribe(self, audio: Path, language: str, *, careful: bool) -> Transcript:
        """Transcribe a 16 kHz mono WAV file in the given (forced) language.

        Args:
            audio: Decoded audio (16 kHz, mono, 16-bit PCM WAV).
            language: Spoken language code; no detection is done.
            careful: Use the slower, stricter decoding (beam search, temperature fallback,
                no conditioning on previous text) instead of the fast batched one.

        Raises:
            Exception: Any failure; the caller marks the job failed and continues.
        """


class GpuProbe(Protocol):
    """Reads the GPU from the engine process (the one process holding a CUDA context).

    Built once per engine process; never raises from its constructor (an unreadable GPU makes
    every figure unknown).
    """

    def facts(self) -> GpuFacts:
        """Return the GPU's name, compute capability, total memory and driver versions."""

    def memory_used_mib(self) -> float | None:
        """Return the device-wide memory in use (MiB), or None when it cannot be read.

        Raises:
            Exception: Reading failed; the sampler stops for the rest of the step.
        """
