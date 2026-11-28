"""The settling of interrupted cleanups and the bucket identity they belong to (architecture §3.3 "Unknown batch").

A record belongs to the bucket the store was opened for: a hash of the normalised endpoint and
the bucket name, never the endpoint itself. An R2 error about R2 itself (unreachable, the
credentials, the bucket) stops the settling, and every record waits for the next refresh; one
about a single object keeps that record and the others go on.
"""

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import SecretStr

from support.credentials import TEST_ACCESS_KEY_ID, TEST_BUCKET, TEST_SECRET, moto_bucket
from support.runs import JSON_TYPE, RunsWorld
from support.storage import store_client
from support.upload import upload_world
from transcribe_contracts.layout import audio_key, manifest_key
from transcribe_ui.cleanup.pending import finish_pending_cleanups, record_pending
from transcribe_ui.credentials.classes import R2Credentials
from transcribe_ui.state.models import PendingCleanupRow
from transcribe_ui.storage.client import bucket_identity
from transcribe_ui.storage.constants import ERROR_R2_BUCKET_NOT_FOUND, ERROR_R2_FAILED, ERROR_R2_UNREACHABLE
from transcribe_ui.storage.errors import StorageError
from transcribe_ui.storage.r2 import ObjectInfo, R2ObjectStore

# Two jobs of other computers whose cleanup was interrupted.
JOBS = ("batch_20260101_090000", "batch_20260101_100000")
# The logger of the settling.
PENDING_LOGGER = "transcribe_ui.cleanup.pending"
# An item of the first job.
ITEM_ID = "01JDZZZZZZZZZZZZZZZZZZZZ09"
# One endpoint written in two ways, and the bucket.
ENDPOINT = "https://ACCOUNT.r2.cloudflarestorage.com:443/"
SAME_ENDPOINT = "https://account.r2.cloudflarestorage.com"
BUCKET = "jobs"


def _credentials(endpoint: str, bucket: str = BUCKET) -> R2Credentials:
    return R2Credentials.model_validate(
        {
            "endpoint_url": endpoint,
            "bucket": bucket,
            "access_key_id": SecretStr(TEST_ACCESS_KEY_ID),
            "secret_access_key": SecretStr(TEST_SECRET),
        },
    )


def test_the_identity_hashes_the_normalised_bucket() -> None:
    """Case, the default port and a trailing slash do not change it; another bucket does; the endpoint is not in it."""
    identity = bucket_identity(_credentials(ENDPOINT))
    same = bucket_identity(_credentials(SAME_ENDPOINT))
    other = bucket_identity(_credentials(SAME_ENDPOINT, bucket="other"))
    assert (identity == same, identity == other, "account" in identity, len(identity)) == (True, False, False, 64)


class _FailingHeads(R2ObjectStore):
    """The test bucket, whose HEADs fail with one code; counts them."""

    def __init__(self, code: str) -> None:
        """Fail every HEAD with `code`."""
        super().__init__(store_client(), TEST_BUCKET, identity="test-bucket")
        self._code = code
        self.heads = 0

    def head(self, key: str) -> ObjectInfo | None:
        """Fail."""
        self.heads += 1
        raise StorageError(self._code, "head", key)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[RunsWorld]:
    """A backend over moto."""
    with moto_bucket(), upload_world(tmp_path / "leg") as created:
        yield created


def _settled(world: RunsWorld, code: str) -> tuple[tuple[str, ...], int, int]:
    """Record both jobs, settle with HEADs failing with `code`; return the finished, the HEADs, the records left."""
    store = _FailingHeads(code)
    context = world.context()
    for batch_id in JOBS:
        record_pending(context, store, batch_id)
    finished = finish_pending_cleanups(context, store)
    with world.ports.state.session() as session:
        left = session.query(PendingCleanupRow).count()
    return finished, store.heads, left


def test_r2_unreachable_stops_the_settling(world: RunsWorld) -> None:
    """R2 itself failing stops at the first record; both records wait for the next refresh."""
    assert _settled(world, ERROR_R2_UNREACHABLE) == ((), 1, len(JOBS))


def test_one_object_failing_lets_the_others_go_on(world: RunsWorld) -> None:
    """An error about one object keeps its record and goes on to the next."""
    assert _settled(world, ERROR_R2_FAILED) == ((), len(JOBS), len(JOBS))


class _MissingBucket(R2ObjectStore):
    """The test bucket (the job's objects are not there), but `check_access` says the bucket is missing."""

    def __init__(self) -> None:
        """Wrap the test bucket."""
        super().__init__(store_client(), TEST_BUCKET, identity="test-bucket")

    def check_access(self) -> None:
        """Fail as a missing bucket does."""
        raise StorageError(ERROR_R2_BUCKET_NOT_FOUND, "list", TEST_BUCKET)


def _left(world: RunsWorld) -> int:
    with world.ports.state.session() as session:
        return session.query(PendingCleanupRow).count()


def test_a_missing_bucket_keeps_the_record(world: RunsWorld) -> None:
    """Neither object, and the bucket proof fails with `r2_bucket_not_found`: the record is kept."""
    store = _MissingBucket()
    context = world.context()
    record_pending(context, store, JOBS[0])
    assert (finish_pending_cleanups(context, store), _left(world)) == ((), 1)


def test_objects_without_the_marker_keep_the_record(world: RunsWorld, caplog: pytest.LogCaptureFixture) -> None:
    """Objects but neither the manifest nor the marker: kept (one warning), until the upload's manifest drops it.

    Nothing is deleted: it may be an upload in progress.
    """
    store = R2ObjectStore(store_client(), TEST_BUCKET, identity="test-bucket")
    audio = audio_key(JOBS[0], ITEM_ID, "flac", None)
    world.store.write(audio, b"{}", JSON_TYPE)
    context = world.context()
    record_pending(context, store, JOBS[0])
    with caplog.at_level(logging.DEBUG, logger=PENDING_LOGGER):
        kept = [(finish_pending_cleanups(context, store), _left(world)) for _check in range(2)]
    levels = [record.levelno for record in caplog.records if record.name == PENDING_LOGGER]
    world.store.write(manifest_key(JOBS[0]), b"{}", JSON_TYPE)
    published = (finish_pending_cleanups(context, store), _left(world), world.store.head(audio) is not None)
    assert (kept, levels, published) == ([((), 1), ((), 1)], [logging.WARNING, logging.DEBUG], ((), 0, True))
