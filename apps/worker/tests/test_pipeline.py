"""Flow tests of the worker pipeline (architecture §5.3): moto S3, scripted fake engine.

The fake engine runs in a real engine process (spawn), so crashes and hangs are real. Audio
objects hold fake-engine scripts; the decoder copies them instead of running ffmpeg.
"""

import errno
import itertools
import json
import logging
import shlex
import shutil
import sys
import wave
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from types import MappingProxyType

import boto3
import pytest
from moto import mock_aws

from transcribe_contracts import layout, reading
from transcribe_contracts.classes import (
    AudioObject,
    EngineInfo,
    JobResult,
    Manifest,
    ManifestItem,
    RunLease,
    RunStatus,
    TranscribeJob,
    TranscriptionMode,
)
from transcribe_worker.engine import constants as engine_constants
from transcribe_worker.engine.classes import Transcript
from transcribe_worker.engine.host import EngineError, EngineProcess
from transcribe_worker.pipeline import pod
from transcribe_worker.pipeline.audio import AudioCache, DiskFullError, decode_to_wav
from transcribe_worker.pipeline.config import R2Settings, WorkerConfig
from transcribe_worker.pipeline.constants import ENGINE_FACTORIES, EXIT_FAILED, EXIT_OK, LOG_FILE_NAME
from transcribe_worker.pipeline.logs import JsonFormatter
from transcribe_worker.pipeline.ports import WorkerPorts
from transcribe_worker.pipeline.runner import run_worker
from transcribe_worker.pipeline.storage import ObjectStore, S3ObjectStore

BUCKET = "transcribe-test"
RUN_ID = "01JDA4B7C8D9E0F1G2H3J4K5M6"
EARLIER_RUN_ID = "01JDA4B7C8D9E0F1G2H3J4K5M7"
# The runs of these tests; `put_batch` lists a batch in the lease of each.
LEASED_RUN_IDS = (RUN_ID, EARLIER_RUN_ID)
BATCH_A = "batch_20261126_143005"
BATCH_B = "batch_20261126_150000"
START = datetime.fromisoformat("2026-11-26T12:00:00+00:00")
ENGLISH = "en"
HUNGARIAN = "hu"
# A language WhisperX has no alignment model for (the fake engine then runs unaligned).
UNALIGNED = "sw"
JSON_TYPE = "application/json"
OK = "ok"
FAILED = "failed"
# Logger of the disk use lines (`pipeline/audio.py`).
DISK_LOGGER = "transcribe_worker.pipeline.audio"
ENGINE_START_TIMEOUT_S = 60.0
DEFAULT_JOB_TIMEOUT_S = 600.0
SHORT_JOB_TIMEOUT_S = 3.0
# Seconds the "quit" engine has to die after its answer (it exits 0.1 s later; generous for a loaded machine).
IDLE_DEATH_WAIT_S = 30.0
MAX_RUNTIME_S = 7200
AUDIO_DURATION_S = 5.0
FAKE_SECRET = "test-secret"  # noqa: S105 - a fake credential for the moto bucket
SPEECH = b"FAKE:say Hello world. This is a test."
HUNGARIAN_SPEECH = "FAKE:say Szia világ. Ez egy próba.".encode()
ITEM_IDS = (
    "01JDA3Q5Z8V9K2M4N6P8R0T2W1",
    "01JDA3Q5Z8V9K2M4N6P8R0T2W2",
    "01JDA3Q5Z8V9K2M4N6P8R0T2W3",
    "01JDA3Q5Z8V9K2M4N6P8R0T2W4",
)
SOURCE_RATE_HZ = 44100
DECODED_FORMAT = (1, 2, 16000)
CACHE_LIMIT_BYTES = 250
CACHED_OBJECT_BYTES = 100
# Logger of the per-job pipeline (the job's start and done lines).
PROCESS_LOGGER = "transcribe_worker.pipeline.process"
NORMAL: TranscriptionMode = "normal"
CAREFUL: TranscriptionMode = "careful"
# The fake engine's loop segment as a repeat reports it (case-folded, punctuation dropped).
LOOP_KEY = "thank you for watching"
# A worker started at monotonic 0 outside Runpod (no pod variables, container age unknown).
NO_HOST = pod.HostFacts(started=0)
# What each job's engine line says after its segment count, in normal mode, with the fake GPU probe.
NORMAL_GPU = "; normal mode, 5 s of audio, peak GPU memory 4321 MiB"
# Loggers of the GPU start line, the pricing summary and timeline, and the pod's facts.
HOST_LOGGER = "transcribe_worker.engine.host"
PRICING_LOGGER = "transcribe_worker.pipeline.pricing"
POD_LOGGER = "transcribe_worker.pipeline.pod"
# The pricing summary of a careful and a normal job on the fake engine and probe, its times left out.
SUMMARY_FIELDS = MappingProxyType(
    {
        "run_id": RUN_ID,
        "pod_id": "pod-test",
        "gpu": "Fake GPU",
        "cc": "8.6",
        "vram_total_mib": "24564",
        "driver": "570.0",
        "driver_cuda": "12.8",
        "torch_cuda": "unknown",
        "dc": "EU-RO-1",
        "jobs": "2",
        "engine_jobs": "2",
        "audio_s": "10.0",
        "busy_s": "11.0",
        "pace": "0.91",
        "timeline_from": "worker",
        "worker_start_s": "unknown",
        "gpu_mem_peak_mib_normal": "4321",
        "gpu_mem_peak_mib_careful": "4321",
        "normal_jobs": "1",
        "normal_audio_s": "5.0",
        "normal_busy_s": "5.5",
        "normal_pace": "0.91",
        "careful_jobs": "1",
        "careful_audio_s": "5.0",
        "careful_busy_s": "5.5",
        "careful_pace": "0.91",
    },
)


class OutageError(ConnectionError):
    """Simulated R2 failure."""

    def __init__(self) -> None:
        """Create the error with a recognisable message."""
        super().__init__("R2 unreachable")


@dataclass(frozen=True)
class Source:
    """One test media item: its fake-engine script and the languages to transcribe."""

    script: bytes
    languages: tuple[str, ...] = (ENGLISH,)
    mode: TranscriptionMode = NORMAL


SPEECH_SOURCE = Source(SPEECH)
ONE_SPEECH = (SPEECH_SOURCE,)


@dataclass(frozen=True)
class FailingStore:
    """ObjectStore wrapper that fails chosen operations."""

    inner: ObjectStore
    fail_list: bool = False
    fail_new: str | None = None
    fail_download: bool = False

    def list_keys(self, prefix: str) -> list[str]:
        """List, or fail when asked to."""
        if self.fail_list:
            raise OutageError
        return self.inner.list_keys(prefix)

    def read(self, key: str) -> bytes | None:
        """Read from the wrapped store."""
        return self.inner.read(key)

    def download(self, key: str, target: Path) -> None:
        """Download from the wrapped store, or fail when asked to."""
        if self.fail_download:
            raise OutageError
        self.inner.download(key, target)

    def write(self, key: str, body: bytes, content_type: str) -> None:
        """Write to the wrapped store."""
        self.inner.write(key, body, content_type)

    def write_new(self, key: str, body: bytes, content_type: str) -> bool:
        """Write to the wrapped store, or fail for the chosen key."""
        if key == self.fail_new:
            raise OutageError
        return self.inner.write_new(key, body, content_type)


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Iterator[S3ObjectStore]:
    """Return an S3ObjectStore on an empty moto bucket."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", FAKE_SECRET)
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        yield S3ObjectStore(client, BUCKET)


@pytest.fixture
def config(tmp_path: Path) -> WorkerConfig:
    """Return a worker configuration using folders under tmp_path and the fake engine."""
    r2 = R2Settings.model_validate(
        {
            "endpoint_url": "https://example.r2.cloudflarestorage.com",
            "bucket": BUCKET,
            "access_key_id": "id",
            "secret_access_key": FAKE_SECRET,
        },
    )
    return WorkerConfig(
        run_id=RUN_ID,
        pod_id="pod-test",
        max_runtime_s=MAX_RUNTIME_S,
        r2=r2,
        backup_dir=tmp_path / "backups",
        work_dir=tmp_path / "work",
        audio_cache_gb=1,
        engine_factory=ENGINE_FACTORIES["fake"],
        job_timeout_min_s=DEFAULT_JOB_TIMEOUT_S,
    )


def raise_outage() -> None:
    """Raise an OutageError (gives it a real traceback)."""
    raise OutageError


@pytest.fixture
def run_once(store: S3ObjectStore, config: WorkerConfig) -> Callable[[], int]:
    """Return a function running the worker once on the test bucket with the test config."""
    return partial(run, store, config)


def make_clock() -> Callable[[], datetime]:
    """Return a clock that advances one second per call."""
    ticks = itertools.count()
    return lambda: START + timedelta(seconds=next(ticks))


def make_monotonic() -> Callable[[], float]:
    """Return a monotonic clock that advances one second per call."""
    ticks = itertools.count()
    return lambda: float(next(ticks))


def copy_decode(source: Path, target: Path) -> None:
    """Decoder that keeps the fake-engine script."""
    shutil.copyfile(source, target)


def make_item(store: ObjectStore, batch_id: str, item_id: str, source: Source) -> ManifestItem:
    """Upload one item's audio and return its manifest entry."""
    key = layout.audio_key(batch_id, item_id, "opus", None)
    store.write(key, source.script, "audio/ogg")
    size = len(source.script)
    audio = AudioObject(
        object_key=key,
        track_index=None,
        extension="opus",
        codec="opus",
        duration_s=AUDIO_DURATION_S,
        size_bytes=size,
    )
    jobs = [TranscribeJob(language=language, mode=source.mode, audio_object_key=key) for language in source.languages]
    return ManifestItem(
        item_id=item_id,
        original_path=f"/media/{item_id}.opus",
        source_size=size,
        source_mtime_ns=0,
        media_kind="audio",
        audio=(audio,),
        jobs=tuple(jobs),
    )


def put_batch(store: ObjectStore, batch_id: str, sources: Sequence[Source], *, leased: bool = True) -> list[str]:
    """Upload the audio and the manifest (last) of a batch and list it in the test runs' leases; return the item ids."""
    entries = [make_item(store, batch_id, item_id, source) for item_id, source in zip(ITEM_IDS, sources, strict=False)]
    manifest = Manifest(
        batch_id=batch_id, created_at=START, scan_root="/media", path_flavor="posix", items=tuple(entries)
    )
    store.write(layout.manifest_key(batch_id), manifest.model_dump_json().encode(), JSON_TYPE)
    if leased:
        lease_batch(store, batch_id)
    return [entry.item_id for entry in entries]


def lease_batch(store: ObjectStore, batch_id: str) -> None:
    """Add the batch to the lease of every test run (as the launching desktop lists its scope)."""
    for run_id in LEASED_RUN_IDS:
        key = layout.run_lease_key(run_id)
        body = store.read(key)
        listed = () if body is None else RunLease.model_validate_json(body).batch_ids
        lease = RunLease(run_id=run_id, batch_ids=(*listed, batch_id), deadline_at=START + timedelta(days=2))
        store.write(key, lease.model_dump_json().encode(), JSON_TYPE)


def job_result(batch_id: str, item_id: str, run_id: str) -> JobResult:
    """Return the `no_speech` result of an English job."""
    return JobResult(
        batch_id=batch_id,
        item_id=item_id,
        language=ENGLISH,
        mode=NORMAL,
        run_id=run_id,
        status="no_speech",
        aligned=True,
        cue_count=0,
        audio_duration_s=AUDIO_DURATION_S,
        started_at=START,
        finished_at=START,
        engine=EngineInfo(name="fake", version="1", model="fake", compute_type=NORMAL, batch_size=1),
    )


def run(
    store: ObjectStore,
    config: WorkerConfig,
    decode: Callable[[Path, Path], None] = copy_decode,
    host: pod.HostFacts = NO_HOST,
) -> int:
    """Run the worker once with a fresh fake engine process (and the fake GPU probe)."""
    engine = EngineProcess(config.engine_factory, ENGINE_START_TIMEOUT_S, engine_constants.FAKE_GPU_PROBE_FACTORY)
    ports = WorkerPorts(
        store=store,
        engine=engine,
        decode=decode,
        now=make_clock(),
        monotonic=make_monotonic(),
        host=host,
    )
    return run_worker(config, ports)


def read_result(store: ObjectStore, batch_id: str, item_id: str, language: str = ENGLISH) -> JobResult:
    """Read a job result from the store."""
    key = layout.result_json_key(batch_id, item_id, language)
    body = store.read(key)
    assert body is not None, key
    return reading.read_job_result(key, body)


def read_subtitle(store: ObjectStore, batch_id: str, item_id: str, language: str = ENGLISH) -> str:
    """Read a subtitle from the store."""
    body = store.read(layout.result_srt_key(batch_id, item_id, language))
    assert body is not None
    return body.decode()


def summary_counts(store: ObjectStore, batch_id: str) -> tuple[int, int, int]:
    """Return (ok, no_speech, failed) from the batch summary."""
    key = layout.done_key(batch_id)
    body = store.read(key)
    assert body is not None, key
    counts = reading.read_batch_summary(key, body).counts
    return counts.ok, counts.no_speech, counts.failed


def finished_batches(store: ObjectStore) -> list[str]:
    """Return the test batches that have `_done.json`."""
    return [batch_id for batch_id in (BATCH_A, BATCH_B) if store.read(layout.done_key(batch_id)) is not None]


def status_progress(store: ObjectStore) -> tuple[str, int, int]:
    """Return the run status's state, done jobs and total jobs."""
    status = read_status(store)
    return status.state, status.done_jobs, status.total_jobs


def read_status(store: ObjectStore) -> RunStatus:
    """Read the run status of RUN_ID."""
    key = layout.run_status_key(RUN_ID)
    body = store.read(key)
    assert body is not None
    return reading.read_run_status(key, body)


def test_jobs_run_language_by_language(run_once: Callable[[], int], store: S3ObjectStore) -> None:
    """Two batches, mixed languages: all done, en jobs before hu jobs, summaries and status."""
    first, second = put_batch(store, BATCH_A, [Source(SPEECH, (HUNGARIAN, ENGLISH)), SPEECH_SOURCE])
    third = put_batch(store, BATCH_B, [Source(HUNGARIAN_SPEECH, (HUNGARIAN,))])[0]

    assert run_once() == EXIT_OK

    job_results = [
        read_result(store, BATCH_A, first, HUNGARIAN),
        read_result(store, BATCH_A, first),
        read_result(store, BATCH_A, second),
        read_result(store, BATCH_B, third, HUNGARIAN),
    ]
    assert {(job.status, job.run_id, job.aligned) for job in job_results} == {(OK, RUN_ID, True)}
    starts = [(job.started_at, job.language) for job in job_results]
    assert [language for _, language in sorted(starts)] == [ENGLISH, ENGLISH, HUNGARIAN, HUNGARIAN]
    subtitles = (read_subtitle(store, BATCH_A, second), read_subtitle(store, BATCH_B, third, HUNGARIAN))
    counts = (summary_counts(store, BATCH_A), summary_counts(store, BATCH_B))
    assert ("Hello world." in subtitles[0], "Szia világ." in subtitles[1], counts) == (
        True,
        True,
        ((3, 0, 0), (1, 0, 0)),
    )
    status = read_status(store)
    assert (status.state, status.done_jobs, status.total_jobs) == ("finished", 4, 4)


def test_one_bad_file_does_not_stop_the_batch(run_once: Callable[[], int], store: S3ObjectStore) -> None:
    """Failure, silence and an engine crash are recorded; the following job still succeeds."""
    sources = [Source(b"FAKE:fail"), Source(b"FAKE:silence"), Source(b"FAKE:crash"), SPEECH_SOURCE]
    failing, silent, crashing, healthy = put_batch(store, BATCH_A, sources)

    assert run_once() == EXIT_OK

    failed = read_result(store, BATCH_A, failing)
    assert (failed.status, failed.cue_count, "scripted failure" in (failed.error or "")) == (FAILED, 0, True)
    assert (read_result(store, BATCH_A, silent).status, read_subtitle(store, BATCH_A, silent)) == ("no_speech", "")
    crashed = read_result(store, BATCH_A, crashing)
    assert (crashed.status, "died" in (crashed.error or "")) == (FAILED, True)
    assert (read_result(store, BATCH_A, healthy).status, summary_counts(store, BATCH_A)) == (OK, (1, 1, 2))


def test_hung_job_times_out_engine_restarts(store: S3ObjectStore, config: WorkerConfig) -> None:
    """The hung engine process is killed at the job timeout; the next job gets a new one."""
    hanging, healthy = put_batch(store, BATCH_A, [Source(b"FAKE:hang"), SPEECH_SOURCE])

    assert run(store, config.model_copy(update={"job_timeout_min_s": SHORT_JOB_TIMEOUT_S})) == EXIT_OK

    hung = read_result(store, BATCH_A, hanging)
    assert (hung.status, "timed out" in (hung.error or "")) == (FAILED, True)
    assert read_result(store, BATCH_A, healthy).status == OK


def test_repetition_is_reported_not_redone(store: S3ObjectStore, config: WorkerConfig) -> None:
    """Regression (M8.9): a repetition loop is reported with the result; nothing is re-run carefully."""
    looping = put_batch(store, BATCH_A, [Source(b"FAKE:loop")])[0]

    assert run(store, config) == EXIT_OK

    kept = read_result(store, BATCH_A, looping)
    assert (kept.status, kept.mode, kept.engine.compute_type) == (OK, NORMAL, NORMAL)
    found = () if kept.checks is None else kept.checks.repeats
    repeats = [(finding.kind, finding.text, finding.count, finding.segment_index) for finding in found]
    assert repeats == [("segments", LOOP_KEY, engine_constants.FAKE_LOOP_COUNT, 0)]
    subtitle = read_subtitle(store, BATCH_A, looping)
    assert (subtitle.count(engine_constants.FAKE_LOOP_TEXT), "Recovered text." in subtitle) == (1, False)


def test_job_lines_are_logged(store: S3ObjectStore, config: WorkerConfig, caplog: pytest.LogCaptureFixture) -> None:
    """Each job logs its forced language and mode when it starts, and one line when it is done; no re-run."""
    put_batch(store, BATCH_A, [Source(b"FAKE:loop")])

    with caplog.at_level(logging.INFO, logger=PROCESS_LOGGER):
        run(store, config)

    messages = [record.getMessage() for record in caplog.records if record.name == PROCESS_LOGGER]
    assert not any("carefully" in message for message in messages)
    assert any("language 'en' (forced, no detection), normal mode, 5 s of audio" in message for message in messages)
    done = [message for message in messages if " done: ok, normal mode, 5 s of audio in " in message]
    most = f"1 repeats found, most: {LOOP_KEY!r} {engine_constants.FAKE_LOOP_COUNT}x in a row"
    assert [most in message for message in done] == [True]


def phase_lines(messages: list[str], kind: str) -> dict[str, str]:
    """Return the per-job lines `job <key> <kind>: <times>` as {key: times}."""
    marker = f" {kind}: "
    split = [message.removeprefix("job ").split(marker) for message in messages if marker in message]
    return dict(split)


def test_phase_times_are_logged(store: S3ObjectStore, config: WorkerConfig, caplog: pytest.LogCaptureFixture) -> None:
    """Jobs log engine phases and wait/build/upload, and the run logs the sums.

    The fake engine reports fixed times; wait, build and upload come from `make_monotonic`, which
    advances 1 s per call, so each is exactly 1.0 s (a failed job builds nothing: 0.0 s).
    The unaligned job (no alignment model for its language) reports no aligner, no align time and
    0 segments; the failed job never reaches the end of the engine step, so it has no engine line.
    """
    aligned, unaligned, failing = ITEM_IDS[:3]
    put_batch(store, BATCH_A, [SPEECH_SOURCE, Source(SPEECH, (UNALIGNED,)), Source(b"FAKE:fail")])

    with caplog.at_level(logging.INFO, logger=PROCESS_LOGGER):
        run(store, config)

    messages = [record.getMessage() for record in caplog.records if record.name == PROCESS_LOGGER]
    key = partial(layout.result_json_key, BATCH_A)
    assert phase_lines(messages, "engine phases") == {
        key(aligned, ENGLISH): f"aligner 0.5 s, load 1.5 s, asr 2.5 s, align 1.0 s (1 segments){NORMAL_GPU}",
        key(unaligned, UNALIGNED): f"aligner 0.0 s, load 1.5 s, asr 2.5 s, align 0.0 s (0 segments){NORMAL_GPU}",
    }
    assert phase_lines(messages, "other phases") == {
        key(aligned, ENGLISH): "wait 1.0 s, build 1.0 s, upload 1.0 s",
        key(unaligned, UNALIGNED): "wait 1.0 s, build 1.0 s, upload 1.0 s",
        key(failing, ENGLISH): "wait 1.0 s, build 0.0 s, upload 1.0 s",
    }
    totals = (
        "phases of 3 jobs in total (engine step returned for 2): wait 3.0 s, aligner 0.5 s, load 3.0 s, asr 5.0 s, "
        "align 1.0 s (1 segments), build 2.0 s, upload 3.0 s"
    )
    assert [message for message in messages if message.startswith("phases of")] == [totals]


ZERO = "0.0"
ONE_JOB_TOTALS = (
    "phases of 1 jobs in total (engine step returned for {engine}): wait 1.0 s, aligner {aligner} s, load {load} s, "
    "asr {asr} s, align {align} s ({segments} segments), build {build} s, upload {upload} s"
)
ENGINE_SUMS = MappingProxyType(
    {"engine": 1, "aligner": "0.5", "load": "1.5", "asr": "2.5", "align": "1.0", "segments": 1}
)
NO_ENGINE_SUMS = MappingProxyType(
    {"engine": 0, "aligner": ZERO, "load": ZERO, "asr": ZERO, "align": ZERO, "segments": 0},
)


def _phase_messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the messages the process module logged."""
    return [record.getMessage() for record in caplog.records if record.name == PROCESS_LOGGER]


def _failing_store_output(*_arguments: object) -> bool:
    msg = "the backup disk failed"
    raise OSError(msg)


def _failing_build_cues(*_arguments: object) -> None:
    msg = "cue bug"
    raise ValueError(msg)


def test_phases_are_logged_when_the_upload_raises(
    store: S3ObjectStore,
    config: WorkerConfig,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression (#90 lows): a `store_output` that raises still logs the job's phases and counts it in the sums."""
    monkeypatch.setattr("transcribe_worker.pipeline.runner.store_output", _failing_store_output)
    job_id = put_batch(store, BATCH_A, list(ONE_SPEECH))[0]

    with caplog.at_level(logging.INFO, logger=PROCESS_LOGGER):
        assert run(store, config) == EXIT_FAILED

    messages = _phase_messages(caplog)
    key = layout.result_json_key(BATCH_A, job_id, ENGLISH)
    assert phase_lines(messages, "other phases") == {key: "wait 1.0 s, build 1.0 s, upload 1.0 s"}
    totals = ONE_JOB_TOTALS.format(build="1.0", upload="1.0", **ENGINE_SUMS)
    assert [message for message in messages if message.startswith("phases of")] == [totals]


def test_a_job_left_for_the_next_run_logs_its_wait(
    store: S3ObjectStore, config: WorkerConfig, caplog: pytest.LogCaptureFixture
) -> None:
    """Regression (#90 lows): a `retry_later` job counts its prefetch wait; it has no build, upload or engine time."""
    job_id = put_batch(store, BATCH_A, list(ONE_SPEECH))[0]

    with caplog.at_level(logging.INFO, logger=PROCESS_LOGGER):
        assert run(store, config, decode=full_disk_decode) == EXIT_FAILED

    messages = _phase_messages(caplog)
    key = layout.result_json_key(BATCH_A, job_id, ENGLISH)
    assert phase_lines(messages, "other phases") == {key: "wait 1.0 s, build 0.0 s, upload 0.0 s"}
    totals = ONE_JOB_TOTALS.format(build=ZERO, upload=ZERO, **NO_ENGINE_SUMS)
    assert [message for message in messages if message.startswith("phases of")] == [totals]


def test_a_failing_build_logs_the_time_it_spent(
    store: S3ObjectStore,
    config: WorkerConfig,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression (#90 lows): a job failing inside the subtitle build logs its elapsed build time, not 0.0 s."""
    monkeypatch.setattr("transcribe_worker.pipeline.process.build_cues", _failing_build_cues)
    job_id = put_batch(store, BATCH_A, list(ONE_SPEECH))[0]

    with caplog.at_level(logging.INFO, logger=PROCESS_LOGGER):
        assert run(store, config) == EXIT_OK

    assert read_result(store, BATCH_A, job_id).status == "failed"
    messages = _phase_messages(caplog)
    key = layout.result_json_key(BATCH_A, job_id, ENGLISH)
    assert phase_lines(messages, "other phases") == {key: "wait 1.0 s, build 1.0 s, upload 1.0 s"}
    totals = ONE_JOB_TOTALS.format(build="1.0", upload="1.0", **ENGINE_SUMS)
    assert [message for message in messages if message.startswith("phases of")] == [totals]


def logged_by(caplog: pytest.LogCaptureFixture, logger_name: str) -> list[str]:
    """Return the messages one logger logged."""
    return [record.getMessage() for record in caplog.records if record.name == logger_name]


def run_careful_and_normal(
    store: S3ObjectStore, config: WorkerConfig, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> tuple[str, str]:
    """Run a careful and a normal job on a Runpod-like host (secret in the environment); return their keys."""
    careful, normal = put_batch(store, BATCH_A, [Source(SPEECH, mode=CAREFUL), SPEECH_SOURCE])
    env = {"RUNPOD_DC_ID": "EU-RO-1", "RUNPOD_POD_ID": "pod-test", "R2_SECRET_ACCESS_KEY": FAKE_SECRET}
    host = pod.read_host_facts(env, started=0, proc_root=tmp_path)
    with caplog.at_level(logging.INFO):
        assert run(store, config, host=host) == EXIT_OK
    key = partial(layout.result_json_key, BATCH_A)
    return key(careful, ENGLISH), key(normal, ENGLISH)


def test_gpu_lines_are_logged(
    store: S3ObjectStore, config: WorkerConfig, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """The engine's GPU line at its start, each job's mode, audio and peak (the fake probe: 4321 MiB); no secret."""
    careful, normal = run_careful_and_normal(store, config, caplog, tmp_path)

    engine_lines = phase_lines(_phase_messages(caplog), "engine phases")
    assert {job: line.split("; ")[-1] for job, line in engine_lines.items()} == {
        careful: "careful mode, 5 s of audio, peak GPU memory 4321 MiB",
        normal: "normal mode, 5 s of audio, peak GPU memory 4321 MiB",
    }
    host_lines = logged_by(caplog, HOST_LOGGER)
    assert "GPU: Fake GPU, compute capability 8.6, 24564 MiB total, driver 570.0 (CUDA 12.8)" in host_lines
    self_test = [line.startswith("GPU self-test passed in ") for line in host_lines if "self-test" in line]
    assert ("engine runtime: fake 1" in host_lines, self_test) == (True, [True])
    assert "pod environment: RUNPOD_POD_ID='pod-test', RUNPOD_DC_ID='EU-RO-1'" in logged_by(caplog, POD_LOGGER)
    assert FAKE_SECRET not in caplog.text


def pricing_summary(caplog: pytest.LogCaptureFixture) -> str:
    """Return the run's only pricing summary line."""
    summaries = [message for message in logged_by(caplog, PRICING_LOGGER) if message.startswith("pricing summary: ")]
    assert len(summaries) == 1
    return summaries[0]


def test_pricing_summary_is_logged(
    store: S3ObjectStore, config: WorkerConfig, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """The run logs its timeline and ends with one pricing summary: the GPU, the pod, the sums and the peaks.

    The fake engine reports 5.5 s of engine time per aligned job (0.5 + 1.5 + 2.5 + 1.0).
    """
    run_careful_and_normal(store, config, caplog, tmp_path)

    pairs = (pair.split("=", 1) for pair in shlex.split(pricing_summary(caplog).removeprefix("pricing summary: ")))
    fields = dict(pairs)
    # The times depend on how often the run reads the clock; test_pricing.py pins their format.
    timed = ("self_test_s", "wait_s", "gpu_share", "engine_ready_s", "first_job_s", "last_job_end_s", "end_s")
    assert {key: field for key, field in fields.items() if key not in timed} == SUMMARY_FIELDS
    points = [message.split(" at ")[0] for message in logged_by(caplog, PRICING_LOGGER) if " at " in message]
    assert points == [
        f"timeline: {point}" for point in ("engine ready", "first job start", "last job end", "worker end")
    ]


def test_pricing_summary_of_a_run_without_engine(
    run_once: Callable[[], int],
    store: S3ObjectStore,
    config: WorkerConfig,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A run whose engine never starts still ends with the summary (and the GPU); what it never reached is `unknown`."""
    put_batch(store, BATCH_A, [SPEECH_SOURCE])
    broken_flag = config.work_dir / "broken"
    broken_flag.parent.mkdir(parents=True)
    broken_flag.touch()
    monkeypatch.setenv(engine_constants.FAKE_BROKEN_FLAG_ENV, str(broken_flag))

    with caplog.at_level(logging.INFO):
        assert run_once() == EXIT_FAILED

    summary = pricing_summary(caplog)
    assert ' gpu="Fake GPU" ' in summary  # the failed start still reported the GPU
    assert " jobs=0 engine_jobs=0 audio_s=0.0 busy_s=0.0 pace=unknown " in summary
    assert " engine_ready_s=unknown first_job_s=unknown last_job_end_s=unknown end_s=" in summary


def test_a_failing_gpu_self_test_stops_the_run(
    run_once: Callable[[], int],
    store: S3ObjectStore,
    config: WorkerConfig,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A GPU the engine's kernels do not run on fails at the engine's start, not job by job; the GPU is logged."""
    job_id = put_batch(store, BATCH_A, [SPEECH_SOURCE])[0]
    flag = config.work_dir / "gpu-broken"
    flag.parent.mkdir(parents=True)
    flag.touch()
    monkeypatch.setenv(engine_constants.FAKE_SELF_TEST_FAIL_FLAG_ENV, str(flag))

    with caplog.at_level(logging.INFO):
        assert run_once() == EXIT_FAILED

    assert "engine did not start: GPU self-test failed on Fake GPU (sm_86) after " in caplog.text
    assert store.read(layout.result_json_key(BATCH_A, job_id, ENGLISH)) is None
    assert ' gpu="Fake GPU" ' in pricing_summary(caplog)
    gpu_lines = [line for line in logged_by(caplog, HOST_LOGGER) if line.startswith("GPU: Fake GPU")]
    assert len(gpu_lines) == 1


def test_a_gpu_fault_mid_run_stops_at_the_restart(
    run_once: Callable[[], int],
    store: S3ObjectStore,
    config: WorkerConfig,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The engine dies and its GPU self-test then fails at the restart: the run stops, later jobs stay open."""
    monkeypatch.setenv(engine_constants.FAKE_SELF_TEST_FAIL_FLAG_ENV, str(config.work_dir / "gpu-broken"))
    faulting, pending = put_batch(store, BATCH_A, [Source(b"FAKE:gpufail"), SPEECH_SOURCE])

    assert run_once() == EXIT_FAILED

    assert read_result(store, BATCH_A, faulting).status == FAILED
    assert store.read(layout.result_json_key(BATCH_A, pending, ENGLISH)) is None
    assert "engine did not start: GPU self-test failed on Fake GPU (sm_86) after " in caplog.text


def test_phase_times_stay_out_of_results(store: S3ObjectStore, config: WorkerConfig) -> None:
    """The timing is log only: result JSON files hold exactly the `JobResult` fields, subtitles only text."""
    put_batch(store, BATCH_A, ONE_SPEECH)

    run(store, config)

    body = store.read(layout.result_json_key(BATCH_A, ITEM_IDS[0], ENGLISH))
    assert body is not None
    assert set(json.loads(body)) == set(JobResult.model_fields)
    assert "phase" not in body.decode()
    assert "peak" not in body.decode()
    assert "phase" not in read_subtitle(store, BATCH_A, ITEM_IDS[0])


def test_careful_job_runs_careful(run_once: Callable[[], int], store: S3ObjectStore) -> None:
    """A job the user marked careful runs careful from the start; a failed job reports no checks."""
    sources = [Source(b"FAKE:loop", mode=CAREFUL), Source(b"FAKE:loop"), Source(b"FAKE:fail")]
    careful, normal, failing = put_batch(store, BATCH_A, sources)

    assert run_once() == EXIT_OK

    redone = read_result(store, BATCH_A, careful)
    recovered = "Recovered text." in read_subtitle(store, BATCH_A, careful)
    assert (redone.status, redone.mode, redone.engine.compute_type, recovered) == (OK, CAREFUL, CAREFUL, True)
    assert redone.checks is not None
    assert not redone.checks.repeats
    compute_types = (
        read_result(store, BATCH_A, normal).engine.compute_type,
        read_result(store, BATCH_A, failing).checks,
    )
    assert compute_types == (NORMAL, None)


def _broken_check(_transcript: Transcript) -> None:
    msg = "checker bug"
    raise ValueError(msg)


def test_a_failing_check_keeps_the_transcription(
    store: S3ObjectStore,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression (M8.9 review): a bug in the checks loses only the checks, never a good transcription."""
    monkeypatch.setattr("transcribe_worker.pipeline.process.check", _broken_check)
    healthy = put_batch(store, BATCH_A, list(ONE_SPEECH))[0]

    assert run(store, config) == EXIT_OK

    kept = read_result(store, BATCH_A, healthy)
    assert (kept.status, kept.checks) == (OK, None)


def test_existing_results_are_kept(run_once: Callable[[], int], store: S3ObjectStore) -> None:
    """A restarted run continues: a job with a result is skipped, the rest finishes the batch."""
    done_before, pending = put_batch(store, BATCH_A, [SPEECH_SOURCE, SPEECH_SOURCE])
    earlier = job_result(BATCH_A, done_before, EARLIER_RUN_ID)
    store.write(layout.result_srt_key(BATCH_A, done_before, ENGLISH), b"", "application/x-subrip")
    store.write(layout.result_json_key(BATCH_A, done_before, ENGLISH), earlier.model_dump_json().encode(), JSON_TYPE)

    assert run_once() == EXIT_OK

    assert read_result(store, BATCH_A, done_before).run_id == EARLIER_RUN_ID
    assert read_result(store, BATCH_A, pending).run_id == RUN_ID
    assert summary_counts(store, BATCH_A) == (1, 1, 0)


def test_failed_upload_is_finished_from_the_backup(store: S3ObjectStore, config: WorkerConfig) -> None:
    """Upload fails: the batch stays open; the next run uploads the backup without an engine."""
    lost, _ = put_batch(store, BATCH_A, [SPEECH_SOURCE, SPEECH_SOURCE])
    lost_key = layout.result_json_key(BATCH_A, lost, ENGLISH)

    assert run(FailingStore(store, fail_new=lost_key), config) == EXIT_FAILED

    backed_up = config.backup_dir.joinpath(*lost_key.split("/"))
    assert (store.read(lost_key), store.read(layout.done_key(BATCH_A)), backed_up.exists()) == (None, None, True)

    no_engine = {"run_id": EARLIER_RUN_ID, "engine_factory": "transcribe_worker.engine.missing:Nothing"}
    assert run(store, config.model_copy(update=no_engine)) == EXIT_OK

    restored = read_result(store, BATCH_A, lost)
    assert (restored.status, restored.run_id) == (OK, RUN_ID)
    assert ("Hello world." in read_subtitle(store, BATCH_A, lost), summary_counts(store, BATCH_A)) == (True, (2, 0, 0))


def test_done_and_unreadable_batches_are_skipped(run_once: Callable[[], int], store: S3ObjectStore) -> None:
    """A batch with `_done.json` and a manifest of another schema major are left alone."""
    put_batch(store, BATCH_A, ONE_SPEECH)
    store.write(layout.done_key(BATCH_A), b"{}", JSON_TYPE)
    future = json.dumps({"schema_version": "2.0", "batch_id": BATCH_B}).encode()
    store.write(layout.manifest_key(BATCH_B), future, JSON_TYPE)
    lease_batch(store, BATCH_B)

    assert run_once() == EXIT_OK

    assert not store.list_keys(layout.results_prefix(BATCH_A))
    assert not store.list_keys(layout.batch_prefix(BATCH_B))


def test_without_a_lease_nothing_is_processed(run_once: Callable[[], int], store: S3ObjectStore) -> None:
    """No `launch.json`: nothing is processed and the run fails (the entry then ends the pod whatever the exit code)."""
    put_batch(store, BATCH_A, ONE_SPEECH, leased=False)

    assert run_once() == EXIT_FAILED

    assert not store.list_keys(layout.results_prefix(BATCH_A))
    assert not finished_batches(store)
    status = read_status(store)
    assert (status.state, status.done_jobs, "has no lease" in (status.error or "")) == (FAILED, 0, True)


@pytest.mark.parametrize(
    "body",
    [b"{not json", b'{"schema_version": "1.1", "run_id": "other", "batch_ids": [], "deadline_at": "x"}', None],
    ids=["unreadable", "invalid", "other_run"],
)
def test_a_bad_lease_processes_nothing(run_once: Callable[[], int], store: S3ObjectStore, body: bytes | None) -> None:
    """An unreadable lease, or one written for another run: nothing is processed and the run fails."""
    put_batch(store, BATCH_A, ONE_SPEECH, leased=False)
    lease = body
    if lease is None:
        # A valid lease of another run under this run's key.
        other = RunLease(run_id=EARLIER_RUN_ID, batch_ids=(BATCH_A,), deadline_at=START + timedelta(days=2))
        lease = other.model_dump_json().encode()
    store.write(layout.run_lease_key(RUN_ID), lease, JSON_TYPE)

    assert run_once() == EXIT_FAILED

    processed = (store.list_keys(layout.results_prefix(BATCH_A)), finished_batches(store))
    heartbeat = store.read(layout.run_status_key(RUN_ID)) or b""
    assert (processed, b'"state":"failed"' in heartbeat, b"lease" in heartbeat) == (([], []), True, True)


def test_unlisted_manifest_is_ignored(run_once: Callable[[], int], store: S3ObjectStore, config: WorkerConfig) -> None:
    """A batch published after the launch: no job, no backup restore, no `_done.json` for it."""
    put_batch(store, BATCH_A, ONE_SPEECH)
    backed_up, done_before = put_batch(store, BATCH_B, [SPEECH_SOURCE, SPEECH_SOURCE], leased=False)
    backed_up_key = layout.result_json_key(BATCH_B, backed_up, ENGLISH)
    backup_file = config.backup_dir.joinpath(*backed_up_key.split("/"))
    backup_file.parent.mkdir(parents=True)
    backup_file.write_bytes(job_result(BATCH_B, backed_up, EARLIER_RUN_ID).model_dump_json().encode())
    backup_file.with_suffix(".srt").write_bytes(b"")
    finished = job_result(BATCH_B, done_before, EARLIER_RUN_ID).model_dump_json().encode()
    store.write(layout.result_json_key(BATCH_B, done_before, ENGLISH), finished, JSON_TYPE)

    exit_code = run_once()

    assert (exit_code, finished_batches(store), status_progress(store)) == (EXIT_OK, [BATCH_A], ("finished", 1, 1))
    assert store.read(backed_up_key) is None


def test_listed_batch_without_manifest_is_skipped(run_once: Callable[[], int], store: S3ObjectStore) -> None:
    """A listed batch cleaned up between the launch and the start is skipped, not a failure."""
    put_batch(store, BATCH_A, ONE_SPEECH)
    lease_batch(store, BATCH_B)

    exit_code = run_once()

    assert (exit_code, finished_batches(store), status_progress(store)) == (EXIT_OK, [BATCH_A], ("finished", 1, 1))
    assert not store.list_keys(layout.batch_prefix(BATCH_B))


def test_broken_audio_fails_only_its_job(store: S3ObjectStore, config: WorkerConfig) -> None:
    """The real ffmpeg decoder on a non-audio file: the job fails with ffmpeg's message."""
    broken_id = put_batch(store, BATCH_A, [Source(b"not audio at all")])[0]

    assert run(store, config, decode=decode_to_wav) == EXIT_OK

    broken = read_result(store, BATCH_A, broken_id)
    assert (broken.status, "ffmpeg failed" in (broken.error or "")) == (FAILED, True)
    assert summary_counts(store, BATCH_A) == (0, 0, 1)


def test_unreachable_storage_fails_the_run(store: S3ObjectStore, config: WorkerConfig) -> None:
    """Listing fails: exit code 1 and a failed run status."""
    put_batch(store, BATCH_A, ONE_SPEECH)

    assert run(FailingStore(store, fail_list=True), config) == EXIT_FAILED

    status = read_status(store)
    assert (status.state, "R2 unreachable" in (status.error or "")) == (FAILED, True)


def test_log_file_is_uploaded(run_once: Callable[[], int], store: S3ObjectStore, config: WorkerConfig) -> None:
    """The run log is uploaded next to the status."""
    log_file = config.work_dir / LOG_FILE_NAME
    log_file.parent.mkdir(parents=True)
    log_file.write_text('{"message": "hello"}\n')
    lease_batch(store, BATCH_A)

    assert run_once() == EXIT_OK

    assert store.read(layout.run_log_key(RUN_ID)) == log_file.read_bytes()


def test_disk_use_is_logged_around_the_batches(
    run_once: Callable[[], int],
    store: S3ObjectStore,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Disk use is logged at start, after each batch's language pass and at the end."""
    put_batch(store, BATCH_A, [Source(SPEECH, (HUNGARIAN, ENGLISH))])
    put_batch(store, BATCH_B, (SPEECH_SOURCE,))
    caplog.set_level(logging.INFO, logger=DISK_LOGGER)

    exit_code = run_once()

    lines = [record.getMessage() for record in caplog.records if record.name == DISK_LOGGER]
    moments = tuple(line.split(": ", 1)[0] for line in lines)
    expected = (
        "disk use at start",
        f"disk use after batch {BATCH_A} ({ENGLISH})",
        f"disk use after batch {BATCH_B} ({ENGLISH})",
        f"disk use after batch {BATCH_A} ({HUNGARIAN})",
        "disk use at the end",
    )
    assert (exit_code, moments) == (EXIT_OK, expected)
    assert all(" total " in line and " free " in line for line in lines)


def test_log_lines_are_json_with_traceback() -> None:
    """A log record with an exception becomes one JSON line holding the traceback."""
    try:
        raise_outage()
    except OutageError:
        record = logging.LogRecord("worker", logging.ERROR, __file__, 1, "upload %s failed", ("x",), sys.exc_info())
    line = JsonFormatter().format(record)

    entry = json.loads(line)
    assert (entry["level"], entry["message"], "\n" in line) == ("ERROR", "upload x failed", False)
    assert "OutageError: R2 unreachable" in entry["exception"]


def test_ffmpeg_decodes_to_mono_wav(tmp_path: Path) -> None:
    """A stereo 44.1 kHz file becomes 16 kHz mono 16-bit PCM."""
    source = tmp_path / "tone.wav"
    with wave.open(str(source), "wb") as stereo:
        stereo.setnchannels(2)
        stereo.setsampwidth(2)
        stereo.setframerate(SOURCE_RATE_HZ)
        stereo.writeframes(bytes(SOURCE_RATE_HZ * 4))
    target = tmp_path / "decoded.wav"

    decode_to_wav(source, target)

    with wave.open(str(target), "rb") as decoded:
        assert (decoded.getnchannels(), decoded.getsampwidth(), decoded.getframerate()) == DECODED_FORMAT


def test_audio_cache_evicts_least_recently_used(store: S3ObjectStore, tmp_path: Path) -> None:
    """Over the limit, the oldest unused file goes; the file just fetched stays."""
    for name in ("a", "b", "c"):
        store.write(name, bytes(CACHED_OBJECT_BYTES), "audio/ogg")
    cache = AudioCache(store, tmp_path / "cache", limit_bytes=CACHE_LIMIT_BYTES)

    first = cache.fetch("a")
    cache.fetch("b")
    cache.fetch("a")
    cache.fetch("c")

    assert first.exists()
    assert sorted(path.name for path in (tmp_path / "cache").iterdir()) == ["a", "c"]
    assert cache.used_bytes == 2 * CACHED_OBJECT_BYTES


def test_engine_that_cannot_restart_stops_the_run(
    run_once: Callable[[], int],
    store: S3ObjectStore,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After a crash the engine cannot start again: the run fails, later jobs stay open."""
    monkeypatch.setenv(engine_constants.FAKE_BROKEN_FLAG_ENV, str(config.work_dir / "broken"))
    breaking, pending = put_batch(store, BATCH_A, [Source(b"FAKE:break"), SPEECH_SOURCE])

    assert run_once() == EXIT_FAILED

    assert read_result(store, BATCH_A, breaking).status == FAILED
    pending_key = layout.result_json_key(BATCH_A, pending, ENGLISH)
    assert (store.read(pending_key), store.read(layout.done_key(BATCH_A))) == (None, None)
    assert "did not start" in (read_status(store).error or "")


def test_backups_are_restored_before_the_engine_starts(
    run_once: Callable[[], int],
    store: S3ObjectStore,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A backed-up result reaches R2 even when the engine cannot start for the other jobs."""
    lost = put_batch(store, BATCH_A, [SPEECH_SOURCE])[0]
    lost_key = layout.result_json_key(BATCH_A, lost, ENGLISH)
    assert run(FailingStore(store, fail_new=lost_key), config) == EXIT_FAILED
    put_batch(store, BATCH_B, [SPEECH_SOURCE])
    broken_flag = config.work_dir / "broken"
    broken_flag.touch()
    monkeypatch.setenv(engine_constants.FAKE_BROKEN_FLAG_ENV, str(broken_flag))

    assert run_once() == EXIT_FAILED

    assert (read_result(store, BATCH_A, lost).status, summary_counts(store, BATCH_A)) == (OK, (1, 0, 0))


def test_missing_audio_fails_but_outage_retries(
    run_once: Callable[[], int], store: S3ObjectStore, config: WorkerConfig
) -> None:
    """A missing audio object fails its job; a download outage leaves the job for the next run."""
    missing = put_batch(store, BATCH_A, [SPEECH_SOURCE])[0]
    put_batch(store, BATCH_B, [SPEECH_SOURCE])
    client = boto3.client("s3", region_name="us-east-1")
    client.delete_object(Bucket=BUCKET, Key=layout.audio_key(BATCH_A, missing, "opus", None))

    assert run(FailingStore(store, fail_download=True), config) == EXIT_FAILED
    no_results = [store.list_keys(layout.results_prefix(batch_id)) for batch_id in (BATCH_A, BATCH_B)]
    assert (no_results, "left for the next run" in (read_status(store).error or "")) == ([[], []], True)

    assert run_once() == EXIT_OK
    gone = read_result(store, BATCH_A, missing)
    assert (gone.status, "missing" in (gone.error or "")) == (FAILED, True)


def test_engine_gone_while_idle_fails_one_job(tmp_path: Path, request: pytest.FixtureRequest) -> None:
    """An engine killed between jobs fails the next job only; the one after gets a new engine."""
    script = tmp_path / "speech.wav"
    script.write_bytes(SPEECH)
    quitting = tmp_path / "quit.wav"
    quitting.write_bytes(b"FAKE:quit")
    engine = EngineProcess(ENGINE_FACTORIES["fake"], ENGINE_START_TIMEOUT_S, engine_constants.FAKE_GPU_PROBE_FACTORY)
    request.addfinalizer(engine.close)  # closed also when an assertion fails
    engine.transcribe(quitting, ENGLISH, careful=False, timeout_s=ENGINE_START_TIMEOUT_S)
    process = engine._process  # noqa: SLF001, WPS437 - the engine's child process, to wait for its death
    assert process is not None, "the engine process was not started"
    process.join(IDLE_DEATH_WAIT_S)
    assert process.exitcode is not None, f"the engine still runs {IDLE_DEATH_WAIT_S} s after its answer"
    with pytest.raises(EngineError, match=r"gone|died"):
        engine.transcribe(script, ENGLISH, careful=False, timeout_s=SHORT_JOB_TIMEOUT_S)

    transcript = engine.transcribe(script, ENGLISH, careful=False, timeout_s=ENGINE_START_TIMEOUT_S)

    assert isinstance(transcript, Transcript)
    assert "Hello world." in transcript.text


def full_disk_decode(source: Path, target: Path) -> None:
    """Decoder that fails as ffmpeg does when the disk is full."""
    raise DiskFullError(errno.ENOSPC, f"{source} -> {target}: No space left on device")


def test_full_disk_leaves_jobs_for_the_next_run(store: S3ObjectStore, config: WorkerConfig) -> None:
    """A full disk is not the file's fault: no failed result, and the run reports failure."""
    put_batch(store, BATCH_A, ONE_SPEECH)

    assert run(store, config, decode=full_disk_decode) == EXIT_FAILED

    assert (store.list_keys(layout.results_prefix(BATCH_A)), read_status(store).state) == ([], FAILED)
