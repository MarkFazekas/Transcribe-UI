"""The app's R2 clients are reused per bucket and settings per thread (architecture §6, A27).

The cache's own tests count the builds of a fake factory (no client, no network); the flow test
sends `check_credentials` through the backend against moto.
"""

import dataclasses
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
from support.storage import r2_credentials
from transcribe_ui.api.backend import Backend
from transcribe_ui.credentials.classes import CheckCredentialsRequest, CheckCredentialsResponse, R2Credentials
from transcribe_ui.storage.client import CHECK_LIMITS, TRANSFER_LIMITS, ClientLimits, r2_client
from transcribe_ui.storage.client_cache import R2ClientCache
from transcribe_ui.storage.constants import ERROR_R2_FAILED
from transcribe_ui.storage.errors import StorageError

if TYPE_CHECKING:
    from types_boto3_s3.client import S3Client

# Clients the bounded caches keep.
SMALL_BOUND = 2
# Every test checks the log records for credentials.
pytestmark = pytest.mark.usefixtures("no_credential_logs")


@dataclasses.dataclass
class CountingFactory:
    """Client factory that returns a new fake client per build and records each."""

    built: list[Mock] = dataclasses.field(default_factory=list)
    # The credentials and limits of every build asked for, failed ones included.
    asked: list[tuple[R2Credentials, ClientLimits]] = dataclasses.field(default_factory=list)
    # Builds that fail first (the SDK refusing to build a client).
    failures: int = 0

    def __call__(self, credentials: R2Credentials, limits: ClientLimits) -> "S3Client":
        """Return a new fake client, or fail while failures are left.

        Raises:
            StorageError: A failure was left.
        """
        self.asked.append((credentials, limits))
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
    """Return the transfer client once every thread at the barrier holds its own."""
    client = transfer_client(cache)
    barrier.wait()
    return client


def in_thread[Answer](work: Callable[[], Answer]) -> Answer:
    """Return the result of `work` run on a new thread."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(work).result()


def r2_outcome(backend: Backend) -> str:
    """Return the outcome of the R2 check of a `check_credentials` request."""
    response = backend.execute(CheckCredentialsRequest(action="check_credentials"))
    assert isinstance(response, CheckCredentialsResponse)
    return next(check.outcome for check in response.checks if check.service == "r2")


def test_same_thread_and_settings_reuse_the_client() -> None:
    """A thread asking again for the same credentials and limits gets the client it got first."""
    factory = CountingFactory()
    cache = R2ClientCache(factory)
    first, again = (transfer_client(cache) for _ in range(2))
    assert again is first
    assert factory.built == [first]


def test_each_thread_gets_its_own_client() -> None:
    """Live threads never share a client, even for the same settings."""
    factory = CountingFactory()
    cache = R2ClientCache(factory)
    # Both threads hold their client at once, so neither ends before the other built.
    take = partial(held_client, cache, threading.Barrier(SMALL_BOUND))
    with ThreadPoolExecutor(max_workers=SMALL_BOUND) as pool:
        futures = (pool.submit(take), pool.submit(take))
        clients = [future.result() for future in futures]
    assert factory.built == clients
    assert clients[0] is not clients[1]
    assert transfer_client(cache) not in clients


@pytest.mark.parametrize(
    "changed",
    [
        {"endpoint_url": "https://other.example.invalid"},
        {"bucket": "other-bucket"},
        {"access_key_id": "B" * len(TEST_ACCESS_KEY_ID)},
        {"secret_access_key": "c" * len(TEST_SECRET)},
    ],
)
def test_changed_settings_get_a_new_client(changed: dict[str, str]) -> None:
    """A changed endpoint, bucket or key gives a new client (settings changed in the GUI); the old one stays."""
    factory = CountingFactory()
    cache = R2ClientCache(factory)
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
    """Threads that ask once and end (a pool starting new threads) never grow the cache beyond its bound."""
    factory = CountingFactory()
    cache = R2ClientCache(factory, kept=SMALL_BOUND)
    take = partial(transfer_client, cache)
    for _ in range(SMALL_BOUND * 3):
        in_thread(take)
    cache.close()
    closed = sum(client.close.call_count for client in factory.built)
    assert 1 <= closed <= SMALL_BOUND


def test_failed_build_is_not_kept() -> None:
    """A client the SDK refused to build is tried again on the next call."""
    factory = CountingFactory(failures=1)
    cache = R2ClientCache(factory)
    with pytest.raises(StorageError):
        transfer_client(cache)
    client = transfer_client(cache)
    assert factory.built == [client]
    failed_ask, second_ask = factory.asked
    assert failed_ask == second_ask


def test_close_closes_every_client_and_resets() -> None:
    """`close` closes the kept clients of every thread; the next call builds a new one."""
    factory = CountingFactory()
    cache = R2ClientCache(factory)
    take = partial(transfer_client, cache)
    old = take()
    in_thread(take)
    cache.close()
    for client in factory.built:
        client.close.assert_called_once_with()
    assert take() is not old


def test_backend_reuses_clients_per_thread(tmp_path: Path) -> None:
    """Requests reuse their thread's R2 client; another thread gets its own; closing the backend drops them."""
    clients = RealClients()
    stored = credential_store(
        {
            "r2_endpoint_url": TEST_ENDPOINT,
            "r2_bucket": TEST_BUCKET,
            "r2_access_key_id": TEST_ACCESS_KEY_ID,
            "r2_secret_access_key": TEST_SECRET,
        },
    )
    ports = dataclasses.replace(seeded_ports(tmp_path), credentials=stored, r2_clients=R2ClientCache(clients))
    backend = Backend(ports)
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
    assert outcomes == ["ok", "ok", "ok", "ok"]
    assert built == [1, 2, 3]
