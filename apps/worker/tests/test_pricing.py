"""The pod's facts, the run's timeline and the pricing summary line (architecture §5.3 "GPU and pricing log")."""

import itertools
import logging
import os
import shlex
from pathlib import Path
from types import MappingProxyType

import pytest

from transcribe_worker.engine.classes import GpuFacts, PhaseTimes
from transcribe_worker.pipeline.pod import HostFacts, log_host, process_age_s, read_host_facts
from transcribe_worker.pipeline.pricing import RunFigures, Timeline, log_pricing, pricing_line
from transcribe_worker.pipeline.process import PhaseTotals

POD_LOGGER = "transcribe_worker.pipeline.pod"
PRICING_LOGGER = "transcribe_worker.pipeline.pricing"
RUN_ID = "01JDA4B7C8D9E0F1G2H3J4K5M6"
# A value only secret variables hold here; it must never reach the log.
SECRET_SENTINEL = "SENTINEL-6f1d-not-a-real-secret"  # noqa: S105 - a fake value to look for
SECRET_ENV = MappingProxyType(
    {
        "R2_ACCESS_KEY_ID": SECRET_SENTINEL,
        "R2_SECRET_ACCESS_KEY": SECRET_SENTINEL,
        "RUNPOD_API_KEY": SECRET_SENTINEL,
        "RUNPOD_SECRET_R2": SECRET_SENTINEL,
        "PUBLIC_KEY": SECRET_SENTINEL,
        "RUNPOD_PUBLIC_IP": SECRET_SENTINEL,
    },
)
POD_ENV = MappingProxyType(
    {"RUNPOD_POD_ID": "pod123", "RUNPOD_DC_ID": "EU-RO-1", "RUNPOD_GPU_COUNT": "1", "CUDA_VERSION": "12.8.1"},
)
VRAM_MIB = 24564
# Seconds of the GPU self-test.
SELF_TEST_S = 0.75
A5000 = GpuFacts(
    name="NVIDIA RTX A5000",
    compute_capability="8.6",
    memory_total_mib=VRAM_MIB,
    driver="570.124.06",
    cuda_driver="12.8",
    runtime={"torch": "2.8.0+cu128", "torch_cuda": "12.8"},
    self_test_s=SELF_TEST_S,
)
HOUR_S = 3600
HALF_HOUR_S = 1800
# Prefetch wait of the summary test's jobs (seconds).
WAIT_S = 2.5
# Decode seconds of the three jobs of the summary test (100, 50 and 150 s of engine time in all).
NORMAL_ASR_S = (94, 44)
CAREFUL_ASR_S = 144
# Peaks of the two normal jobs (MiB); the careful job's GPU memory was not read.
NORMAL_PEAKS_MIB = (9000, 10240.4)
# The summary test's worker: started at monotonic 100 s, 3 s after the entry.
WORKER_START = 100
ENTRY_AGE_S = 3
# Its timeline points (monotonic seconds).
ENGINE_READY = 141.5
FIRST_JOB = 142
LAST_JOB_END = 500
END = 520
NO_HOST = HostFacts(started=0)
# The pid whose age the /proc tests read.
ENTRY_PID = 42
# Seconds after the boot at which that process started (uptime is 1000.5 s).
ENTRY_START_S = 990
ENTRY_AGE_FROM_PROC_S = 10.5
# Numeric fields of /proc/<pid>/stat between the state (field 3) and `starttime` (field 22).
STAT_ZERO_FIELDS = 18
# Fields of /proc/<pid>/stat after the command name before `starttime` (fields 3-21).
STAT_FIELDS_BEFORE_START = ("S", *itertools.repeat("0", STAT_ZERO_FIELDS))


def phases(asr_s: float, peak_mib: float | None) -> PhaseTimes:
    """Return a job's engine phases: 1 s aligner, 2 s load, `asr_s` decode, 3 s align."""
    return PhaseTimes(aligner_s=1, load_s=2, asr_s=asr_s, align_s=3, aligned_segments=5, peak_memory_mib=peak_mib)


def summary_totals() -> PhaseTotals:
    """Return the sums of two normal jobs (1.5 h of audio) and a careful one (0.5 h), one more job without engine."""
    totals = PhaseTotals(jobs=4, wait_s=WAIT_S)
    totals.add_engine("a", phases(NORMAL_ASR_S[0], NORMAL_PEAKS_MIB[0]), "normal", HOUR_S)
    totals.add_engine("b", phases(NORMAL_ASR_S[1], NORMAL_PEAKS_MIB[1]), "normal", HALF_HOUR_S)
    totals.add_engine("c", phases(CAREFUL_ASR_S, None), "careful", HALF_HOUR_S)
    return totals


def summary_timeline() -> Timeline:
    """Return a timeline with every point reached."""
    host = HostFacts(started=WORKER_START, environment=tuple(POD_ENV.items()), entry_age_s=ENTRY_AGE_S)
    timeline = Timeline(host)
    timeline.mark_engine_ready(ENGINE_READY)
    timeline.mark_job_start(FIRST_JOB)
    timeline.mark_job_start(LAST_JOB_END)  # a later job's start is not the first
    timeline.mark_last_job_end(LAST_JOB_END)
    timeline.mark_end(END)
    return timeline


def test_summary_line_from_phase_data() -> None:
    """Two normal and one careful job: sums, pace, GPU share, timeline and peaks, in one key=value line."""
    line = pricing_line(RunFigures(RUN_ID, summary_totals(), A5000, summary_timeline()))

    assert line == (
        f'pricing summary: run_id={RUN_ID} pod_id=pod123 gpu="NVIDIA RTX A5000" cc=8.6 vram_total_mib=24564 '
        "driver=570.124.06 driver_cuda=12.8 torch_cuda=12.8 dc=EU-RO-1 self_test_s=0.8 "
        "jobs=4 engine_jobs=3 careful_jobs=1 audio_s=7200.0 busy_s=300.0 pace=24.00 gpu_share=0.96 wait_s=2.5 "
        "timeline_from=entry worker_start_s=3.0 engine_ready_s=44.5 first_job_s=45.0 last_job_end_s=403.0 "
        "end_s=423.0 gpu_mem_peak_mib_normal=10240 gpu_mem_peak_mib_careful=unknown "
        "normal_audio_s=5400.0 normal_busy_s=150.0 normal_pace=36.00 "
        "careful_audio_s=1800.0 careful_busy_s=150.0 careful_pace=12.00"
    )
    pairs = (pair.split("=", 1) for pair in shlex.split(line.removeprefix("pricing summary: ")))
    assert dict(pairs)["gpu"] == "NVIDIA RTX A5000"


def test_timeline_points_are_logged_as_reached(caplog: pytest.LogCaptureFixture) -> None:
    """Each point is logged once, when reached, in seconds from the entry's start."""
    caplog.set_level(logging.INFO, logger=PRICING_LOGGER)

    summary_timeline()

    assert [record.getMessage() for record in caplog.records if record.name == PRICING_LOGGER] == [
        "timeline: engine ready at 44.5 s from the entry start",
        "timeline: first job start at 45.0 s from the entry start",
        "timeline: last job end at 403.0 s from the entry start",
        "timeline: worker end at 423.0 s from the entry start",
    ]


def test_summary_when_failing_before_first_job() -> None:
    """Nothing known (no NVML, no Runpod, no entry age, no job): every figure is `unknown`, the counts 0."""
    timeline = Timeline(NO_HOST)
    timeline.mark_end(WORKER_START)

    line = pricing_line(RunFigures(RUN_ID, PhaseTotals(), None, timeline))

    assert line.startswith(
        f"pricing summary: run_id={RUN_ID} pod_id=unknown gpu=unknown cc=unknown vram_total_mib=unknown "
        "driver=unknown driver_cuda=unknown torch_cuda=unknown dc=unknown self_test_s=unknown "
        "jobs=0 engine_jobs=0 careful_jobs=0 audio_s=0.0 busy_s=0.0 pace=unknown gpu_share=unknown ",
    )
    assert (
        " timeline_from=worker worker_start_s=unknown engine_ready_s=unknown first_job_s=unknown "
        "last_job_end_s=unknown end_s=100.0 gpu_mem_peak_mib_normal=unknown gpu_mem_peak_mib_careful=unknown "
    ) in line


def test_gpu_name_falls_back_to_torch() -> None:
    """Without NVML the device name torch reported names the GPU; quotes are escaped."""
    gpu = GpuFacts(nvml_error="OSError: no NVML", runtime={"torch_device": 'NVIDIA "RTX" A4500'})

    line = pricing_line(RunFigures(RUN_ID, PhaseTotals(), gpu, Timeline(NO_HOST)))

    assert r'gpu="NVIDIA \"RTX\" A4500" cc=unknown ' in line


def test_start_lines_hold_no_secret(caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    """Only allowlisted pod variables are read and logged; secret values never are."""
    caplog.set_level(logging.INFO, logger=POD_LOGGER)
    host = read_host_facts({**SECRET_ENV, **POD_ENV}, started=5, proc_root=tmp_path)

    log_host(host)

    assert host.environment == (
        ("RUNPOD_POD_ID", "pod123"),
        ("RUNPOD_DC_ID", "EU-RO-1"),
        ("RUNPOD_GPU_COUNT", "1"),
        ("CUDA_VERSION", "12.8.1"),
    )
    messages = [record.getMessage() for record in caplog.records if record.name == POD_LOGGER]
    assert messages == [
        "pod environment: RUNPOD_POD_ID='pod123', RUNPOD_DC_ID='EU-RO-1', RUNPOD_GPU_COUNT='1', CUDA_VERSION='12.8.1'",
        "timeline: entry start unknown; the times count from the worker's start",
    ]
    assert SECRET_SENTINEL not in caplog.text


def write_proc(root: Path, stat: str) -> None:
    """Write a fake /proc with an uptime of 1000.5 s and the entry's stat."""
    (root / str(ENTRY_PID)).mkdir()
    (root / "uptime").write_text("1000.50 3000.00\n", encoding="ascii")
    (root / str(ENTRY_PID) / "stat").write_text(stat, encoding="utf-8")


def test_entry_age_from_proc(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """The age is the uptime minus the entry's start time; a command name with spaces and parentheses is skipped."""
    caplog.set_level(logging.INFO, logger=POD_LOGGER)
    start_ticks = ENTRY_START_S * os.sysconf("SC_CLK_TCK")
    after_name = " ".join((*STAT_FIELDS_BEFORE_START, str(start_ticks), "0"))
    write_proc(tmp_path, f"{ENTRY_PID} (python (odd) name) {after_name}\n")

    host = read_host_facts({}, started=0, proc_root=tmp_path, entry_pid=ENTRY_PID)
    log_host(host)

    assert host.entry_age_s == pytest.approx(ENTRY_AGE_FROM_PROC_S)
    assert "timeline: entry start; the worker started 10.5 s after it" in caplog.text


@pytest.mark.parametrize("stat", ["", "42 (python) S 0", f"42 (python) {' '.join(STAT_FIELDS_BEFORE_START)} x 0"])
def test_unreadable_entry_age_is_unknown(tmp_path: Path, stat: str) -> None:
    """A missing, short or garbled stat gives no age instead of an error."""
    write_proc(tmp_path, stat)

    ages = (process_age_s(tmp_path, ENTRY_PID), process_age_s(tmp_path / "missing", ENTRY_PID))

    assert ages == (None, None)


def broken_line(_figures: RunFigures) -> str:
    """Fail as a bug in the summary would."""
    msg = "summary bug"
    raise ValueError(msg)


def test_a_failing_summary_is_logged_not_raised(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The summary is built while the run ends: a bug in it must not hide the run's own outcome."""
    monkeypatch.setattr("transcribe_worker.pipeline.pricing.pricing_line", broken_line)

    log_pricing(RunFigures(RUN_ID, PhaseTotals(), None, Timeline(NO_HOST)))

    assert "could not build the pricing summary" in caplog.text
