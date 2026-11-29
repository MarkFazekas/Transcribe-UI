"""Worlds copied from one prepared template: the interruption tests start every attempt from the same state.

Preparing a world (a new database migrated, a batch seeded or reviewed, objects written) costs
more than copying it. A template is prepared once per test, inside `moto_bucket()`, on its own
bucket; each attempt gets a copy of its local state (the database) on a fresh bucket holding a
copy of the template bucket's objects. The copies' items still point at the template's media
tree, which is shared read-only: `Template.assert_tree_unchanged` checks it after the attempts.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from support.batches import MEDIA
from support.buckets import bucket_store, create_bucket, shared_client, shared_r2_clients
from support.runs import RunsWorld
from support.upload import copied_world, open_uploads, upload_world
from transcribe_ui.api.ports import Ports

# Wraps the ports of a world (media tools, R2 clients).
type PortsWrap = Callable[[Ports], Ports]
# One file of a media tree: its path under the tree's root, its size and its mtime (ns).
type TreeEntry = tuple[str, int, int]


def tree_snapshot(root: Path) -> tuple[TreeEntry, ...]:
    """Return every file of the media tree under the root (path, size, mtime), sorted."""
    entries: list[TreeEntry] = []
    for path in (root / MEDIA).rglob("*"):
        if path.is_file():
            stat = path.stat()
            entries.append((path.relative_to(root).as_posix(), stat.st_size, stat.st_mtime_ns))
    return tuple(sorted(entries))


@dataclass(frozen=True)
class Template:
    """A prepared world, closed: its root (local state and media tree), its bucket and its tree's snapshot."""

    root: Path
    bucket: str
    tree: tuple[TreeEntry, ...]

    @classmethod
    def prepare(cls, root: Path, bucket: str, seed: Callable[[RunsWorld], object]) -> Self:
        """Seed a world on a new bucket (inside `moto_bucket()`) and close it; return it as a template.

        Its installation id is created now, so every copy acts as the same installation. The
        seed must leave no open multipart upload: a copy takes the bucket's objects only.
        """
        create_bucket(bucket)
        with upload_world(root, bucket, wrap=shared_r2_clients) as world:
            seed(world)
            world.ports.installation.current()
        assert not open_uploads(bucket), "a template copy would lose the open multipart uploads"
        return cls(root, bucket, tree_snapshot(root))

    @contextmanager
    def copy(self, root: Path, bucket: str, wrap: PortsWrap = shared_r2_clients) -> Iterator[RunsWorld]:
        """Return a world on a copy of the template's local state, on a new bucket with the template's objects.

        The copy's id source restarts from the seed, so the next ids it draws are the ones the
        template's seed step drew first. A seed that draws ids (a scan, a created batch) suits
        attempts that draw none (`run_upload`, `cleanup_cloud`); attempts that draw ids (a retry
        batch's items) need a seed with fixed ids (`seed_world`).
        """
        create_bucket(bucket)
        client = shared_client()
        for listed in bucket_store(self.bucket).list_objects(""):
            client.copy_object(Bucket=bucket, Key=listed.key, CopySource={"Bucket": self.bucket, "Key": listed.key})
        with copied_world(self.root, root, bucket, wrap) as world:
            yield world

    def assert_tree_unchanged(self) -> None:
        """Assert that the shared media tree is as it was prepared (the copies only read it)."""
        assert tree_snapshot(self.root) == self.tree
