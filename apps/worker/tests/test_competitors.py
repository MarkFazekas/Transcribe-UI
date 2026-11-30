"""The owner's cancel of the run's other queued pods (plans/secure-gpus.md §5a "The worker").

Full worker runs (moto S3, fake engine) of a claimant against a fake Runpod API on localhost,
reached through the entry's real `ApiSession`.
"""

import json
import logging
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, override
from urllib.parse import SplitResult, parse_qs, urlsplit

import boto3
import pytest
from moto import mock_aws
from pydantic import SecretStr

from transcribe_contracts import layout, reading
from transcribe_contracts.classes import AudioObject, Manifest, ManifestItem, RunLease, TranscribeJob
from transcribe_contracts.pods import pod_name
from transcribe_worker.engine import constants as engine_constants
from transcribe_worker.engine.host import EngineProcess
from transcribe_worker.pipeline import pod
from transcribe_worker.pipeline.competitors import competitor_cancel
from transcribe_worker.pipeline.config import R2Settings, WorkerConfig
from transcribe_worker.pipeline.constants import ENGINE_FACTORIES, EXIT_OK, LOCAL_POD_ID
from transcribe_worker.pipeline.ports import WorkerPorts
from transcribe_worker.pipeline.runner import run_worker
from transcribe_worker.pipeline.storage import ObjectStore, S3ObjectStore
from transcribe_worker.runpod_rest.constants import MAX_PAGES

BUCKET = "transcribe-competitors-test"
RUN_ID = "01JDA4B7C8D9E0F1G2H3J4K5M6"
OTHER_RUN = "01JDA4B7C8D9E0F1G2H3J4K5M7"
POD_ID = "podowner"
BATCH_ID = "batch_20261126_143005"
ITEM_ID = "01JDA3Q5Z8V9K2M4N6P8R0T2W1"
START = datetime.fromisoformat("2026-11-26T12:00:00+00:00")
DEADLINE = START + timedelta(hours=3)
RUN_POD_NAME = pod_name(RUN_ID, DEADLINE)
JSON_TYPE = "application/json"
MAX_RUNTIME_S = 7200
# Seconds between two looks for the job's result.
POLL_S = 0.05
POD_KEY = "test-pod-key-0123456789"
FAKE_SECRET = "test-secret-value"  # noqa: S105 - a fake credential for the moto bucket
QUEUED = "QUEUED"
# The status of a queued pod that deployed.
DEPLOYED = "DEPLOYED"
# Seconds a test waits for the first job's result while the first call of the cancel is held.
JOB_WAIT_S = 30.0
# The budget of the cancel in the slow-API test, and how long that API takes to answer.
SHORT_BUDGET_S = 0.5
SLOW_ANSWER_S = 20.0
REFUSAL = "the pod key may not cancel queued pods; the desktop does it"
COMPETITORS_LOGGER = "transcribe_worker.pipeline.competitors"
GET = "GET"
DELETE = "DELETE"
# The fake API's path of the queued-pod list (and, below it, of one queued pod).
QUEUED_LIST_PATH = "/v2/queued-pods"


def queued(queued_id: str, name: str = RUN_POD_NAME, status: str = QUEUED, pod_id: str | None = None) -> dict[str, Any]:
    """Return a queued pod as `GET /v2/queued-pods` lists it."""
    return {"id": queued_id, "name": name, "status": status, "podId": pod_id, "env": {"R2_SECRET": "never logged"}}


@dataclass
class FakeRunpod:
    """State of the fake Runpod API: the own pod's name, the queued-pod pages, forced answers, the requests."""

    own_name: str = RUN_POD_NAME
    pages: list[list[object]] = field(default_factory=list)
    # (method, path prefix) -> HTTP status answered instead.
    forced: dict[tuple[str, str], int] = field(default_factory=dict)
    # Seconds the queued-pod list takes to answer.
    list_delay_s: float = 0
    # Answered for every queued-pod list page instead of the pages (a malformed list).
    list_body: bytes | None = None
    # Called (once) before the first request is answered.
    first_request: Callable[[], None] | None = None
    requests: list[tuple[str, str]] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def answer(self, method: str, path: str) -> tuple[int, bytes]:
        """Record and answer one request."""
        with self.lock:
            hook = self.first_request
            self.first_request = None
            self.requests.append((method, path))
        if hook is not None:
            hook()
        forced = [code for (verb, prefix), code in self.forced.items() if method == verb and path.startswith(prefix)]
        if forced:
            return forced[0], b""
        return self._route(method, urlsplit(path))

    def _route(self, method: str, parts: SplitResult) -> tuple[int, bytes]:
        if method == GET and parts.path == f"/v2/pods/{POD_ID}":
            return 200, json.dumps({"id": POD_ID, "name": self.own_name, "env": {"KEY": "never"}}).encode()
        if method == GET and parts.path == QUEUED_LIST_PATH:
            time.sleep(self.list_delay_s)
            return 200, self._page(parse_qs(parts.query).get("cursor", ["0"])[0])
        if method == DELETE and parts.path.startswith(f"{QUEUED_LIST_PATH}/"):
            with self.lock:
                self.deleted.append(parts.path.rsplit("/", 1)[1])
            return 204, b""
        return 404, b""

    def _page(self, cursor: str) -> bytes:
        if self.list_body is not None:
            return self.list_body
        index = int(cursor)
        has_next = index + 1 < len(self.pages)
        pagination = {"hasNextPage": has_next, "nextCursor": str(index + 1) if has_next else None}
        return json.dumps({"queuedPods": self.pages[index] if self.pages else [], "pagination": pagination}).encode()


class FakeRunpodServer(ThreadingHTTPServer):
    """HTTP server carrying the fake API state; a slow answer never holds up its closing."""

    daemon_threads = True
    block_on_close = False

    def __init__(self, state: FakeRunpod) -> None:
        """Listen on a free localhost port."""
        super().__init__(("127.0.0.1", 0), FakeRunpodHandler)
        self.state = state


class FakeRunpodHandler(BaseHTTPRequestHandler):
    """Answers GET and DELETE from the server's state."""

    server: FakeRunpodServer

    def do_GET(self) -> None:
        """Answer GET."""
        self._reply()

    def do_DELETE(self) -> None:
        """Answer DELETE."""
        self._reply()

    @override
    def log_message(self, format_: str, *args: object) -> None:
        """Silence request logging."""

    def _reply(self) -> None:
        code, payload = self.server.state.answer(self.command, self.path)
        self.send_response(code)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@pytest.fixture
def api() -> Iterator[tuple[FakeRunpod, str]]:
    """Run the fake Runpod API; yield its state and base URL."""
    state = FakeRunpod()
    server = FakeRunpodServer(state)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield state, f"http://127.0.0.1:{server.server_address[1]}/v2"
    server.shutdown()
    server.server_close()


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Iterator[S3ObjectStore]:
    """Return an S3ObjectStore on a moto bucket holding one leased batch of one job."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", FAKE_SECRET)
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        s3_store = S3ObjectStore(client, BUCKET)
        _put_batch(s3_store)
        yield s3_store


def _put_batch(store: ObjectStore) -> None:
    key = layout.audio_key(BATCH_ID, ITEM_ID, "opus", None)
    script = b"FAKE:say Hello world."
    store.write(key, script, "audio/ogg")
    audio = AudioObject(object_key=key, track_index=None, extension="opus", codec="opus", duration_s=5, size_bytes=9)
    manifest_item = ManifestItem(
        item_id=ITEM_ID,
        original_path=f"/m/{ITEM_ID}.opus",
        source_size=len(script),
        source_mtime_ns=0,
        media_kind="audio",
        audio=(audio,),
        jobs=(TranscribeJob(language="en", mode="normal", audio_object_key=key),),
    )
    manifest = Manifest(
        batch_id=BATCH_ID, created_at=START, scan_root="/m", path_flavor="posix", items=(manifest_item,)
    )
    store.write(layout.manifest_key(BATCH_ID), manifest.model_dump_json().encode(), JSON_TYPE)
    lease = RunLease(run_id=RUN_ID, batch_ids=(BATCH_ID,), deadline_at=DEADLINE)
    store.write(layout.run_lease_key(RUN_ID), lease.model_dump_json().encode(), JSON_TYPE)


def config_of(tmp_path: Path, base_url: str, **updates: object) -> WorkerConfig:
    """Return a claimant's configuration with the pod key and the fake API."""
    r2 = R2Settings.model_validate(
        {
            "endpoint_url": "https://example.r2.cloudflarestorage.com",
            "bucket": BUCKET,
            "access_key_id": "id",
            "secret_access_key": FAKE_SECRET,
        },
    )
    config = WorkerConfig(
        run_id=RUN_ID,
        pod_id=POD_ID,
        max_runtime_s=MAX_RUNTIME_S,
        r2=r2,
        backup_dir=tmp_path / "backups",
        work_dir=tmp_path / "work",
        audio_cache_gb=1,
        engine_factory=ENGINE_FACTORIES["fake"],
        runpod_api_key=SecretStr(POD_KEY),
        runpod_api_base_url=base_url,
    )
    return config.model_copy(update=updates)


def run(store: ObjectStore, config: WorkerConfig) -> int:
    """Run the worker once with the fake engine."""
    engine = EngineProcess(config.engine_factory, 60.0, engine_constants.FAKE_GPU_PROBE_FACTORY)
    ports = WorkerPorts(
        store=store,
        engine=engine,
        decode=_copy,
        now=lambda: START,
        monotonic=time.monotonic,
        host=pod.HostFacts(started=0),
        gpu_name=lambda: engine_constants.FAKE_GPU_NAME,
    )
    return run_worker(config, ports)


def _copy(source: Path, target: Path) -> None:
    target.write_bytes(source.read_bytes())


def logged(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return what the cancel logged."""
    return [record.getMessage() for record in caplog.records if record.name == COMPETITORS_LOGGER]


def test_only_this_runs_queued_pods_are_cancelled(
    api: tuple[FakeRunpod, str], store: S3ObjectStore, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """After `engine_ready` is in R2, in the background: only `QUEUED` pods named exactly as the run's, never its own.

    Two pages; another run's queued pod, one whose name differs only in its deadline, a deployed
    loser, the queued pod this pod deployed from and an item that is no object are left alone.
    """
    state, base_url = api
    state.pages = [
        [
            queued("q1"),
            queued("q2", status=DEPLOYED, pod_id="podloser"),
            queued("q3", name=pod_name(OTHER_RUN, DEADLINE)),
            queued("q4", name=pod_name(RUN_ID, DEADLINE + timedelta(minutes=1))),
        ],
        [queued("q5", pod_id=POD_ID), "not an object", queued("q6"), queued("q7", status="EXPIRED")],
    ]
    seen: dict[str, bool] = {}
    state.first_request = lambda: seen.update(_while_the_job_runs(store))

    with caplog.at_level(logging.INFO, logger=COMPETITORS_LOGGER):
        assert run(store, config_of(tmp_path, base_url)) == EXIT_OK

    assert (seen, sorted(state.deleted)) == ({"engine_ready": True, "job_done": True}, ["q1", "q6"])
    lines = logged(caplog)
    assert f"cancelling queued pod q1 of run {RUN_ID}: cancelled" in lines
    assert f"run {RUN_ID}'s other queued pods: 2 found, 2 cancelled, 0 refused, 0 failed" in lines
    assert "never" not in caplog.text


def _while_the_job_runs(store: ObjectStore) -> dict[str, bool]:
    """Return whether the status said `engine_ready` at the cancel's first call, and whether the job ended meanwhile."""
    status_key = layout.run_status_key(RUN_ID)
    body = store.read(status_key)
    ready = body is not None and reading.read_run_status(status_key, body).engine_ready
    result_key = layout.result_json_key(BATCH_ID, ITEM_ID, "en")
    deadline = time.monotonic() + JOB_WAIT_S
    while store.read(result_key) is None and time.monotonic() < deadline:
        time.sleep(POLL_S)
    return {"engine_ready": ready, "job_done": store.read(result_key) is not None}


@pytest.mark.parametrize("own_name", ["my-own-pod", pod_name(OTHER_RUN, DEADLINE)], ids=["unparsed", "other-run"])
def test_another_runs_name_cancels_nothing(
    api: tuple[FakeRunpod, str], store: S3ObjectStore, tmp_path: Path, own_name: str
) -> None:
    """An own pod name that does not parse, or names another run: no list, no cancel."""
    state, base_url = api
    state.own_name = own_name
    state.pages = [[queued("q8"), queued("q9", name=own_name)]]

    assert run(store, config_of(tmp_path, base_url)) == EXIT_OK

    assert state.requests == [("GET", f"/v2/pods/{POD_ID}")]


@pytest.mark.parametrize(
    ("forced", "deletes"),
    [(("GET", "/v2/pods/"), 0), (("DELETE", "/v2/queued-pods/"), 1)],
    ids=["read-refused", "cancel-refused"],
)
def test_a_refused_key_is_logged_once(  # noqa: PLR0913, PLR0917, WPS211 -- the case's parameters
    api: tuple[FakeRunpod, str],
    store: S3ObjectStore,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    forced: tuple[str, str],
    deletes: int,
) -> None:
    """A 401 or 403 is logged once (no attempt after it) and the run goes on."""
    state, base_url = api
    state.pages = [[queued("q10"), queued("q11")]]
    state.forced = {forced: 403}

    with caplog.at_level(logging.INFO, logger=COMPETITORS_LOGGER):
        assert run(store, config_of(tmp_path, base_url)) == EXIT_OK

    assert len([request for request in state.requests if request[0] == "DELETE"]) == deletes
    assert logged(caplog).count(REFUSAL) == 1


def test_a_slow_api_ends_at_the_budget(api: tuple[FakeRunpod, str], store: S3ObjectStore, tmp_path: Path) -> None:
    """A slow list ends the cancel at its budget; the run ends long before the API answers."""
    state, base_url = api
    state.pages = [[queued("q12")]]
    state.list_delay_s = SLOW_ANSWER_S
    started = time.monotonic()

    assert run(store, config_of(tmp_path, base_url, competitor_cancel_budget_s=SHORT_BUDGET_S)) == EXIT_OK

    assert time.monotonic() - started < SLOW_ANSWER_S / 2
    assert not state.deleted


@pytest.mark.parametrize(
    "updates",
    [{"runpod_api_key": None}, {"pod_id": LOCAL_POD_ID}],
    ids=["no-pod-key", "outside-runpod"],
)
def test_without_a_pod_key_no_runpod_call(
    api: tuple[FakeRunpod, str], store: S3ObjectStore, tmp_path: Path, updates: dict[str, object]
) -> None:
    """A claimant without the pod key, or outside Runpod, makes no Runpod call at all."""
    state, base_url = api
    state.pages = [[queued("q13")]]

    assert run(store, config_of(tmp_path, base_url, **updates)) == EXIT_OK

    assert not state.requests


def cancel_now(api: tuple[FakeRunpod, str], tmp_path: Path) -> FakeRunpod:
    """Run one cancel pass at once (`engine_ready` already published), without a worker run; return the API's state."""
    ready = threading.Event()
    ready.set()
    cancel = competitor_cancel(config_of(tmp_path, api[1]), ready)
    assert cancel is not None
    cancel.start()
    cancel.wait()
    return api[0]


def deletes(state: FakeRunpod) -> list[str]:
    """Return the paths of the DELETE requests."""
    return [path for method, path in state.requests if method == DELETE]


def test_an_unusable_id_is_never_deleted(
    api: tuple[FakeRunpod, str], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A queued pod whose id does not fit `ITEM_ID_PATTERN` (it would leave its path segment) is never cancelled."""
    api[0].pages = [[queued("../x"), queued("q20"), queued("a/b"), queued("")]]

    with caplog.at_level(logging.INFO, logger=COMPETITORS_LOGGER):
        state = cancel_now(api, tmp_path)

    assert deletes(state) == [f"{QUEUED_LIST_PATH}/q20"]
    assert f"run {RUN_ID}'s other queued pods: 1 found, 1 cancelled, 0 refused, 0 failed" in logged(caplog)


def test_a_failed_cancel_goes_on(api: tuple[FakeRunpod, str], tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A DELETE answered 5xx counts as failed, and the next queued pod is still cancelled."""
    state = api[0]
    state.pages = [[queued("q21"), queued("q22")]]
    state.forced = {(DELETE, f"{QUEUED_LIST_PATH}/q21"): 500}

    with caplog.at_level(logging.INFO, logger=COMPETITORS_LOGGER):
        state = cancel_now(api, tmp_path)

    assert (len(deletes(state)), state.deleted) == (2, ["q22"])
    lines = logged(caplog)
    assert f"cancelling queued pod q21 of run {RUN_ID}: failed (DELETE queued pod: HTTP 500)" in lines
    assert f"run {RUN_ID}'s other queued pods: 2 found, 1 cancelled, 0 refused, 1 failed" in lines


@pytest.mark.parametrize(
    ("body", "forced", "reason"),
    [
        (b"not json", None, "unexpected response shape"),
        (b'{"queuedPods": "none", "pagination": {"hasNextPage": false}}', None, "unexpected response shape"),
        (b'{"queuedPods": []}', None, "unexpected response shape"),
        (None, 404, "unexpected response shape"),
        (None, 500, "HTTP 500"),
    ],
    ids=["not-json", "not-a-list", "no-pagination", "not-found", "server-error"],
)
def test_a_bad_list_is_a_logged_failure(  # noqa: PLR0913, PLR0917, WPS211 -- the case's parameters
    api: tuple[FakeRunpod, str],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    body: bytes | None,
    forced: int | None,
    reason: str,
) -> None:
    """A malformed list page, a 404 or a 5xx on the list ends the pass with one logged line, nothing cancelled."""
    state = api[0]
    state.pages = [[queued("q23")]]
    state.list_body = body
    if forced is not None:
        state.forced = {(GET, QUEUED_LIST_PATH): forced}

    with caplog.at_level(logging.INFO, logger=COMPETITORS_LOGGER):
        state = cancel_now(api, tmp_path)

    assert deletes(state) == []
    assert logged(caplog) == [f"could not cancel run {RUN_ID}'s other queued pods: GET queued pods: {reason}"]


def test_the_list_ends_after_max_pages(
    api: tuple[FakeRunpod, str], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """More than `MAX_PAGES` pages: the list stops there (logged), and the queued pods read so far are cancelled."""
    api[0].pages = [[queued(f"p{index}")] for index in range(MAX_PAGES + 1)]

    with caplog.at_level(logging.INFO, logger=COMPETITORS_LOGGER):
        state = cancel_now(api, tmp_path)

    listed = [path for method, path in state.requests if method == GET and path.startswith(QUEUED_LIST_PATH)]
    assert (len(listed), sorted(state.deleted)) == (MAX_PAGES, sorted(f"p{index}" for index in range(MAX_PAGES)))
    warning = (
        f"the queued-pod list has more than {MAX_PAGES} pages: only run {RUN_ID}'s queued pods on them are cancelled"
    )
    assert warning in logged(caplog)
