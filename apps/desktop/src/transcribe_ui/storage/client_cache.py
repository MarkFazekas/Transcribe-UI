"""The app's R2 clients, reused: one per bucket and connection settings per thread (architecture §6, A27).

Building a boto3 client loads the S3 service model and starts a session; the app used to do it
for every request. The cache is keyed by the calling thread's id, the whole `R2Credentials`
(endpoint, bucket, key pair) and the client's limits, so changed settings get a new client and
no two live threads share one.

Why a dict keyed by `threading.get_ident()` and not `threading.local`: the cache stays bounded
on its own terms (`R2_CLIENTS_KEPT`, least recently used dropped first), it can be closed from
the thread that shuts the app down, and tests reset it. A thread id is unique among the live
threads; a later thread that gets a finished thread's id takes over that thread's clients,
which nobody else uses any more. The GUI's Qt pools end idle threads and start new ones, so the
clients of ended threads pile up until the bound drops them.
"""

import threading
from collections import OrderedDict
from typing import TYPE_CHECKING

from transcribe_ui.storage.client import TRANSFER_LIMITS, ClientLimits, R2ClientFactory, r2_client
from transcribe_ui.storage.constants import R2_CLIENTS_KEPT

if TYPE_CHECKING:
    from types_boto3_s3.client import S3Client

    from transcribe_ui.credentials.classes import R2Credentials

# What a cached client is for: the thread's id, the credentials (bucket included) and the limits.
type _ClientKey = tuple[int, R2Credentials, ClientLimits]


class R2ClientCache:
    """Returns the calling thread's client for the credentials and limits, built on first use; thread-safe."""

    def __init__(self, build: R2ClientFactory = r2_client, kept: int = R2_CLIENTS_KEPT) -> None:
        """Build clients with `build` (tests: a recording or shared factory) and keep at most `kept` of them."""
        self._build = build
        self._kept = kept
        self._clients: OrderedDict[_ClientKey, S3Client] = OrderedDict()
        self._lock = threading.Lock()

    def __call__(self, credentials: "R2Credentials", limits: ClientLimits = TRANSFER_LIMITS) -> "S3Client":
        """Return this thread's client for the credentials and limits (an `R2ClientFactory`).

        The client is built outside the lock (loading the service model is slow, and other
        threads must not wait for it); only this thread builds for its own key, so no second
        client for the same key can race it in. A failed build caches nothing, so the next call
        tries again. A request that fails (refused credentials, an unreachable endpoint) does not
        break its client: the same settings would fail the same way with a new one, and changed
        settings are a new key anyway.

        Raises:
            StorageError: The SDK refused to build the client (from `r2_client`).
        """
        key = (threading.get_ident(), credentials, limits)
        with self._lock:
            cached = self._clients.get(key)
            if cached is not None:
                self._clients.move_to_end(key)
                return cached
        client = self._build(credentials, limits)
        with self._lock:
            self._clients[key] = client
            while len(self._clients) > self._kept:
                # Not closed: a live request may still hold it; its connections close when it is collected.
                self._clients.popitem(last=False)
        return client

    def close(self) -> None:
        """Close and forget every kept client (the backend, when the GUI closes; tests reset the cache with it).

        Meant for when no request runs any more. botocore's `close` only clears the client's
        connection pools, so a client still in use opens new connections. The cache stays
        usable; the next call builds a new client.
        """
        with self._lock:
            clients = list(self._clients.values())
            self._clients.clear()
        for client in clients:
            client.close()
