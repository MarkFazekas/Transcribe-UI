"""The run's claim after the GPU self-test, and a failed pod's report (plans/secure-gpus.md §5a "The worker").

moto S3 and the fake engine. The claim's answers are scripted by a store wrapper (a 412, a lost
answer, an outage); two claimants of one run also meet over the real `S3ObjectStore`, so the
`If-None-Match` mapping to 412 is real. A pod whose fake engine fails its start writes only its
own `failed-<pod_id>` report and log.
"""

import itertools
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from transcribe_contracts import claim_layout, layout, reading
from transcribe_contracts.claims import PodFailure, RunClaim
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
    POD_FAILURE_ENGINE_START,
    POD_FAILURE_SELF_TEST,
    STAGE_MODEL_LOAD,
    STAGE_SELF_TEST_DECODE,
    STAGE_UNKNOWN,
)
from transcribe_worker.engine import constants as engine_constants
from transcribe_worker.engine import host as engine_host
from transcribe_worker.pipeline import constants as pipeline_constants
from transcribe_worker.pipeline import pod
from transcribe_worker.pipeline.claim import claim_run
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
FINISHED = "finished"
WRITE_NEW = "write_new"
SPEECH = b"FAKE:say Hello world."
FAKE_SECRET = "test-secret-value"  # noqa: S105 - a fake credential for the moto bucket
# The body of a backed-up job result that is not valid JSON.
INVALID_JSON = b"{not json"
ENGINE_START_TIMEOUT_S = 60.0
NO_HOST = pod.HostFacts(started=0)
CLAIM_KEY = claim_layout.run_claim_key(RUN_ID)
STATUS_KEY = layout.run_status_key(RUN_ID)
LOG_KEY = layout.run_log_key(RUN_ID)
LEASE_KEY = layout.run_lease_key(RUN_ID)
FAILURE_KEY = claim_layout.pod_failure_key(RUN_ID, POD_ID)
FAILURE_LOG_KEY = claim_layout.pod_failure_log_key(RUN_ID, POD_ID)
RESULT_KEY = layout.result_json_key(BATCH_ID, ITEM_ID, ENGLISH)
GPU_NAME = engine_constants.FAKE_GPU_NAME
SELF_TEST_FLAG = engine_constants.FAKE_SELF_TEST_FAIL_FLAG_ENV
# Fake secrets of a pod's environment (R2 keys, the pod key), and a failure text holding them all.
R2_KEY_ID = "r2-key-id-0123456789abcdef"
R2_SECRET = "r2-secret-ABCDEFGHIJKLMNOP"  # noqa: S105 - a fake credential
POD_KEY = "rpa_POD_KEY_0123456789"
LEAKY = f"https://x.example/k?sig={R2_KEY_ID} Authorization: Bearer {POD_KEY} secret {R2_SECRET}"
# The engine's real start, kept before a test replaces it.
REAL_START = engine_host.EngineProcess.start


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

    def mutations(self) -> list[tuple[str, str]]:
        """Return the calls that would change the store, in order."""
        return [call for call in self.calls if call[0] in {"write", WRITE_NEW}]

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


@dataclass(frozen=True)
class Snapshot:
    """What the run left in R2."""

    keys: frozenset[str]
    claim: RunClaim | None
    status: RunStatus | None
    failure: PodFailure | None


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
    """Return what is in R2: every key, and the claim, status and this pod's failure report when there."""
    claim = store.read(CLAIM_KEY)
    status = store.read(STATUS_KEY)
    failure = store.read(FAILURE_KEY)
    return Snapshot(
        keys=frozenset(store.list_keys("")),
        claim=None if claim is None else reading.read_run_claim(CLAIM_KEY, claim),
        status=None if status is None else reading.read_run_status(STATUS_KEY, status),
        failure=None if failure is None else reading.read_pod_failure(FAILURE_KEY, failure),
    )


def fail_engine(monkeypatch: pytest.MonkeyPatch, config: WorkerConfig, flag_env: str) -> None:
    """Make the fake engine fail its start (the broken flag) or its self-test (the self-test flag)."""
    flag = config.work_dir / "flag"
    flag.parent.mkdir(parents=True, exist_ok=True)
    flag.touch()
    monkeypatch.setenv(flag_env, str(flag))


def write_invalid_backup(config: WorkerConfig) -> Path:
    """Put a backup of the job whose result JSON is invalid; return the JSON's path."""
    backed_up = config.backup_dir.joinpath(*RESULT_KEY.split("/"))
    backed_up.parent.mkdir(parents=True)
    backed_up.write_bytes(INVALID_JSON)
    backed_up.with_suffix(".srt").write_bytes(b"")
    return backed_up


def test_a_claimed_run_goes_on(bucket: S3ObjectStore, config: WorkerConfig) -> None:
    """The put succeeds: the claim names this pod and its GPU, and the run works (`engine_ready` in its status)."""
    assert run(bucket, config) == EXIT_OK

    after = snapshot(bucket)
    assert after.claim is not None
    assert after.status is not None
    assert (after.claim.pod_id, after.claim.gpu_name) == (POD_ID, GPU_NAME)
    assert (after.status.state, after.status.engine_ready, after.status.diagnostic) == (FINISHED, True, None)


def test_nothing_is_written_before_the_claim(bucket: S3ObjectStore, config: WorkerConfig) -> None:
    """The claim is the run's first write, after the self-test; an invalid backup is removed only then."""
    backed_up = write_invalid_backup(config)
    store = ScriptedStore(bucket)

    assert run(store, config) == EXIT_OK

    assert store.mutations()[0] == (WRITE_NEW, CLAIM_KEY)
    held = backed_up.read_bytes() if backed_up.exists() else None
    assert held != INVALID_JSON
    assert held is None or reading.read_job_result(RESULT_KEY, held).run_id == RUN_ID


def _another_pods_claim(store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    put_claim(store.inner, OTHER_POD)
    return config


def _malformed_pod_id(_store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    return config.model_copy(update={"pod_id": "pod-1"})


def delete_lease() -> None:
    """Delete the run's lease from the moto bucket (the run ended)."""
    boto3.client("s3", region_name="us-east-1").delete_object(Bucket=BUCKET, Key=LEASE_KEY)


def _no_lease(_store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    delete_lease()
    return config


def _unreadable_claim(store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    store.inner.write(CLAIM_KEY, b'{"schema_version": "2.0"}', JSON_TYPE)
    return config


def _run_over_after_a_refusal(store: ScriptedStore, config: WorkerConfig) -> WorkerConfig:
    store.refused_puts = 1
    store.before_put = delete_lease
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

    The only call that could write is the claim's conditional put itself (refused or failed); an
    invalid backup stays for the run's claimant.
    """
    backed_up = write_invalid_backup(config)
    store = ScriptedStore(bucket)
    pod_config = setup(store, config)

    assert run(store, pod_config, FakeClock()) == exit_code

    assert {call for call in store.mutations() if call != (WRITE_NEW, CLAIM_KEY)} == set()
    assert backed_up.read_bytes() == b"{not json"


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
        (SELF_TEST_FLAG, POD_FAILURE_SELF_TEST, STAGE_SELF_TEST_DECODE),
        (engine_constants.FAKE_BROKEN_FLAG_ENV, POD_FAILURE_ENGINE_START, STAGE_MODEL_LOAD),
    ],
    ids=["self-test", "engine-start"],
)
def test_a_gpu_failure_writes_only_the_pods_report(  # noqa: PLR0913, PLR0917, WPS211 -- the case's parameters
    bucket: S3ObjectStore,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    flag_env: str,
    reason: str,
    stage: str,
) -> None:
    """An engine that cannot start: its log, then its report; no claim, status, result or backup."""
    fail_engine(monkeypatch, config, flag_env)
    (config.work_dir / LOG_FILE_NAME).write_text('{"message": "the log so far"}\n', encoding="utf-8")
    store = ScriptedStore(bucket)

    assert run(store, config) == EXIT_FAILED

    assert store.mutations() == [(WRITE_NEW, FAILURE_LOG_KEY), (WRITE_NEW, FAILURE_KEY)]
    after = snapshot(bucket)
    assert after.failure is not None
    diagnostic = after.failure.diagnostic
    assert (after.failure.reason, diagnostic.stage, diagnostic.gpu_name) == (reason, stage, GPU_NAME)
    assert (after.claim, after.status, config.backup_dir.exists()) == (None, None, False)


def test_the_report_holds_the_pods_log(
    bucket: S3ObjectStore, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The report's log is the pod's local log; its error is the self-test's."""
    fail_engine(monkeypatch, config, SELF_TEST_FLAG)
    log_file = config.work_dir / LOG_FILE_NAME
    log_file.write_text('{"message": "the log so far"}\n', encoding="utf-8")

    assert run(bucket, config) == EXIT_FAILED

    failure = snapshot(bucket).failure
    assert failure is not None
    assert "GPU self-test failed on Fake GPU" in failure.diagnostic.error
    assert bucket.read(FAILURE_LOG_KEY) == log_file.read_bytes()


def test_an_existing_report_is_not_overwritten(
    bucket: S3ObjectStore, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A restarted container that fails again keeps the first report and log (conditional puts)."""
    fail_engine(monkeypatch, config, SELF_TEST_FLAG)
    log_file = config.work_dir / LOG_FILE_NAME
    exit_codes: list[int] = []
    reports: list[bytes | None] = []

    for text in ("first log\n", "second log\n"):
        log_file.write_text(text, encoding="utf-8")
        exit_codes.append(run(bucket, config))
        reports.append(bucket.read(FAILURE_KEY))

    assert (exit_codes, bucket.read(FAILURE_LOG_KEY)) == ([EXIT_FAILED, EXIT_FAILED], b"first log\n")
    assert reports[0] == reports[1]


def test_a_report_that_cannot_be_written_is_logged(
    bucket: S3ObjectStore, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R2 refuses the report: logged, and the pod still ends (exit 1) without writing anything else."""
    fail_engine(monkeypatch, config, SELF_TEST_FLAG)
    store = ScriptedStore(bucket, failing_new={FAILURE_KEY})

    with caplog.at_level(logging.INFO):
        assert run(store, config) == EXIT_FAILED

    assert f"could not write the report of failed pod {POD_ID}" in caplog.text
    assert snapshot(bucket).keys & {CLAIM_KEY, STATUS_KEY, FAILURE_KEY} == frozenset()


def test_a_failed_log_put_keeps_the_report(
    bucket: S3ObjectStore, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R2 refuses the pod's log: logged, and the report is still written."""
    fail_engine(monkeypatch, config, SELF_TEST_FLAG)
    (config.work_dir / LOG_FILE_NAME).write_text('{"message": "the log so far"}\n', encoding="utf-8")
    store = ScriptedStore(bucket, failing_new={FAILURE_LOG_KEY})

    with caplog.at_level(logging.INFO):
        assert run(store, config) == EXIT_FAILED

    assert f"could not write the log of failed pod {POD_ID}" in caplog.text
    assert snapshot(bucket).failure is not None
    assert bucket.read(FAILURE_LOG_KEY) is None


def test_another_pod_claims_after_a_failed_one(
    bucket: S3ObjectStore, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A queued pod whose self-test fails leaves the run to the next one, which claims it and finishes it."""
    fail_engine(monkeypatch, config, SELF_TEST_FLAG)
    assert run(bucket, config) == EXIT_FAILED
    monkeypatch.delenv(SELF_TEST_FLAG)
    other = config.model_copy(update={"pod_id": OTHER_POD})

    assert run(bucket, other) == EXIT_OK

    after = snapshot(bucket)
    assert after.claim is not None
    assert after.status is not None
    assert (after.claim.pod_id, after.status.state, after.failure is not None) == (OTHER_POD, FINISHED, True)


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


def test_a_restored_only_run_waits_for_the_self_test(
    bucket: S3ObjectStore, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run with only a backup to restore still starts the engine: a failed self-test restores nothing."""
    backed_up = config.backup_dir.joinpath(*RESULT_KEY.split("/"))
    backed_up.parent.mkdir(parents=True)
    backed_up.write_bytes(_job_result().model_dump_json().encode())
    backed_up.with_suffix(".srt").write_bytes(b"")
    fail_engine(monkeypatch, config, SELF_TEST_FLAG)

    assert run(bucket, config) == EXIT_FAILED
    assert (bucket.read(RESULT_KEY), bucket.read(CLAIM_KEY)) == (None, None)
    monkeypatch.delenv(SELF_TEST_FLAG)

    assert run(bucket, config) == EXIT_OK
    assert bucket.read(RESULT_KEY) == backed_up.read_bytes()


# A case's setup: it prepares the bucket and returns the store the run uses.
type FailedSetup = Callable[[S3ObjectStore, WorkerConfig, pytest.MonkeyPatch], ObjectStore]


def _unreadable_lease(bucket: S3ObjectStore, _config: WorkerConfig, _monkeypatch: pytest.MonkeyPatch) -> ObjectStore:
    bucket.write(LEASE_KEY, b"{not json", JSON_TYPE)
    return bucket


def _failed_restore(bucket: S3ObjectStore, config: WorkerConfig, _monkeypatch: pytest.MonkeyPatch) -> ObjectStore:
    backed_up = config.backup_dir.joinpath(*RESULT_KEY.split("/"))
    backed_up.parent.mkdir(parents=True)
    backed_up.write_bytes(_job_result().model_dump_json().encode())
    backed_up.with_suffix(".srt").write_bytes(b"")
    return ScriptedStore(bucket, failing_new={RESULT_KEY})


def _gpu_fault_after_the_claim(
    bucket: S3ObjectStore, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> ObjectStore:
    monkeypatch.setenv(SELF_TEST_FLAG, str(config.work_dir / "gpu-broken"))
    put_batch(bucket, (b"FAKE:gpufail", SPEECH))
    return bucket


@pytest.mark.parametrize(
    ("setup", "stage", "error"),
    [
        (_unreadable_lease, None, "lease"),
        (_failed_restore, None, "left for the next run"),
        (_gpu_fault_after_the_claim, STAGE_SELF_TEST_DECODE, "GPU self-test failed on Fake GPU"),
    ],
    ids=["unreadable-lease", "failed-restore", "gpu-fault-after-the-claim"],
)
def test_a_claimed_run_fails_with_its_status(  # noqa: PLR0913, WPS211 -- the case's parameters
    bucket: S3ObjectStore,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    setup: FailedSetup,
    *,
    stage: str | None,
    error: str,
) -> None:
    """A run-wide failure, or an engine that cannot start again after the claim: the final failed status, no report.

    The diagnostic comes with an engine that could not start again.
    """
    store = setup(bucket, config, monkeypatch)

    assert run(store, config) == EXIT_FAILED

    after = snapshot(bucket)
    assert after.status is not None
    diagnostic = after.status.diagnostic
    found = (after.status.state, after.status.engine_ready, diagnostic and diagnostic.stage, after.failure)
    assert (found, after.claim is not None) == ((FAILED, True, stage, None), True)
    assert error in (after.status.error or "")


def _leaky_start(_engine: engine_host.EngineProcess) -> None:
    msg = f"engine did not start: {LEAKY}"
    raise engine_host.EngineStartError(msg)


def _leaky_restart(engine: engine_host.EngineProcess) -> None:
    """Start the engine the first time (its GPU facts then known); fail every restart with a text naming every secret."""
    if engine.gpu is not None:
        _leaky_start(engine)
    REAL_START(engine)


@pytest.mark.parametrize("claimed", [False, True], ids=["before-the-claim", "after-the-claim"])
def test_a_failed_start_hides_the_secrets(
    bucket: S3ObjectStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    *,
    claimed: bool,
) -> None:
    """With the real child configuration, an engine failure naming every secret leaves none in R2 or the log.

    Before the claim it is the pod's report; after it (a restart), the run's failed status. The
    log is copied to R2 too (the pod's `failed-<pod_id>.log`, the run's log).
    """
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
        # Not on Runpod: the owner's cancel stays off.
        "RUNPOD_API_BASE_URL": "http://127.0.0.1:9",
    }
    if claimed:
        put_batch(bucket, (b"FAKE:crash", SPEECH))
    leaky = _leaky_restart if claimed else _leaky_start
    monkeypatch.setattr(engine_host.EngineProcess, "start", leaky)

    with caplog.at_level(logging.INFO):
        assert run(bucket, WorkerConfig.from_env(env, START)) == EXIT_FAILED

    key = STATUS_KEY if claimed else FAILURE_KEY
    shown = (bucket.read(key) or b"").decode()
    for text in (shown, caplog.text):
        assert [secret for secret in (R2_KEY_ID, R2_SECRET, POD_KEY, "sig=") if secret in text] == []
    assert f'"stage":"{STAGE_UNKNOWN}"' in shown
