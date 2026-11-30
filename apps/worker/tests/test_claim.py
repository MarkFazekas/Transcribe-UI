"""The run's claim and release (plans/secure-gpus.md §5a "The worker", "The release"): moto S3, fake engine.

The claim's answers are scripted by a store wrapper (a 412, a lost answer, an outage); two
claimants of one run also meet over the real `S3ObjectStore`, so the `If-None-Match` mapping
to 412 is real. The release runs in full worker runs whose fake engine fails its start.
"""

import itertools
import logging
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from transcribe_contracts import claim_layout, layout, reading
from transcribe_contracts.claims import RunClaim, RunRelease
from transcribe_contracts.classes import (
    AudioObject,
    EngineInfo,
    JobResult,
    Manifest,
    ManifestItem,
    RunLease,
    RunStatus,
    TranscribeJob,
)
from transcribe_contracts.constants import (
    RELEASE_REASON_ENGINE_START,
    RELEASE_REASON_SELF_TEST,
    STAGE_MODEL_LOAD,
    STAGE_SELF_TEST_DECODE,
)
from transcribe_worker.engine import constants as engine_constants
from transcribe_worker.engine import host as engine_host
from transcribe_worker.pipeline import constants as pipeline_constants
from transcribe_worker.pipeline import pod
from transcribe_worker.pipeline import status as status_module
from transcribe_worker.pipeline.claim import claim_run, release_run
from transcribe_worker.pipeline.config import R2Settings, WorkerConfig
from transcribe_worker.pipeline.constants import (
    ENGINE_FACTORIES,
    EXIT_CLAIM_LOST,
    EXIT_FAILED,
    EXIT_OK,
    LOCAL_POD_ID,
    LOG_FILE_NAME,
)
from transcribe_worker.pipeline.ports import WorkerPorts
from transcribe_worker.pipeline.runner import run_worker
from transcribe_worker.pipeline.storage import ObjectStore, S3ObjectStore

BUCKET = "transcribe-claim-test"
RUN_ID = "01JDA4B7C8D9E0F1G2H3J4K5M6"
POD_ID = "podowner"
OTHER_POD = "podother"
OTHER_GPU = "NVIDIA RTX A4000"
BATCH_ID = "batch_20261126_143005"
ITEM_ID = "01JDA3Q5Z8V9K2M4N6P8R0T2W1"
SECOND_ITEM = "01JDA3Q5Z8V9K2M4N6P8R0T2W2"
START = datetime.fromisoformat("2026-11-26T12:00:00+00:00")
MAX_RUNTIME_S = 7200
JSON_TYPE = "application/json"
ENGLISH = "en"
FAILED = "failed"
WRITE_NEW = "write_new"
DELETE = "delete"
SPEECH = b"FAKE:say Hello world."
FAKE_SECRET = "test-secret-value"  # noqa: S105 - a fake credential for the moto bucket
ENGINE_START_TIMEOUT_S = 60.0
NO_HOST = pod.HostFacts(started=0)
CLAIM_KEY = claim_layout.run_claim_key(RUN_ID)
STATUS_KEY = layout.run_status_key(RUN_ID)
LOG_KEY = layout.run_log_key(RUN_ID)
LEASE_KEY = layout.run_lease_key(RUN_ID)
REPORT_KEY = claim_layout.released_report_key(RUN_ID, POD_ID)
RELEASED_LOG_KEY = claim_layout.released_log_key(RUN_ID, POD_ID)
GPU_NAME = engine_constants.FAKE_GPU_NAME
SELF_TEST_FLAG = engine_constants.FAKE_SELF_TEST_FAIL_FLAG_ENV
# Fake secrets of a pod's environment (R2 keys, the pod key), and a failure text holding them all.
R2_KEY_ID = "r2-key-id-0123456789abcdef"
R2_SECRET = "r2-secret-ABCDEFGHIJKLMNOP"  # noqa: S105 - a fake credential
POD_KEY = "rpa_POD_KEY_0123456789"
LEAKY = f"https://x.example/k?sig={R2_KEY_ID} Authorization: Bearer {POD_KEY} secret {R2_SECRET}"
# The heartbeat interval and stop timeout of the stuck-upload test, and how long it waits for an upload.
FAST_HEARTBEAT_S = 0.01
SHORT_STOP_S = 0.2
UPLOAD_WAIT_S = 5.0


class OutageError(ConnectionError):
    """Simulated R2 failure."""


@dataclass
class ScriptedStore:
    """ObjectStore wrapper that records every call and scripts the claim put's answers."""

    inner: ObjectStore
    calls: list[tuple[str, str]] = field(default_factory=list)
    # Claim puts that answer 412 without writing (as if another pod's claim were there).
    refused_puts: int = 0
    # Claim puts that land but whose answer is lost (an ambiguous error after the write).
    lost_answers: int = 0
    # Claim puts that fail before writing.
    failed_puts: int = 0
    # Run before the next claim put (e.g. the run ends meanwhile).
    before_put: Callable[[], None] | None = None
    # Run before the next read (e.g. a slow R2 moves the clock on).
    before_read: Callable[[], None] | None = None
    # Every read and conditional put fails (R2 unreachable).
    unreachable: bool = False
    # Calls ("op key") that fail once, then work.
    fail_once: set[str] = field(default_factory=set)
    # Conditional puts of these keys always fail.
    failing_new: set[str] = field(default_factory=set)

    def list_keys(self, prefix: str) -> list[str]:
        """List from the wrapped store."""
        self._record("list", prefix)
        return self.inner.list_keys(prefix)

    def read(self, key: str) -> bytes | None:
        """Read from the wrapped store, unless R2 is down."""
        self._record("read", key)
        if self.before_read is not None:
            self.before_read()
            self.before_read = None
        if self.unreachable:
            raise OutageError
        return self.inner.read(key)

    def download(self, key: str, target: Path) -> None:
        """Download from the wrapped store."""
        self.inner.download(key, target)

    def write(self, key: str, body: bytes, content_type: str) -> None:
        """Write to the wrapped store."""
        self._record("write", key)
        self.inner.write(key, body, content_type)

    def write_new(self, key: str, body: bytes, content_type: str) -> bool:
        """Put conditionally, following the script for the claim."""
        self._record(WRITE_NEW, key)
        if self.unreachable or key in self.failing_new:
            raise OutageError
        if key == CLAIM_KEY:
            return self._claim_put(key, body, content_type)
        return self.inner.write_new(key, body, content_type)

    def delete(self, key: str) -> None:
        """Delete from the wrapped store."""
        self._record(DELETE, key)
        self.inner.delete(key)

    def mutations(self) -> list[tuple[str, str]]:
        """Return the calls that would change the store, in order."""
        return [call for call in self.calls if call[0] in {"write", WRITE_NEW, DELETE}]

    def _claim_put(self, key: str, body: bytes, content_type: str) -> bool:
        if self.before_put is not None:
            self.before_put()
            self.before_put = None
        if self.refused_puts:
            self.refused_puts -= 1
            return False
        if self.failed_puts:
            self.failed_puts -= 1
            raise OutageError
        created = self.inner.write_new(key, body, content_type)
        if self.lost_answers:
            self.lost_answers -= 1
            raise OutageError
        return created

    def _record(self, operation: str, key: str) -> None:
        self.calls.append((operation, key))
        call = f"{operation} {key}"
        if call in self.fail_once:
            self.fail_once.discard(call)
            raise OutageError


@dataclass
class FakeClock:
    """Monotonic time that only the recorded sleeps move."""

    now: float = 0
    sleeps: list[float] = field(default_factory=list)

    def monotonic(self) -> float:
        """Return the time."""
        return self.now

    def sleep(self, seconds: float) -> None:
        """Record the wait and move the time on."""
        self.sleeps.append(seconds)
        self.advance(seconds)

    def advance(self, seconds: float) -> None:
        """Move the time on (time a call takes, not a wait)."""
        self.now += seconds


@dataclass
class BlockingStore:
    """ObjectStore wrapper whose writes block, once asked to, until released."""

    inner: ObjectStore
    blocking: bool = False
    entered: threading.Event = field(default_factory=threading.Event)
    gate: threading.Event = field(default_factory=threading.Event)

    def list_keys(self, prefix: str) -> list[str]:
        """List from the wrapped store."""
        return self.inner.list_keys(prefix)

    def read(self, key: str) -> bytes | None:
        """Read from the wrapped store."""
        return self.inner.read(key)

    def download(self, key: str, target: Path) -> None:
        """Download from the wrapped store."""
        self.inner.download(key, target)

    def write(self, key: str, body: bytes, content_type: str) -> None:
        """Write, blocking first while asked to."""
        if self.blocking:
            self.entered.set()
            self.gate.wait(UPLOAD_WAIT_S)
        self.inner.write(key, body, content_type)

    def write_new(self, key: str, body: bytes, content_type: str) -> bool:
        """Put conditionally into the wrapped store."""
        return self.inner.write_new(key, body, content_type)

    def delete(self, key: str) -> None:
        """Delete from the wrapped store."""
        self.inner.delete(key)


@dataclass(frozen=True)
class Snapshot:
    """What the run left in R2."""

    keys: frozenset[str]
    claim: RunClaim | None
    status: RunStatus | None
    release: RunRelease | None


@pytest.fixture
def bucket(monkeypatch: pytest.MonkeyPatch) -> Iterator[S3ObjectStore]:
    """Return an S3ObjectStore on a moto bucket holding the run's lease and one batch of one job."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", FAKE_SECRET)
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        s3_store = S3ObjectStore(client, BUCKET)
        put_batch(s3_store, (SPEECH,))
        yield s3_store


@pytest.fixture
def config(tmp_path: Path) -> WorkerConfig:
    """Return the worker configuration of this pod (the fake engine, folders under tmp_path)."""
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
        pod_id=POD_ID,
        max_runtime_s=MAX_RUNTIME_S,
        r2=r2,
        backup_dir=tmp_path / "backups",
        work_dir=tmp_path / "work",
        audio_cache_gb=1,
        engine_factory=ENGINE_FACTORIES["fake"],
    )


@pytest.fixture
def handoff(config: WorkerConfig) -> WorkerConfig:
    """Return the configuration of a pod of a multi-queue run (`TRANSCRIBE_HANDOFF=true`)."""
    return config.model_copy(update={"handoff": True})


def make_clock() -> Callable[[], datetime]:
    """Return a clock that advances one second per call."""
    ticks = itertools.count()
    return lambda: START + timedelta(seconds=next(ticks))


def ports_of(store: ObjectStore, config: WorkerConfig, clock: FakeClock | None = None) -> WorkerPorts:
    """Return the run's ports: the fake engine and GPU probe, the secrets handed to the engine as a pod does."""
    ticking = clock or FakeClock()
    engine = engine_host.EngineProcess(
        config.engine_factory,
        ENGINE_START_TIMEOUT_S,
        engine_constants.FAKE_GPU_PROBE_FACTORY,
        redacted_values=config.redacted_values,
    )
    return WorkerPorts(
        store=store,
        engine=engine,
        decode=_copy,
        now=make_clock(),
        monotonic=ticking.monotonic,
        host=NO_HOST,
        gpu_name=lambda: GPU_NAME,
        sleep=ticking.sleep,
    )


def _copy(source: Path, target: Path) -> None:
    target.write_bytes(source.read_bytes())


def run(store: ObjectStore, config: WorkerConfig, clock: FakeClock | None = None) -> int:
    """Run the worker once."""
    return run_worker(config, ports_of(store, config, clock))


def put_batch(store: ObjectStore, scripts: tuple[bytes, ...]) -> None:
    """Upload a batch of one English job per script, and the run's lease listing it."""
    item_ids = (ITEM_ID, SECOND_ITEM)
    entries = [_manifest_item(store, item_id, script) for item_id, script in zip(item_ids, scripts, strict=False)]
    manifest = Manifest(batch_id=BATCH_ID, created_at=START, scan_root="/m", path_flavor="posix", items=tuple(entries))
    store.write(layout.manifest_key(BATCH_ID), manifest.model_dump_json().encode(), JSON_TYPE)
    lease = RunLease(run_id=RUN_ID, batch_ids=(BATCH_ID,), deadline_at=START + timedelta(days=2))
    store.write(LEASE_KEY, lease.model_dump_json().encode(), JSON_TYPE)


def _manifest_item(store: ObjectStore, item_id: str, script: bytes) -> ManifestItem:
    key = layout.audio_key(BATCH_ID, item_id, "opus", None)
    store.write(key, script, "audio/ogg")
    size = len(script)
    audio = AudioObject(object_key=key, track_index=None, extension="opus", codec="opus", duration_s=5, size_bytes=size)
    job = TranscribeJob(language=ENGLISH, mode="normal", audio_object_key=key)
    path = f"/m/{item_id}.opus"
    return ManifestItem(
        item_id=item_id,
        original_path=path,
        source_size=size,
        source_mtime_ns=0,
        media_kind="audio",
        audio=(audio,),
        jobs=(job,),
    )


def put_claim(store: ObjectStore, pod_id: str, claimed_at: datetime = START) -> RunClaim:
    """Store a claim of the run by `pod_id`."""
    claim = RunClaim(run_id=RUN_ID, pod_id=pod_id, gpu=OTHER_GPU, claimed_at=claimed_at)
    store.write(CLAIM_KEY, claim.model_dump_json().encode(), JSON_TYPE)
    return claim


def snapshot(store: ObjectStore) -> Snapshot:
    """Return what is in R2: every key, and the claim, status and this pod's release when there."""
    claim = store.read(CLAIM_KEY)
    status = store.read(STATUS_KEY)
    release = store.read(REPORT_KEY)
    return Snapshot(
        keys=frozenset(store.list_keys("")),
        claim=None if claim is None else reading.read_run_claim(CLAIM_KEY, claim),
        status=None if status is None else reading.read_run_status(STATUS_KEY, status),
        release=None if release is None else reading.read_run_release(REPORT_KEY, release),
    )


def fail_engine(monkeypatch: pytest.MonkeyPatch, config: WorkerConfig, flag_env: str) -> None:
    """Make the fake engine fail its start (the broken flag) or its self-test (the self-test flag)."""
    flag = config.work_dir / "flag"
    flag.parent.mkdir(parents=True, exist_ok=True)
    flag.touch()
    monkeypatch.setenv(flag_env, str(flag))


def failed_report(claim: RunClaim) -> RunRelease:
    """Return a release report of `claim` (a self-test failure)."""
    failed = RunStatus(
        run_id=RUN_ID,
        pod_id=claim.pod_id,
        state=FAILED,
        started_at=START,
        updated_at=START,
        deadline_at=START + timedelta(hours=1),
        done_jobs=0,
        total_jobs=1,
        error="EngineStartError: engine did not start",
    )
    return RunRelease(claim=claim, reason=RELEASE_REASON_SELF_TEST, status=failed)


def test_a_claimed_run_goes_on(bucket: S3ObjectStore, config: WorkerConfig) -> None:
    """The put succeeds: the claim names this pod and its GPU, and the run works (`engine_ready` in its status)."""
    assert run(bucket, config) == EXIT_OK

    after = snapshot(bucket)
    assert after.claim is not None
    assert after.status is not None
    assert (after.claim.pod_id, after.claim.gpu_name) == (POD_ID, GPU_NAME)
    assert (after.status.state, after.status.engine_ready, after.status.diagnostic) == ("finished", True, None)


def _another_pods_claim(store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    put_claim(store.inner, OTHER_POD)
    return config


def _malformed_pod_id(_store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    return config.model_copy(update={"pod_id": "pod-1"})


def _no_lease(store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    store.inner.delete(LEASE_KEY)
    return config


def _unreadable_claim(store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    store.inner.write(CLAIM_KEY, b'{"schema_version": "2.0"}', JSON_TYPE)
    return config


def _run_over_after_a_refusal(store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    store.refused_puts = 1
    store.before_put = lambda: store.inner.delete(LEASE_KEY)
    return config


def _r2_unreachable(store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    store.unreachable = True
    return config


@pytest.mark.parametrize(
    ("setup", "exit_code"),
    [
        (_another_pods_claim, EXIT_CLAIM_LOST),
        (_malformed_pod_id, EXIT_FAILED),
        (_no_lease, EXIT_CLAIM_LOST),
        (_unreadable_claim, EXIT_CLAIM_LOST),
        (_run_over_after_a_refusal, EXIT_CLAIM_LOST),
        (_r2_unreachable, EXIT_FAILED),
    ],
    ids=["another-pods-claim", "malformed-pod-id", "no-lease", "unreadable-claim", "run-over", "r2-unreachable"],
)
def test_a_pod_that_may_not_work_writes_nothing(
    bucket: S3ObjectStore,
    config: WorkerConfig,
    setup: Callable[[ScriptedStore, WorkerConfig], WorkerConfig],
    exit_code: int,
) -> None:
    """Another pod's claim, a malformed pod id, an ended run, an unreadable claim, R2 down: nothing written anywhere.

    The only call that could write is the claim's conditional put itself (refused or failed).
    """
    store = ScriptedStore(bucket)
    pod_config = setup(store, config)

    assert run(store, pod_config) == exit_code

    assert {call for call in store.mutations() if call != (WRITE_NEW, CLAIM_KEY)} == set()
    assert not config.backup_dir.exists()


def test_a_lost_claim_names_the_owner(
    bucket: S3ObjectStore, config: WorkerConfig, caplog: pytest.LogCaptureFixture
) -> None:
    """A lost claim is logged with the owner's pod, GPU and claim time, and this pod's GPU."""
    put_claim(bucket, OTHER_POD)

    with caplog.at_level(logging.INFO):
        assert run(bucket, config) == EXIT_CLAIM_LOST

    lost = f"run {RUN_ID} is claimed by pod {OTHER_POD} ({OTHER_GPU}) since {START.isoformat()}; "
    assert f"{lost}this pod ({GPU_NAME}) ends itself" in caplog.text


def _own_claim(store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    put_claim(store.inner, POD_ID)
    return config


def _lost_answer(store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    store.lost_answers = 1
    return config


def _failed_put(store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    store.failed_puts = 1
    return config


def _refused_then_gone(store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    store.refused_puts = 1
    return config


def _local(_store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    return config.model_copy(update={"pod_id": LOCAL_POD_ID})


@pytest.mark.parametrize(
    ("setup", "pod_id"),
    [
        (_own_claim, POD_ID),
        (_lost_answer, POD_ID),
        (_failed_put, POD_ID),
        (_refused_then_gone, POD_ID),
        (_local, LOCAL_POD_ID),
    ],
    ids=["own-claim", "lost-answer", "failed-put", "refused-then-gone", "local"],
)
def test_this_pod_owns_the_run(
    bucket: S3ObjectStore,
    config: WorkerConfig,
    setup: Callable[[ScriptedStore, WorkerConfig], WorkerConfig],
    pod_id: str,
) -> None:
    """This pod's own claim (a restarted container, a lost answer), a put tried again, a local run: the run is this pod's."""
    store = ScriptedStore(bucket)
    pod_config = setup(store, config)

    claimed = claim_run(pod_config, ports_of(store, pod_config))

    assert claimed.claim is not None
    assert claimed.claim.pod_id == pod_id


def test_a_failed_put_reads_the_lease_again(bucket: S3ObjectStore, config: WorkerConfig) -> None:
    """An ambiguous put that did not land: no claim on the read-back, so the lease is read and the put sent again."""
    store = ScriptedStore(bucket, failed_puts=1)
    clock = FakeClock()

    claim_run(config, ports_of(store, config, clock))

    reads_and_puts = [call for call in store.calls if call[1] in {LEASE_KEY, CLAIM_KEY}]
    assert reads_and_puts == [
        ("read", LEASE_KEY),
        (WRITE_NEW, CLAIM_KEY),
        ("read", CLAIM_KEY),
        ("read", LEASE_KEY),
        (WRITE_NEW, CLAIM_KEY),
    ]
    assert len(clock.sleeps) == 1


def test_an_unreachable_r2_gives_up_at_the_budget(bucket: S3ObjectStore, config: WorkerConfig) -> None:
    """R2 unreachable: the claim retries with a growing, capped backoff; the last attempt starts at `CLAIM_BUDGET_S`."""
    clock = FakeClock()

    claimed = claim_run(config, ports_of(ScriptedStore(bucket, unreachable=True), config, clock))

    assert (claimed.claim, claimed.exit_code) == (None, EXIT_FAILED)
    assert clock.sleeps[:-1] == sorted(clock.sleeps[:-1])
    assert (max(clock.sleeps), sum(clock.sleeps)) == (
        pipeline_constants.CLAIM_RETRY_MAX_S,
        pipeline_constants.CLAIM_BUDGET_S,
    )


def test_the_last_wait_is_cut_to_the_budget(bucket: S3ObjectStore, config: WorkerConfig) -> None:
    """A slow attempt leaves less than a full wait: the wait ends at the budget, then one last attempt, then the end."""
    clock = FakeClock()
    # The first attempt's read takes all of the budget but one second.
    store = ScriptedStore(
        bucket, unreachable=True, before_read=lambda: clock.advance(pipeline_constants.CLAIM_BUDGET_S - 1)
    )

    claimed = claim_run(config, ports_of(store, config, clock))

    assert (claimed.exit_code, clock.sleeps, clock.now) == (EXIT_FAILED, [1.0], pipeline_constants.CLAIM_BUDGET_S)


def test_two_claimants_over_s3(bucket: S3ObjectStore, config: WorkerConfig) -> None:
    """Two pods of one run over the real S3 store: `If-None-Match` answers the second with 412, and it loses."""
    other = config.model_copy(update={"pod_id": OTHER_POD})

    first = claim_run(config, ports_of(bucket, config))
    second = claim_run(other, ports_of(bucket, other))

    assert (first.exit_code, second.claim, second.exit_code) == (0, None, EXIT_CLAIM_LOST)
    assert bucket.write_new(CLAIM_KEY, b"{}", JSON_TYPE) is False
    assert bucket.read(CLAIM_KEY) == (first.claim and first.claim.model_dump_json().encode())


@pytest.mark.parametrize(
    ("flag_env", "reason", "stage"),
    [
        (SELF_TEST_FLAG, RELEASE_REASON_SELF_TEST, STAGE_SELF_TEST_DECODE),
        (engine_constants.FAKE_BROKEN_FLAG_ENV, RELEASE_REASON_ENGINE_START, STAGE_MODEL_LOAD),
    ],
    ids=["self-test", "engine-start"],
)
def test_a_gpu_failure_releases_the_run(  # noqa: PLR0913, PLR0917, WPS211 -- the case's parameters
    bucket: S3ObjectStore,
    handoff: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    flag_env: str,
    reason: str,
    stage: str,
) -> None:
    """A multi-queue claimant failing on its GPU gives the run back, in order, and publishes no final status."""
    fail_engine(monkeypatch, handoff, flag_env)
    log_file = handoff.work_dir / LOG_FILE_NAME
    log_file.write_text('{"message": "the log so far"}\n', encoding="utf-8")
    finished: list[object] = []
    monkeypatch.setattr(status_module.StatusReporter, "finish", lambda *arguments: finished.append(arguments))
    store = ScriptedStore(bucket)

    assert (run(store, handoff), finished) == (EXIT_FAILED, [])

    release = snapshot(bucket).release
    assert release is not None
    diagnostic = release.status.diagnostic
    found = (release.reason, release.claim.pod_id, release.status.state, diagnostic and diagnostic.stage)
    assert found == (reason, POD_ID, FAILED, stage)
    assert store.mutations()[-5:] == [
        (WRITE_NEW, REPORT_KEY),
        (WRITE_NEW, RELEASED_LOG_KEY),
        (DELETE, STATUS_KEY),
        (DELETE, LOG_KEY),
        (DELETE, CLAIM_KEY),
    ]


def test_a_release_holds_the_report_and_the_log(
    bucket: S3ObjectStore, handoff: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The release report has the failed status with its error and diagnostic; the log is the pod's own; nothing else stays."""
    fail_engine(monkeypatch, handoff, SELF_TEST_FLAG)
    log_file = handoff.work_dir / LOG_FILE_NAME
    log_file.write_text('{"message": "the log so far"}\n', encoding="utf-8")

    assert run(bucket, handoff) == EXIT_FAILED

    after = snapshot(bucket)
    assert after.release is not None
    failed = after.release.status
    assert "engine did not start: GPU self-test failed" in (failed.error or "")
    gpu = failed.diagnostic and failed.diagnostic.gpu_name
    assert (gpu, bucket.read(RELEASED_LOG_KEY)) == (GPU_NAME, log_file.read_bytes())
    assert (after.claim, after.status, LOG_KEY in after.keys) == (None, None, False)


def test_a_stuck_heartbeat_skips_the_release(
    bucket: S3ObjectStore, handoff: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The heartbeat's upload does not end in time: no release, and the non-final status and the claim stay."""
    fail_engine(monkeypatch, handoff, SELF_TEST_FLAG)
    monkeypatch.setattr(status_module.StatusReporter, "stop_for_release", lambda _reporter: False)

    assert run(bucket, handoff) == EXIT_FAILED

    after = snapshot(bucket)
    assert after.status is not None
    assert (after.status.state, after.claim is not None, after.release) == ("transcribing", True, None)


def test_a_stuck_upload_stops_the_release_in_time(bucket: S3ObjectStore, monkeypatch: pytest.MonkeyPatch) -> None:
    """`stop_for_release` waits only `THREAD_STOP_TIMEOUT_S` for a heartbeat upload in flight, then gives up."""
    monkeypatch.setattr(status_module, "HEARTBEAT_INTERVAL_S", FAST_HEARTBEAT_S)
    monkeypatch.setattr(status_module, "THREAD_STOP_TIMEOUT_S", SHORT_STOP_S)
    blocking = BlockingStore(bucket)
    initial = failed_report(put_claim(bucket, POD_ID)).status.model_copy(update={"state": "starting", "error": None})
    reporter = status_module.StatusReporter(blocking, initial, Path("missing.log"), make_clock())
    reporter.start_heartbeat()
    blocking.blocking = True
    assert blocking.entered.wait(UPLOAD_WAIT_S), "the heartbeat did not upload"

    stopped = reporter.stop_for_release()

    blocking.gate.set()
    assert stopped is False


@pytest.mark.parametrize("step", ["write_new report", "write_new log", "delete status", "delete log", "delete claim"])
def test_a_release_cut_short_continues(bucket: S3ObjectStore, tmp_path: Path, step: str) -> None:
    """A release cut short at any step is continued by the next attempt; nothing is left behind."""
    claim = put_claim(bucket, POD_ID)
    bucket.write(STATUS_KEY, b"{}", JSON_TYPE)
    bucket.write(LOG_KEY, b"log", "text/plain")
    operation, name = step.split(" ")
    deleted = {"status": STATUS_KEY, "log": LOG_KEY, "claim": CLAIM_KEY}
    written = {"report": REPORT_KEY, "log": RELEASED_LOG_KEY}
    failing = written[name] if operation == WRITE_NEW else deleted[name]
    sleeps: list[float] = []
    log_file = tmp_path / LOG_FILE_NAME
    log_file.write_text("log", encoding="utf-8")

    released = release_run(
        ScriptedStore(bucket, fail_once={f"{operation} {failing}"}), failed_report(claim), log_file, sleeps.append
    )

    left = snapshot(bucket).keys & {STATUS_KEY, LOG_KEY, CLAIM_KEY, REPORT_KEY, RELEASED_LOG_KEY}
    assert (released, len(sleeps), left) == (True, 1, frozenset((REPORT_KEY, RELEASED_LOG_KEY)))


def test_an_existing_release_is_not_overwritten(bucket: S3ObjectStore, tmp_path: Path) -> None:
    """The report and log are conditional puts: a release run again never overwrites them; another pod's claim stays."""
    claim = put_claim(bucket, POD_ID)
    bucket.write(REPORT_KEY, failed_report(claim).model_dump_json().encode(), JSON_TYPE)
    bucket.write(RELEASED_LOG_KEY, b"first log", "text/plain")
    log_file = tmp_path / LOG_FILE_NAME
    log_file.write_text("second log", encoding="utf-8")
    put_claim(bucket, OTHER_POD)
    later = failed_report(claim.model_copy(update={"claimed_at": START + timedelta(minutes=1)}))

    assert release_run(bucket, later, log_file, lambda _seconds: None)

    after = snapshot(bucket)
    assert (after.release, bucket.read(RELEASED_LOG_KEY)) == (failed_report(claim), b"first log")
    assert after.claim is not None
    assert after.claim.pod_id == OTHER_POD


def test_a_release_that_keeps_failing_gives_up(bucket: S3ObjectStore, tmp_path: Path) -> None:
    """Every attempt fails: `release_run` returns False after `RELEASE_ATTEMPTS`, and the claim stays."""
    claim = put_claim(bucket, POD_ID)
    store = ScriptedStore(bucket, failing_new={REPORT_KEY})
    sleeps: list[float] = []

    released = release_run(store, failed_report(claim), tmp_path / LOG_FILE_NAME, sleeps.append)

    attempts = store.calls.count((WRITE_NEW, REPORT_KEY))
    assert (released, attempts, sleeps) == (
        False,
        pipeline_constants.RELEASE_ATTEMPTS,
        [pipeline_constants.RELEASE_RETRY_S for _ in range(pipeline_constants.RELEASE_ATTEMPTS - 1)],
    )
    assert bucket.read(CLAIM_KEY) == claim.model_dump_json().encode()


def _raise_in_release(*_arguments: object) -> bool:
    msg = "release broke"
    raise RuntimeError(msg)


@pytest.mark.parametrize(
    ("raises", "line"),
    [
        (False, f"the release of run {RUN_ID} did not complete; the desktop releases the run"),
        (True, f"the release of run {RUN_ID} failed; the desktop releases the run"),
    ],
    ids=["gives-up", "raises"],
)
def test_a_failed_release_is_logged_and_the_run_ends(  # noqa: PLR0913, WPS211 -- the case's parameters
    bucket: S3ObjectStore,
    handoff: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    *,
    raises: bool,
    line: str,
) -> None:
    """A release that gives up or raises is logged; the run still ends (exit 1) and the claim stays for the desktop."""
    fail_engine(monkeypatch, handoff, SELF_TEST_FLAG)
    if raises:
        monkeypatch.setattr("transcribe_worker.pipeline.ending.release_run", _raise_in_release)

    with caplog.at_level(logging.INFO):
        assert run(ScriptedStore(bucket, failing_new={REPORT_KEY}), handoff) == EXIT_FAILED

    assert line in [record.getMessage() for record in caplog.records]
    assert (bucket.read(CLAIM_KEY) is not None, bucket.read(REPORT_KEY)) == (True, None)


# A case's setup: it prepares the bucket and returns the store and configuration the run uses.
type KeptSetup = Callable[[S3ObjectStore, WorkerConfig, pytest.MonkeyPatch], tuple[ObjectStore, WorkerConfig]]


def _single_pod_self_test(
    bucket: S3ObjectStore, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> tuple[ObjectStore, WorkerConfig]:
    fail_engine(monkeypatch, config, SELF_TEST_FLAG)
    return bucket, config


def _unreadable_lease(
    bucket: S3ObjectStore, config: WorkerConfig, _monkeypatch: pytest.MonkeyPatch
) -> tuple[ObjectStore, WorkerConfig]:
    bucket.write(LEASE_KEY, b"{not json", JSON_TYPE)
    return bucket, config.model_copy(update={"handoff": True})


def _failed_restore(
    bucket: S3ObjectStore, config: WorkerConfig, _monkeypatch: pytest.MonkeyPatch
) -> tuple[ObjectStore, WorkerConfig]:
    result_key = layout.result_json_key(BATCH_ID, ITEM_ID, ENGLISH)
    backed_up = config.backup_dir.joinpath(*result_key.split("/"))
    backed_up.parent.mkdir(parents=True)
    backed_up.write_bytes(_job_result().model_dump_json().encode())
    backed_up.with_suffix(".srt").write_bytes(b"")
    return ScriptedStore(bucket, failing_new={result_key}), config.model_copy(update={"handoff": True})


def _settled_then_failed(
    bucket: S3ObjectStore, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> tuple[ObjectStore, WorkerConfig]:
    monkeypatch.setenv(SELF_TEST_FLAG, str(config.work_dir / "gpu-broken"))
    put_batch(bucket, (b"FAKE:gpufail", SPEECH))
    return bucket, config.model_copy(update={"handoff": True})


def _job_result() -> JobResult:
    engine = EngineInfo(name="fake", version="1", model="fake", compute_type="normal", batch_size=1)
    return JobResult(
        batch_id=BATCH_ID,
        item_id=ITEM_ID,
        language=ENGLISH,
        mode="normal",
        run_id=RUN_ID,
        status="no_speech",
        aligned=True,
        cue_count=0,
        audio_duration_s=5,
        started_at=START,
        finished_at=START,
        engine=engine,
    )


@pytest.mark.parametrize(
    ("setup", "ready", "stage", "error"),
    [
        (_single_pod_self_test, False, STAGE_SELF_TEST_DECODE, "GPU self-test failed on Fake GPU"),
        (_unreadable_lease, False, None, "lease"),
        (_failed_restore, False, None, "left for the next run"),
        (_settled_then_failed, True, STAGE_SELF_TEST_DECODE, "GPU self-test failed on Fake GPU"),
    ],
    ids=["single-pod", "unreadable-lease", "failed-restore", "after-engine-ready"],
)
def test_the_claim_is_kept(  # noqa: PLR0913, WPS211 -- the case's parameters
    bucket: S3ObjectStore,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    setup: KeptSetup,
    *,
    ready: bool,
    stage: str | None,
    error: str,
) -> None:
    """A single pod's GPU failure, a run-wide failure, a GPU fault after `engine_ready`: the final failed status, the claim kept.

    The diagnostic comes with an engine that could not start, in a single-pod run and after a
    restart alike; nothing is released.
    """
    store, pod_config = setup(bucket, config, monkeypatch)

    assert run(store, pod_config) == EXIT_FAILED

    after = snapshot(bucket)
    assert after.status is not None
    diagnostic = after.status.diagnostic
    found = (after.status.state, after.status.engine_ready, diagnostic and diagnostic.stage, after.release)
    assert (found, after.claim is not None) == ((FAILED, ready, stage, None), True)
    assert error in (after.status.error or "")


def test_earlier_releases_are_logged_in_claim_order(
    bucket: S3ObjectStore, config: WorkerConfig, caplog: pytest.LogCaptureFixture
) -> None:
    """The next claimant logs one line per earlier release, in claim order; an unreadable report is skipped."""
    for pod_id, minutes in (("podlater", 5), ("podearly", 1)):
        claimed_at = START + timedelta(minutes=minutes)
        earlier = RunClaim(run_id=RUN_ID, pod_id=pod_id, gpu="unknown", claimed_at=claimed_at)
        key = claim_layout.released_report_key(RUN_ID, pod_id)
        bucket.write(key, failed_report(earlier).model_dump_json().encode(), JSON_TYPE)
    bucket.write(claim_layout.released_report_key(RUN_ID, "podbroken"), b"{}", JSON_TYPE)

    with caplog.at_level(logging.INFO):
        assert run(bucket, config) == EXIT_OK

    lines = [record.getMessage() for record in caplog.records if " was released by pod " in record.getMessage()]
    assert lines == [
        f"run {RUN_ID} was released by pod podearly on an unknown GPU: self_test",
        f"run {RUN_ID} was released by pod podlater on an unknown GPU: self_test",
    ]


def _leaky_start(_engine: engine_host.EngineProcess) -> None:
    msg = f"engine did not start: {LEAKY}"
    raise engine_host.EngineStartError(msg)


def test_the_failed_status_hides_the_secrets(
    bucket: S3ObjectStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the real child configuration, an engine failure naming every secret leaves none in the status or diagnostic."""
    env = {
        "TRANSCRIBE_RUN_ID": RUN_ID,
        "RUNPOD_POD_ID": POD_ID,
        "RUNPOD_API_KEY": POD_KEY,
        "R2_ENDPOINT_URL": "https://example.r2.cloudflarestorage.com",
        "R2_BUCKET": BUCKET,
        "R2_ACCESS_KEY_ID": R2_KEY_ID,
        "R2_SECRET_ACCESS_KEY": R2_SECRET,
        "TRANSCRIBE_WORK_DIR": str(tmp_path / "work"),
        "TRANSCRIBE_BACKUP_DIR": str(tmp_path / "backups"),
        "TRANSCRIBE_ENGINE": "fake",
    }
    monkeypatch.setattr(engine_host.EngineProcess, "start", _leaky_start)

    assert run(bucket, WorkerConfig.from_env(env, START)) == EXIT_FAILED

    shown = (bucket.read(STATUS_KEY) or b"").decode()
    assert [secret for secret in (R2_KEY_ID, R2_SECRET, POD_KEY, "sig=") if secret in shown] == []
    assert '"stage":"unknown"' in shown
