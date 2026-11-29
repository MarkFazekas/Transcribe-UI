"""Worlds copied from one prepared template: the interruption tests start every attempt from the same state.

Preparing a world (a new database migrated, a batch seeded or reviewed, objects written) costs
more than copying it. A template is prepared once per test, inside `moto_bucket()`, on its own
bucket; each attempt gets a copy of its local state (the database) on a fresh bucket holding a
copy of the template bucket's objects. The copies' items still point at the template's media
tree, which must stay unchanged.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from support.buckets import bucket_store, create_bucket, shared_client
from support.interrupt import shared_r2_clients
from support.runs import RunsWorld
from support.upload import copied_world, upload_world
from transcribe_ui.api.ports import Ports

# Wraps the ports of a world (media tools, R2 clients).
type PortsWrap = Callable[[Ports], Ports]


@dataclass(frozen=True)
class Template:
    """A prepared world, closed: its root (local state) and its bucket."""

    root: Path
    bucket: str

    @classmethod
    def prepare(cls, root: Path, bucket: str, seed: Callable[[RunsWorld], object]) -> Self:
        """Seed a world on a new bucket (inside `moto_bucket()`) and close it; return it as a template.

        Its installation id is created now, so every copy acts as the same installation.
        """
        create_bucket(bucket)
        with upload_world(root, bucket, wrap=shared_r2_clients) as world:
            seed(world)
            world.ports.installation.current()
        return cls(root, bucket)

    @contextmanager
    def copy(self, root: Path, bucket: str, wrap: PortsWrap = shared_r2_clients) -> Iterator[RunsWorld]:
        """Return a world on a copy of the template's local state, on a new bucket with the template's objects."""
        create_bucket(bucket)
        client = shared_client()
        for listed in bucket_store(self.bucket).list_objects(""):
            client.copy_object(Bucket=bucket, Key=listed.key, CopySource={"Bucket": self.bucket, "Key": listed.key})
        with copied_world(self.root, root, bucket, wrap) as world:
            yield world
