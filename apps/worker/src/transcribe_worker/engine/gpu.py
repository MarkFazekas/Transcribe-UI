"""GPU figures for the log (pricing, the VRAM gate), read through NVML with ctypes.

Used in the engine process only: it already holds the run's only CUDA context, and NVML adds
none (a `torch.cuda` call in the parent would add a second context to the device-wide figure).
NVML (`libnvidia-ml.so.1`) is mounted by the NVIDIA container runtime; without it (CI, tests,
a host without the library) every figure is unknown and nothing fails. Memory is read
device-wide, so it includes CTranslate2's allocations, which torch's counters do not see.
"""

import ctypes
from collections.abc import Callable
from functools import partial
from typing import Any

from transcribe_worker.engine.classes import GpuFacts
from transcribe_worker.engine.constants import (
    BYTES_PER_MIB,
    NVML_CUDA_MAJOR_FACTOR,
    NVML_CUDA_MINOR_FACTOR,
    NVML_DEVICE_INDEX,
    NVML_DRIVER_BUFFER_SIZE,
    NVML_LIBRARY,
    NVML_NAME_BUFFER_SIZE,
    NVML_SUCCESS,
    UNKNOWN,
)


class NvmlError(RuntimeError):
    """An NVML call returned an error code."""

    def __init__(self, function: str, code: object) -> None:
        """Name the failed function and its return code."""
        super().__init__(f"{function} returned NVML error {code}")


# Reads one GPU figure.
type Reading[FieldT] = Callable[[], FieldT]


class GpuUnavailableError(OSError):
    """The GPU cannot be read through the configured probe."""


class NvmlMemory(ctypes.Structure):
    """NVML's `nvmlMemory_t` (bytes)."""

    _fields_ = (  # noqa: WPS120 - the attribute name ctypes requires
        ("total", ctypes.c_ulonglong),
        ("free", ctypes.c_ulonglong),
        ("used", ctypes.c_ulonglong),
    )


def load_nvml() -> object:
    """Load the NVML shared library.

    Raises:
        OSError: The library is not there (no NVIDIA driver in this container).
    """
    return ctypes.CDLL(NVML_LIBRARY)


def describe_error(error: BaseException) -> str:
    """Return an error as 'Type: message'."""
    return f"{type(error).__name__}: {error}"


def describe_gpu(gpu: GpuFacts) -> str:
    """Return the GPU facts as one log text; an unknown figure reads 'unknown'."""
    total = UNKNOWN if gpu.memory_total_mib is None else f"{gpu.memory_total_mib:.0f} MiB"
    driver = _known(gpu.driver)
    cuda = _known(gpu.cuda_driver)
    capability = _known(gpu.compute_capability)
    device = f"{_known(gpu.name)}, compute capability {capability}, {total} total"
    text = f"{device}, driver {driver} (CUDA {cuda})"
    if gpu.nvml_error:
        return f"{text}; NVML: {gpu.nvml_error}"
    return text


def describe_runtime(gpu: GpuFacts) -> str:
    """Return the engine's runtime versions as one log text."""
    versions = [" ".join(entry) for entry in gpu.runtime.items()]
    return ", ".join(versions) or UNKNOWN


def architecture(gpu: GpuFacts) -> str:
    """Return the GPU's architecture as CUDA names it ('sm_86' for compute capability 8.6)."""
    capability = gpu.compute_capability
    return f"sm_{UNKNOWN if capability is None else capability.replace('.', '')}"


def cuda_version(encoded: int) -> str:
    """Return an NVML CUDA version (major * 1000 + minor * 10) as 'major.minor'."""
    major, rest = divmod(encoded, NVML_CUDA_MAJOR_FACTOR)
    return f"{major}.{rest // NVML_CUDA_MINOR_FACTOR}"


class Nvml:
    """The NVML calls used, on a loaded library; each raises NvmlError (AttributeError if missing)."""

    def __init__(self, library: object) -> None:
        """Initialise NVML on the loaded library.

        Raises:
            NvmlError: NVML could not be initialised.
        """
        self._library = library
        self._call("nvmlInit_v2")

    def device(self) -> ctypes.c_void_p:
        """Return the handle of the GPU whose figures are read."""
        device = ctypes.c_void_p()
        self._call("nvmlDeviceGetHandleByIndex_v2", ctypes.c_uint(NVML_DEVICE_INDEX), ctypes.pointer(device))
        return device

    def name(self, device: ctypes.c_void_p) -> str:
        """Return the GPU's product name."""
        return self._text("nvmlDeviceGetName", NVML_NAME_BUFFER_SIZE, device)

    def driver(self) -> str:
        """Return the driver's version."""
        return self._text("nvmlSystemGetDriverVersion", NVML_DRIVER_BUFFER_SIZE)

    def cuda_driver(self) -> str:
        """Return the newest CUDA version the driver supports ('major.minor')."""
        encoded = ctypes.c_int()
        self._call("nvmlSystemGetCudaDriverVersion_v2", ctypes.pointer(encoded))
        return cuda_version(encoded.value)

    def compute_capability(self, device: ctypes.c_void_p) -> str:
        """Return the GPU's CUDA compute capability ('major.minor')."""
        major = ctypes.c_int()
        minor = ctypes.c_int()
        pointers = (ctypes.pointer(major), ctypes.pointer(minor))
        self._call("nvmlDeviceGetCudaComputeCapability", device, *pointers)
        return f"{major.value}.{minor.value}"

    def memory(self, device: ctypes.c_void_p) -> NvmlMemory:
        """Return the GPU's total, free and used memory (bytes, device-wide)."""
        memory = NvmlMemory()
        self._call("nvmlDeviceGetMemoryInfo", device, ctypes.pointer(memory))
        return memory

    def _text(self, function: str, size: int, *arguments: object) -> str:
        """Call a function that writes a text into a buffer of `size` bytes given after `arguments`."""
        buffer = ctypes.create_string_buffer(size)
        self._call(function, *arguments, buffer, ctypes.c_uint(size))
        return buffer.value.decode(errors="replace")

    def _call(self, function: str, *arguments: object) -> None:
        nvml_function: Any = getattr(self._library, function)
        code = nvml_function(*arguments)
        if code != NVML_SUCCESS:
            raise NvmlError(function, code)


class NvmlProbe:
    """GpuProbe reading the first GPU through NVML; every figure is unknown when NVML is missing."""

    def __init__(self, load: Callable[[], object] = load_nvml) -> None:
        """Load and initialise NVML and find the GPU; a failure is kept, never raised."""
        self._nvml: Nvml | None = None
        self._device = ctypes.c_void_p()
        self._error: str | None = None
        try:
            nvml = Nvml(load())
            self._device = nvml.device()
        except (OSError, AttributeError, NvmlError) as error:
            self._error = describe_error(error)
        else:
            self._nvml = nvml

    def facts(self) -> GpuFacts:
        """Return what NVML tells about the GPU; a field it cannot read stays None (reason kept)."""
        nvml = self._nvml
        if nvml is None:
            return GpuFacts(nvml_error=self._error)
        device = self._device
        errors: list[str] = []
        memory = _field(lambda: nvml.memory(device), errors)
        return GpuFacts(
            name=_field(lambda: nvml.name(device), errors),
            compute_capability=_field(lambda: nvml.compute_capability(device), errors),
            memory_total_mib=None if memory is None else _mib(memory.total),
            driver=_field(nvml.driver, errors),
            cuda_driver=_field(nvml.cuda_driver, errors),
            nvml_error="; ".join(errors) or None,
        )

    def memory_used_mib(self) -> float | None:
        """Return the device-wide memory in use (MiB), or None without NVML.

        Raises:
            NvmlError: The reading failed.
        """
        if self._nvml is None:
            return None
        return _mib(self._nvml.memory(self._device).used)


def unavailable_probe(reason: str) -> NvmlProbe:
    """Return a probe whose every figure is unknown, giving `reason` (the configured probe could not be built)."""
    return NvmlProbe(partial(_refuse, reason))


def _field[FieldT](read: Reading[FieldT], errors: list[str]) -> FieldT | None:
    """Return one figure, or None with the reason added to `errors`."""
    try:
        figure = read()
    except (AttributeError, NvmlError) as error:
        errors.append(describe_error(error))
        figure = None
    return figure


def _refuse(reason: str) -> object:
    raise GpuUnavailableError(reason)


def _mib(size: int) -> float:
    """Return a byte count in MiB."""
    return size / BYTES_PER_MIB


def _known(figure: str | None) -> str:
    return UNKNOWN if figure is None else figure
