"""The app's R2 clients are reused per bucket and settings per thread (architecture §6, A27).

The cache's own tests count the builds of a fake factory (no client, no network); the flow tests
send `check_credentials` through the backend against moto, and run the CLI.
"""

import dataclasses
import io
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest

from support.credentials import TEST_ACCESS_KEY_ID, TEST_BUCKET, TEST_ENDPOINT, TEST_SECRET, moto_bucket
from support.fakes import seeded_ports
from support.runpod import credential_store
from support.runs_lock import THREAD_TIMEOUT_S
from support.storage import r2_credentials
from transcribe_ui.api.backend import Backend
from transcribe_ui.cli.console import Console
from transcribe_ui.cli.constants import EXIT_OK
from transcribe_ui.cli.main import main
from transcribe_ui.credentials.classes import CheckCredentialsRequest, CheckCredentialsResponse, R2Credentials
from transcribe_ui.storage.client import CHECK_LIMITS, TRANSFER_LIMITS, ClientLimits, r2_client
from transcribe_ui.storage.client_cache import R2ClientCache
from transcribe_ui.storage.constants import ERROR_R2_FAILED
from transcribe_ui.storage.errors import StorageError

if TYPE_CHECKING:
    from types_boto3_s3.client import S3Client

# Clients the bounded caches keep.
SMALL_BOUND = 2
# Threads alive at once in the bound test: more than the bound keeps.
LIVE_THREADS = SMALL_BOUND * 3
# The thread id of the tests that replace it.
FIXED_THREAD_ID = 7
# Outcome of a passed check.
OK = "ok"
# Every test checks the log records for credentials.
pytestmark = pytest.mark.usefixtures("no_credential_logs")


@pytest.fixture
def factory() -> "CountingFactory":
    """Return a factory of fake clients."""
    return CountingFactory()


@pytest.fixture
def cache(factory: "CountingFactory") -> R2ClientCache:
    """Return a cache over the fake factory, with the default bound and the real thread ids."""
    return R2ClientCache(factory)


@dataclasses.dataclass
class CountingFactory:
    """Client factory that returns a new fake client per build and records each."""

    built: list[Mock] = dataclasses.field(default_factory=list)
    # The credentials and limits of every build asked for, failed ones included.
    asked: list[tuple[R2Credentials, ClientLimits]] = dataclasses.field(default_factory=list)
    # Builds that fail first (the SDK refusing to build a client).
    failures: int = 0
    # Called during the next build (once), as if another thread did it meanwhile.
    meanwhile: Callable[[], None] | None = None

    def __call__(self, credentials: R2Credentials, limits: ClientLimits) -> "S3Client":
        """Return a new fake client, or fail while failures are left.

        Raises:
            StorageError: A failure was left.
        """
        self.asked.append((credentials, limits))
        if self.meanwhile is not None:
            during = self.meanwhile
            self.meanwhile = None
            during()
        if self.failures:
            self.failures -= 1
            raise StorageError(ERROR_R2_FAILED, "connect", "ValueError")
        client = Mock(name=f"client{len(self.built)}")
        self.built.append(client)
        return client


@dataclasses.dataclass
class RealClients:
    """Client factory that builds the app's real clients and records each (served by moto)."""

    built: list["S3Client"] = dataclasses.field(default_factory=list)

    def __call__(self, credentials: R2Credentials, limits: ClientLimits) -> "S3Client":
        """Build and record a real client."""
        client = r2_client(credentials, limits)
        self.built.append(client)
        return client


def transfer_client(cache: R2ClientCache, bucket: str = TEST_BUCKET) -> "S3Client":
    """Return the cache's transfer client of the test credentials on `bucket`."""
    return cache(r2_credentials(bucket), TRANSFER_LIMITS)


def held_client(cache: R2ClientCache, barrier: threading.Barrier) -> "S3Client":
    """Return the transfer client once every thread at the barrier holds its own (so their ids differ)."""
    client = transfer_client(cache)
    barrier.wait()
    return client


def held_together(cache: R2ClientCache, threads: int) -> list["S3Client"]:
    """Return the transfer clients of `threads` threads alive at once, which then end."""
    # A thread that fails breaks the barrier for the others at the latest after the timeout.
    take = partial(held_client, cache, threading.Barrier(threads, timeout=THREAD_TIMEOUT_S))
    with ThreadPoolExecutor(max_workers=threads) as pool:
        futures = [pool.submit(take) for _ in range(threads)]
        return [future.result() for future in futures]


def in_thread[Answer](work: Callable[[], Answer]) -> Answer:
    """Return the result of `work` run on a new thread."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(work).result()


def ids(clients: list["S3Client"] | list[Mock]) -> set[int]:
    """Return the identities of the clients (build order is not submit order)."""
    return {id(client) for client in clients}


def r2_outcome(backend: Backend, request: CheckCredentialsRequest | None = None) -> str:
    """Return the outcome of the R2 check of a `check_credentials` request (the stored credentials by default)."""
    checked = CheckCredentialsRequest(action="check_credentials") if request is None else request
    response = backend.execute(checked)
    assert isinstance(response, CheckCredentialsResponse)
    return next(check.outcome for check in response.checks if check.service == "r2")


def stored_backend(tmp_path: Path, clients: RealClients) -> Backend:
    """Return a backend with the test R2 credentials stored, building its clients with `clients`."""
    stored = credential_store(
        {
            "r2_endpoint_url": TEST_ENDPOINT,
            "r2_bucket": TEST_BUCKET,
            "r2_access_key_id": TEST_ACCESS_KEY_ID,
            "r2_secret_access_key": TEST_SECRET,
        },
    )
    return Backend(dataclasses.replace(seeded_ports(tmp_path), credentials=stored, r2_clients=R2ClientCache(clients)))


def test_same_thread_and_settings_reuse_the_client(factory: CountingFactory, cache: R2ClientCache) -> None:
    """A thread asking again for the same credentials and limits gets the client it got first."""
    take = partial(transfer_client, cache)
    first, again = (take() for _ in range(2))
    assert again is first
    assert factory.built == [first]


def test_each_thread_gets_its_own_client(factory: CountingFactory, cache: R2ClientCache) -> None:
    """Live threads never share a client, even for the same settings."""
    clients = held_together(cache, SMALL_BOUND)
    assert ids(factory.built) == ids(clients)
    assert len(ids(clients)) == SMALL_BOUND
    assert transfer_client(cache) not in clients


def test_a_later_thread_with_its_id_takes_over() -> None:
    """A thread that gets an ended thread's id (forced here) gets that thread's client."""
    factory = CountingFactory()
    cache = R2ClientCache(factory, thread_id=lambda: FIXED_THREAD_ID)
    take = partial(transfer_client, cache)
    first = in_thread(take)
    assert in_thread(take) is first
    assert factory.built == [first]


@pytest.mark.parametrize(
    "changed",
    [
        {"endpoint_url": "https://other.example.invalid"},
        {"bucket": "other-bucket"},
        {"access_key_id": "B" * len(TEST_ACCESS_KEY_ID)},
        {"secret_access_key": "c" * len(TEST_SECRET)},
    ],
)
def test_changed_settings_get_a_new_client(
    changed: dict[str, str], factory: CountingFactory, cache: R2ClientCache
) -> None:
    """A changed endpoint, bucket or key gives a new client (settings changed in the GUI); the old one stays."""
    before = r2_credentials()
    old = cache(before, TRANSFER_LIMITS)
    new = cache(R2Credentials.model_validate({**before.model_dump(), **changed}), TRANSFER_LIMITS)
    assert cache(before, TRANSFER_LIMITS) is old
    assert factory.built == [old, new]


def test_other_limits_get_a_new_client() -> None:
    """The credential check's short limits and the transfers' limits are two clients."""
    cache = R2ClientCache(CountingFactory())
    assert cache(r2_credentials(), CHECK_LIMITS) is not transfer_client(cache)


def test_least_recently_used_is_dropped() -> None:
    """The cache keeps at most its bound; the client used longest ago is built again when asked for."""
    factory = CountingFactory()
    cache = R2ClientCache(factory, kept=SMALL_BOUND)
    first = transfer_client(cache, "bucket-1")
    second = transfer_client(cache, "bucket-2")
    # Using the first again makes the second the one used longest ago, so the third drops it.
    reused = transfer_client(cache, "bucket-1")
    third = transfer_client(cache, "bucket-3")
    kept = transfer_client(cache, "bucket-1")
    rebuilt = transfer_client(cache, "bucket-2")
    assert (reused, kept) == (first, first)
    assert factory.built == [first, second, third, rebuilt]
    # A dropped client is not closed: a running request may still hold it.
    factory.built[1].close.assert_not_called()


def test_ended_threads_clients_stay_bounded() -> None:
    """More threads than the bound, alive at once and then ended, leave only the bound's clients kept."""
    factory = CountingFactory()
    cache = R2ClientCache(factory, kept=SMALL_BOUND)
    clients = held_together(cache, LIVE_THREADS)
    cache.close()
    closed = [client for client in factory.built if client.close.called]
    assert ids(factory.built) == ids(clients)
    assert len(factory.built) == LIVE_THREADS
    assert len(closed) == SMALL_BOUND


def test_failed_build_is_not_kept() -> None:
    """A client the SDK refused to build is tried again on the next call."""
    factory = CountingFactory(failures=1)
    cache = R2ClientCache(factory)
    take = partial(transfer_client, cache)
    with pytest.raises(StorageError):
        take()
    client = take()
    assert factory.built == [client]
    failed_ask, second_ask = factory.asked
    assert failed_ask == second_ask


def test_close_closes_every_client_and_resets(factory: CountingFactory, cache: R2ClientCache) -> None:
    """`close` closes the kept clients of every thread; the next call builds a new one."""
    take = partial(transfer_client, cache)
    old = take()
    in_thread(take)
    cache.close()
    for client in factory.built:
        client.close.assert_called_once_with()
    assert take() is not old


def test_close_closes_the_others_when_one_fails(factory: CountingFactory, cache: R2ClientCache) -> None:
    """A client whose `close` fails does not keep the others open; the failure is raised after them."""
    transfer_client(cache, "bucket-1")
    transfer_client(cache, "bucket-2")
    factory.built[0].close.side_effect = OSError("close failed")
    with pytest.raises(OSError, match="close failed"):
        cache.close()
    factory.built[1].close.assert_called_once_with()


def test_a_build_overlapping_close_is_not_kept(factory: CountingFactory, cache: R2ClientCache) -> None:
    """A client built while `close` ran is returned to its caller but not kept."""
    factory.meanwhile = cache.close
    overlapped = transfer_client(cache)
    assert transfer_client(cache) is not overlapped
    assert factory.built[0] is overlapped


def test_a_single_use_client_is_closed_after_use(factory: CountingFactory, cache: R2ClientCache) -> None:
    """`single_use` builds a client for one use, closes it after, and keeps nothing."""
    with cache.single_use(r2_credentials(), CHECK_LIMITS) as client:
        factory.built[0].close.assert_not_called()
    factory.built[0].close.assert_called_once_with()
    assert cache(r2_credentials(), CHECK_LIMITS) is not client


def test_backend_reuses_clients_per_thread(tmp_path: Path) -> None:
    """Requests reuse their thread's R2 client; another thread gets its own; closing the backend drops them."""
    clients = RealClients()
    backend = stored_backend(tmp_path, clients)
    built: list[int] = []
    with moto_bucket():
        outcomes = [r2_outcome(backend), r2_outcome(backend)]
        built.append(len(clients.built))
        outcomes.append(in_thread(partial(r2_outcome, backend)))
        built.append(len(clients.built))
        backend.close()
        outcomes.append(r2_outcome(backend))
        built.append(len(clients.built))
    backend.close()
    assert outcomes == [OK, OK, OK, OK]
    assert built == [1, 2, 3]


def test_a_check_of_typed_credentials_keeps_no_client(tmp_path: Path) -> None:
    """`check_credentials` with R2 credentials in the request builds a client per check; the stored ones reuse theirs."""
    clients = RealClients()
    backend = stored_backend(tmp_path, clients)
    typed = CheckCredentialsRequest.model_validate(
        {
            "action": "check_credentials",
            "r2_endpoint_url": TEST_ENDPOINT,
            "r2_bucket": TEST_BUCKET,
            "r2_access_key_id": TEST_ACCESS_KEY_ID,
            "r2_secret_access_key": TEST_SECRET,
        },
    )
    built: list[int] = []
    with moto_bucket():
        outcomes = [r2_outcome(backend, typed), r2_outcome(backend, typed)]
        built.append(len(clients.built))
        outcomes.extend((r2_outcome(backend), r2_outcome(backend)))
        built.append(len(clients.built))
    backend.close()
    assert outcomes == [OK, OK, OK, OK]
    assert built == [2, 3]


def test_the_cli_closes_the_clients(tmp_path: Path, factory: CountingFactory, cache: R2ClientCache) -> None:
    """The CLI closes the backend when its command ends: the kept R2 clients are closed."""
    transfer_client(cache)
    backend = Backend(dataclasses.replace(seeded_ports(tmp_path), r2_clients=cache))
    code = main(["--version"], make_backend=lambda: backend, console=Console(stdout=io.BytesIO()))
    assert code == EXIT_OK
    factory.built[0].close.assert_called_once_with()


def test_single_use_closes_on_failure(factory: CountingFactory, cache: R2ClientCache) -> None:
    """`single_use` closes its client even when the block raises."""
    with pytest.raises(StorageError), cache.single_use(r2_credentials(), CHECK_LIMITS):
        raise StorageError(ERROR_R2_FAILED, "check", "ValueError")
    factory.built[0].close.assert_called_once_with()
