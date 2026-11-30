"""Extra moto buckets (one per parity leg of the upload tests, or per interrupted attempt) and shared R2 clients (plan m5 M5.10)."""

import threading
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

import boto3

from support.batches import batch_ports
from support.credentials import TEST_ACCESS_KEY_ID, TEST_ENDPOINT, TEST_SECRET
from support.runpod import Cloud, credential_store
from support.runpod_api import FAKE_API_KEY
from support.runs import JSON_TYPE
from support.storage import store_client
from transcribe_ui.api.ports import Ports
from transcribe_ui.credentials.classes import R2Credentials
from transcribe_ui.storage.client import ClientLimits, r2_client
from transcribe_ui.storage.client_cache import R2ClientCache
from transcribe_ui.storage.r2 import R2ObjectStore

if TYPE_CHECKING:
    from types_boto3_s3.client import S3Client

# Prefix of the moto buckets of the parity legs.
LEG_BUCKET_PREFIX = "upload-leg-"


def create_bucket(name: str) -> None:
    """Create one more bucket in the running moto mock."""
    _setup_client().create_bucket(Bucket=name)


@cache
def _setup_client() -> "S3Client":
    """Return one client for bucket creation (moto serves it whenever a mock is active)."""
    return boto3.session.Session().client(
        "s3",
        region_name="us-east-1",
        endpoint_url=TEST_ENDPOINT,
        aws_access_key_id="setup",
        aws_secret_access_key="setup",  # noqa: S106 -- moto ignores credentials.
    )


@cache
def shared_client() -> "S3Client":
    """Return one client of the app's settings for the tests' own reads (moto serves it in every mock)."""
    return store_client()


def bucket_store(bucket: str) -> R2ObjectStore:
    """Return a store on a moto bucket."""
    return R2ObjectStore(shared_client(), bucket, identity=bucket)


@dataclass
class UploadLegs:
    """Ports factory for the parity runner: per leg its own moto bucket and fake Runpod API, seeded alike.

    Run it inside `moto_bucket()`.
    """

    # Keys written into each leg's bucket before the first request.
    seed: Sequence[str] = ()
    # The legs' buckets, in creation order (backend leg first).
    buckets: list[str] = field(default_factory=list)

    def __call__(self, root: Path) -> Ports:
        """Return the ports of one leg."""
        bucket = f"{LEG_BUCKET_PREFIX}{len(self.buckets) + 1}"
        create_bucket(bucket)
        self.buckets.append(bucket)
        store = bucket_store(bucket)
        for key in self.seed:
            store.write(key, b"{}", JSON_TYPE)
        credentials = credential_store(
            {
                "r2_endpoint_url": TEST_ENDPOINT,
                "r2_bucket": bucket,
                "r2_access_key_id": TEST_ACCESS_KEY_ID,
                "r2_secret_access_key": TEST_SECRET,
                "runpod_api_key": FAKE_API_KEY,
            },
        )
        return replace(batch_ports(root), credentials=credentials, runpod=Cloud().access())


def shared_r2_clients(ports: Ports) -> Ports:
    """Make the ports reuse one R2 client per connection settings, whatever the bucket, across tests.

    Building a boto3 client loads the S3 service model (the app keeps one per bucket and thread,
    in a cache per ports); the interruption tests send hundreds of requests, each attempt on its
    own bucket and ports, so they share the clients beyond that. A client is not tied to a
    bucket: the object store names the bucket per call.
    """
    return replace(ports, r2_clients=R2ClientCache(_shared_client))


# What a client is built from: the endpoint, the key pair and the limits (not the bucket).
type _ClientKey = tuple[str, str, str, ClientLimits]


class _ClientCache:
    """R2 clients of the interruption tests, by connection settings; one cache per test process.

    Requests may ask for a client on several threads at once, so the clients are read and built
    under the lock; a client itself is then shared as the app shares its own (boto3 clients are
    thread-safe).
    """

    def __init__(self) -> None:
        """Start empty."""
        self._clients: dict[_ClientKey, S3Client] = {}
        self._lock = threading.Lock()

    def __call__(self, credentials: R2Credentials, limits: ClientLimits) -> "S3Client":
        """Return the client of the settings, built on first use."""
        key = (
            str(credentials.endpoint_url),
            credentials.access_key_id.get_secret_value(),
            credentials.secret_access_key.get_secret_value(),
            limits,
        )
        with self._lock:
            if key not in self._clients:
                self._clients[key] = r2_client(credentials, limits)
            return self._clients[key]


# The shared clients.
_shared_client = _ClientCache()
