"""Fake media tools whose probe waits until released, to hold a request inside its batch lock."""

import dataclasses
import threading
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from functools import partial
from pathlib import Path

from support.batch_backend import REVIEW, run
from support.batches import batch_ports, build_batch_tree, fake_media
from support.parity import Leg
from transcribe_ui.api.classes import Response
from transcribe_ui.api.ports import CancelToken, Ports
from transcribe_ui.media.classes import ProbeResult
from transcribe_ui.media.fake import FakeMediaTools

# Releases the held probe, waits for the review and returns its response(s).
type Finish = Callable[[], list[Response]]
# Longest a test waits for a thread to reach its blocking point or to finish.
THREAD_TIMEOUT_S = 10


@dataclasses.dataclass
class BlockingMedia(FakeMediaTools):
    """Fake media tools whose probe signals `entered`, then waits for `release` before probing."""

    entered: threading.Event = dataclasses.field(default_factory=threading.Event)
    release: threading.Event = dataclasses.field(default_factory=threading.Event)

    def probe(self, source: Path, cancel: CancelToken) -> ProbeResult:
        """Signal, wait for the release, then probe."""
        self.entered.set()
        assert self.release.wait(THREAD_TIMEOUT_S)
        return super().probe(source, cancel)


def _blocking_ports(media: BlockingMedia, root: Path) -> Ports:
    return dataclasses.replace(batch_ports(root), media=media)


@contextmanager
def blocking_leg(root: Path) -> Iterator[tuple[Leg, BlockingMedia]]:
    """Return a batch backend under `root` whose probes block, and its media tools (closed afterwards)."""
    media = BlockingMedia(probes=fake_media().probes)
    leg = Leg.create(root, None, build_batch_tree, partial(_blocking_ports, media))
    with closing(leg):
        yield leg, media


@contextmanager
def review_running(leg: Leg, media: BlockingMedia) -> Iterator[Finish]:
    """Run `review_batch` of the first batch in a thread, held in its first probe while the block runs.

    Yields a function that releases the probe, waits for the review and returns its response(s).
    """
    outcome: list[Response] = []
    worker = threading.Thread(target=lambda: outcome.append(run(leg, REVIEW)))
    worker.start()
    try:
        assert media.entered.wait(THREAD_TIMEOUT_S), "the review did not reach its probe"
        yield lambda: _finished(media, worker, outcome)
    finally:
        media.release.set()
        worker.join(THREAD_TIMEOUT_S)


def _finished(media: BlockingMedia, worker: threading.Thread, outcome: list[Response]) -> list[Response]:
    media.release.set()
    worker.join(THREAD_TIMEOUT_S)
    return outcome
