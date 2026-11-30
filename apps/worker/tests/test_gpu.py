"""GPU log of the engine process (architecture §5.3 "GPU and pricing log"): NVML through ctypes, the memory sampler.

A fake NVML library stands in for `libnvidia-ml.so.1`: its functions receive the same ctypes
arguments as the real ones (pointers, string buffers) and write their figures through them.
"""

import ctypes
import itertools
import threading
from collections.abc import Callable, Iterator, Mapping
from types import MappingProxyType, SimpleNamespace

import pytest

from transcribe_worker.engine.classes import GpuFacts, PhaseTimes, Transcript
from transcribe_worker.engine.gpu import (
    NvmlMemory,
    NvmlProbe,
    cuda_version,
    describe_gpu,
    describe_runtime,
    unavailable_probe,
)
from transcribe_worker.engine.host import with_peak
from transcribe_worker.engine.sampler import MemorySampler, PeakMemory

MIB = 1024**2
TOTAL_MIB = 24564
USED_MIB = 1500
# NVML's code of an unsupported call (`NVML_ERROR_NOT_SUPPORTED`).
NOT_SUPPORTED = 3
# The CUDA version the fake driver supports, as NVML codes it (13.0).
NVML_CUDA = 13000
# The fake GPU's compute capability (8.6).
CAPABILITY_MAJOR = 8
CAPABILITY_MINOR = 6
# A short interval, so the sampler thread reads many times during a test.
FAST_INTERVAL_S = 0.005
STOP_TIMEOUT_S = 5.0
SAMPLER_THREAD = "gpu-memory-sampler"
# Readings the sampler test waits for: the one at the start and two from the thread.
WANTED_READINGS = 3
# Each reading of `counting_reader` is this many MiB above the previous one.
READING_STEP_MIB = 100
PEAK_MIB = 1234.5
# Seconds of the GPU self-test in the runtime line.
SELF_TEST_S = 1.25
NO_THREADS: tuple[threading.Thread, ...] = ()


def init() -> int:
    """Initialise NVML."""
    return 0


def device_handle(index: ctypes.c_uint, device: "ctypes._Pointer[ctypes.c_void_p]") -> int:
    """Return a handle for GPU `index`."""
    device.contents.value = index.value + 1
    return 0


def device_name(_device: ctypes.c_void_p, buffer: ctypes.Array[ctypes.c_char], _size: ctypes.c_uint) -> int:
    """Write the product name."""
    buffer.value = b"NVIDIA RTX A5000"
    return 0


def driver_version(buffer: ctypes.Array[ctypes.c_char], _size: ctypes.c_uint) -> int:
    """Write the driver version."""
    buffer.value = b"570.124.06"
    return 0


def cuda_driver_version(version: "ctypes._Pointer[ctypes.c_int]") -> int:
    """Write the CUDA version the driver supports."""
    version.contents.value = NVML_CUDA
    return 0


def compute_capability(
    _device: ctypes.c_void_p,
    major: "ctypes._Pointer[ctypes.c_int]",
    minor: "ctypes._Pointer[ctypes.c_int]",
) -> int:
    """Write the compute capability."""
    major.contents.value = CAPABILITY_MAJOR
    minor.contents.value = CAPABILITY_MINOR
    return 0


def memory_info(_device: ctypes.c_void_p, memory: "ctypes._Pointer[NvmlMemory]") -> int:
    """Write the total, free and used memory."""
    memory.contents.total = TOTAL_MIB * MIB
    memory.contents.used = USED_MIB * MIB
    memory.contents.free = (TOTAL_MIB - USED_MIB) * MIB
    return 0


def unsupported(*_arguments: object) -> int:
    """Refuse as NVML does for a call the GPU or driver does not support."""
    return NOT_SUPPORTED


# The NVML functions the probe calls, answering like the A5000 driver of an approved run.
NVML_FUNCTIONS: Mapping[str, Callable[..., int]] = MappingProxyType(
    {
        "nvmlInit_v2": init,
        "nvmlDeviceGetHandleByIndex_v2": device_handle,
        "nvmlDeviceGetName": device_name,
        "nvmlSystemGetDriverVersion": driver_version,
        "nvmlSystemGetCudaDriverVersion_v2": cuda_driver_version,
        "nvmlDeviceGetCudaComputeCapability": compute_capability,
        "nvmlDeviceGetMemoryInfo": memory_info,
    },
)


def fake_nvml() -> object:
    """Return the fake library (as `ctypes.CDLL`, a missing function is an AttributeError)."""
    return SimpleNamespace(**NVML_FUNCTIONS)


def old_driver_nvml() -> object:
    """Return a library without the compute capability call whose memory reading is not supported."""
    functions = {name: function for name, function in NVML_FUNCTIONS.items() if "Capability" not in name}
    return SimpleNamespace(**{**functions, "nvmlDeviceGetMemoryInfo": unsupported})


def missing_library() -> object:
    """Fail as `ctypes.CDLL` does without the NVIDIA driver."""
    msg = "libnvidia-ml.so.1: cannot open shared object file: No such file or directory"
    raise OSError(msg)


def test_nvml_figures_are_read() -> None:
    """Name, compute capability, total memory, driver and its CUDA version come from NVML; memory in use in MiB."""
    probe = NvmlProbe(fake_nvml)

    assert probe.facts() == GpuFacts(
        name="NVIDIA RTX A5000",
        compute_capability="8.6",
        memory_total_mib=TOTAL_MIB,
        driver="570.124.06",
        cuda_driver="13.0",
    )
    assert probe.memory_used_mib() == USED_MIB


def test_without_nvml_every_figure_is_unknown() -> None:
    """No NVML library (CI, tests, a host without the driver): nothing fails, the reason is kept."""
    probe = NvmlProbe(missing_library)

    facts = probe.facts()

    assert (facts.name, facts.memory_total_mib, facts.driver, probe.memory_used_mib()) == (None, None, None, None)
    assert (facts.nvml_error or "").startswith("OSError: libnvidia-ml.so.1")
    assert describe_gpu(facts).startswith("unknown, compute capability unknown, unknown total, driver unknown")


def test_a_field_nvml_cannot_read_stays_unknown() -> None:
    """A missing or unsupported call loses only its own figure; the others are read and the reasons kept."""
    facts = NvmlProbe(old_driver_nvml).facts()

    assert (facts.name, facts.compute_capability, facts.memory_total_mib, facts.cuda_driver) == (
        "NVIDIA RTX A5000",
        None,
        None,
        "13.0",
    )
    assert "nvmlDeviceGetMemoryInfo returned NVML error 3" in (facts.nvml_error or "")


def test_a_probe_that_cannot_be_built_reports_why() -> None:
    """The engine falls back to this when the configured probe cannot be built."""
    probe = unavailable_probe("ModuleNotFoundError: no module named 'gone'")

    assert probe.memory_used_mib() is None
    assert probe.facts().nvml_error == "GpuUnavailableError: ModuleNotFoundError: no module named 'gone'"


@pytest.mark.parametrize(("encoded", "version"), [(12080, "12.8"), (NVML_CUDA, "13.0"), (12040, "12.4")])
def test_nvml_cuda_versions(encoded: int, version: str) -> None:
    """NVML codes a CUDA version as major * 1000 + minor * 10."""
    assert cuda_version(encoded) == version


def test_gpu_lines_name_every_figure() -> None:
    """The GPU line shows the GPU and the driver; the runtime line the engine's versions and self-test time."""
    runtime = {"torch": "2.8.0+cu128", "torch_cuda": "12.8"}
    facts = NvmlProbe(fake_nvml).facts().model_copy(update={"runtime": runtime, "self_test_s": SELF_TEST_S})

    assert (
        describe_gpu(facts)
        == "NVIDIA RTX A5000, compute capability 8.6, 24564 MiB total, driver 570.124.06 (CUDA 13.0)"
    )
    assert describe_runtime(facts) == "torch 2.8.0+cu128, torch_cuda 12.8; GPU self-test 1.2 s"
    assert describe_runtime(GpuFacts()) == "unknown; GPU self-test unknown"


def sampler_threads() -> tuple[threading.Thread, ...]:
    """Return the running sampler threads."""
    return tuple(thread for thread in threading.enumerate() if thread.name == SAMPLER_THREAD)


class CountingReader:
    """Reads 100, 200, 300 ... MiB, recording each reading."""

    def __init__(self) -> None:
        """Start with no reading."""
        self.readings: list[float] = []
        self._next: Iterator[int] = itertools.count(READING_STEP_MIB, READING_STEP_MIB)

    def __call__(self) -> float:
        """Return the next reading."""
        reading = float(next(self._next))
        self.readings.append(reading)
        return reading


class FailingReader:
    """Fails every reading, counting the attempts."""

    def __init__(self) -> None:
        """Start with no attempt."""
        self.calls = 0

    def __call__(self) -> float:
        """Fail."""
        self.calls += 1
        msg = "NVML gone"
        raise OSError(msg)


def test_sampler_keeps_peak_and_stops_with_step() -> None:
    """Readings run on a daemon thread during the step; the thread is gone when the step ends."""
    reader = CountingReader()
    sampler = MemorySampler(reader, FAST_INTERVAL_S, STOP_TIMEOUT_S)
    peak = PeakMemory()
    pause = threading.Event()

    with sampler.sampling(peak):
        threads = sampler_threads()
        while len(reader.readings) < WANTED_READINGS:
            pause.wait(FAST_INTERVAL_S)

    taken = len(reader.readings)
    assert ([thread.daemon for thread in threads], sampler_threads()) == ([True], NO_THREADS)
    assert peak.mib == max(reader.readings)
    pause.wait(FAST_INTERVAL_S * 4)
    assert len(reader.readings) == taken, "the sampler read after the step ended"


def test_sampler_stops_when_the_step_raises() -> None:
    """A failing step still stops and joins the sampler thread; the error propagates."""
    sampler = MemorySampler(CountingReader(), FAST_INTERVAL_S, STOP_TIMEOUT_S)
    peak = PeakMemory()

    with pytest.raises(RuntimeError, match="engine failed"):
        run_failing_step(sampler, peak)

    assert (sampler_threads(), peak.mib is not None) == (NO_THREADS, True)


def run_failing_step(sampler: MemorySampler, peak: PeakMemory) -> None:
    """Run a step that fails while the sampler runs."""
    with sampler.sampling(peak):
        msg = "engine failed"
        raise RuntimeError(msg)


def test_a_failing_reading_stops_only_the_sampling(caplog: pytest.LogCaptureFixture) -> None:
    """The first reading fails: no thread starts, the peak is unknown, the step runs on."""
    reader = FailingReader()
    sampler = MemorySampler(reader, FAST_INTERVAL_S, STOP_TIMEOUT_S)
    peak = PeakMemory()

    with sampler.sampling(peak):
        threads = sampler_threads()

    assert (threads, peak.mib, reader.calls) == (NO_THREADS, None, 1)
    assert "GPU memory sampling stopped" in caplog.text


def test_without_nvml_no_sampler_thread_starts() -> None:
    """A reader that cannot read (None) starts no thread."""
    sampler = MemorySampler(NvmlProbe(missing_library).memory_used_mib, FAST_INTERVAL_S, STOP_TIMEOUT_S)
    peak = PeakMemory()

    with sampler.sampling(peak):
        threads = sampler_threads()

    assert (threads, peak.mib) == (NO_THREADS, None)


def test_the_peak_travels_with_the_phase_times() -> None:
    """The engine process puts the step's peak into the transcript's phase times (none: nothing to carry)."""
    phases = PhaseTimes(aligner_s=0, load_s=1, asr_s=2, align_s=3, aligned_segments=0)
    timed = Transcript(language="en", segments=(), aligned=False, phases=phases)
    untimed = Transcript(language="en", segments=(), aligned=False)

    carried = with_peak(timed, PEAK_MIB)

    assert carried.phases is not None
    assert (carried.phases.peak_memory_mib, carried.phases.busy_s) == (PEAK_MIB, 6)
    assert with_peak(untimed, PEAK_MIB) == untimed
