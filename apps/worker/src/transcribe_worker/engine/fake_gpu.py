"""Fake GpuProbe with fixed figures, built in the engine process by the flow tests (no GPU, no NVML)."""

from transcribe_worker.engine.classes import GpuFacts
from transcribe_worker.engine.constants import (
    FAKE_GPU_MEMORY_TOTAL_MIB,
    FAKE_GPU_MEMORY_USED_MIB,
    FAKE_GPU_NAME,
)


class FakeGpuProbe:
    """GpuProbe reporting a fixed GPU and the same memory in use at every reading."""

    def facts(self) -> GpuFacts:
        """Return the fake GPU's figures."""
        return GpuFacts(
            name=FAKE_GPU_NAME,
            compute_capability="8.6",
            memory_total_mib=FAKE_GPU_MEMORY_TOTAL_MIB,
            driver="570.0",
            cuda_driver="12.8",
        )

    def memory_used_mib(self) -> float:
        """Return the fixed memory in use."""
        return FAKE_GPU_MEMORY_USED_MIB
