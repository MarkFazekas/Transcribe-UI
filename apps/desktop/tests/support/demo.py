"""Demo data of the README's screenshots (plan m8 M8.6): a small media library and what the worker makes of it.

The library (`demo_library.json`) is a tree of sparse files (realistic sizes, no content) that the
fake media tools know by name, with realistic lengths; the documentary has the audio tracks and
embedded subtitles of the batch tests' film. Its leg is built like the end-to-end flow's
(`LaunchLegs`: moto, the fake Runpod API, the cloud set up). The simulated worker writes its
results into that leg's bucket at a pace between the estimate's low and high factors.
"""

import json
import os
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from support.batches import FILM_PROBE, LOCAL_ZONE
from support.fakes import seeded_ports
from support.monitor import write_status
from support.runpod import Cloud
from support.trees import FIXED_MTIME_NS
from support.worker_sim import SimulatedJob, end_run, job_counts, write_job_result
from transcribe_contracts.classes import JobRef, RepeatFinding, TranscriptChecks
from transcribe_contracts.classes import JobStatus as ResultStatus
from transcribe_ui.api.ports import Ports
from transcribe_ui.batches.responses import BatchDetail
from transcribe_ui.media.classes import AudioTrack, ProbeResult
from transcribe_ui.media.fake import FakeMediaTools
from transcribe_ui.storage.r2 import R2ObjectStore

# The demo library's files, sizes and lengths.
LIBRARY_FILE = Path(__file__).with_name("demo_library.json")
# The scanned folder of the demo library inside its root.
LIBRARY = "Videos"
# Bytes in a megabyte, as the demo sizes count them.
MEGABYTE = 1_000_000
# Seconds in a minute, for the demo lengths.
MINUTE = 60
# The documentary: a Hungarian and an English audio track, an English text and a Hungarian picture subtitle.
DOCUMENTARY = "Ocean Life.mkv"
# A video whose transcription fails in Hungarian (the job page then offers Retry).
FAILING = "Mountains at Night.mkv"
# A video without speech in English.
SPEECHLESS = "Summer holiday 2025.mov"
# The demo file whose English transcript repeats a sung word (the job page advises careful mode).
SINGING = "Birthday party 2024.mp4"
# How often, and where, the sung word repeats, and the transcript's compression ratio.
SUNG_REPEATS = 12
SUNG_AT_S = 192.0
SUNG_SEGMENT = 41
SUNG_RATIO = 1.6
# Target languages of the demo job, in the worker's order.
DEMO_LANGUAGES = ("en", "hu")
# How many transcriptions the worker has finished when the Cloud page is pictured.
DONE_WHEN_PICTURED = 6
# Time the simulated worker takes to start (image, model) before its first transcription.
WORKER_STARTUP = timedelta(minutes=8)
# Seconds the simulated worker spends per second of audio (between the estimate's low and high factors).
WORKER_PACE = 0.1
# Time the worker has spent on the transcription in progress when the Cloud page is pictured.
IN_PROGRESS = timedelta(minutes=2)


@dataclass(frozen=True)
class DemoMedia:
    """A media file of the demo library: its path under the library, its size and its length."""

    path: str
    megabytes: int
    minutes: int
    video: bool

    @property
    def name(self) -> str:
        """Return the file's name."""
        return Path(self.path).name


@dataclass(frozen=True)
class DemoSubtitle:
    """A subtitle file next to a media file of the demo library."""

    path: str
    size_bytes: int


@dataclass(frozen=True)
class DemoJob:
    """A transcription of the demo job as the simulated worker does it: its outcome and its audio's length."""

    job: SimulatedJob
    audio_s: float


def _library() -> tuple[tuple[DemoMedia, ...], tuple[DemoSubtitle, ...]]:
    listed = json.loads(LIBRARY_FILE.read_text(encoding="utf-8"))
    media = tuple(DemoMedia(**entry) for entry in listed["media"])
    return media, tuple(DemoSubtitle(**entry) for entry in listed["subtitles"])


# The media files and the subtitles of the demo library.
DEMO_MEDIA, DEMO_SUBTITLES = _library()


def library(root: Path) -> Path:
    """Return the demo library's folder inside a root."""
    return root / LIBRARY


def _create(root: Path, relative: str, size_bytes: int) -> None:
    path = library(root).joinpath(*relative.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as created:
        created.truncate(size_bytes)
    os.utime(path, ns=(FIXED_MTIME_NS, FIXED_MTIME_NS))


def build_library(root: Path) -> None:
    """Create the demo library under the root: sparse files of the demo sizes, with the tests' fixed mtime."""
    for media in DEMO_MEDIA:
        _create(root, media.path, media.megabytes * MEGABYTE)
    for subtitle in DEMO_SUBTITLES:
        _create(root, subtitle.path, subtitle.size_bytes)


def _probe(media: DemoMedia) -> ProbeResult:
    duration_s = media.minutes * MINUTE
    if media.name == DOCUMENTARY:
        return FILM_PROBE.model_copy(update={"duration_s": duration_s})
    codec = "aac" if media.video else "mp3"
    track = AudioTrack(index=0, codec=codec, language=None, title=None, default=True, channels=2)
    return ProbeResult(
        duration_s=duration_s, start_s=0, has_video=media.video, audio_tracks=(track,), subtitle_streams=()
    )


def demo_ports(root: Path) -> Ports:
    """Return the seeded test ports with fake media tools that know every demo file (the base of the demo's leg)."""
    tools = FakeMediaTools(probes={media.name: _probe(media) for media in DEMO_MEDIA})
    return seeded_ports(root, media=tools, local_zone=LOCAL_ZONE)


def _outcome(name: str, language: str) -> ResultStatus:
    if name == FAILING and language == "hu":
        return "failed"
    if name == SPEECHLESS and language == "en":
        return "no_speech"
    return "ok"


def _checks(name: str, language: str) -> TranscriptChecks | None:
    """Return what the worker reports on a demo transcript: the birthday party's singing repeats 'la'."""
    if name != SINGING or language != "en":
        return None
    sung = RepeatFinding(
        kind="words", text="la", words=1, count=SUNG_REPEATS, segment_index=SUNG_SEGMENT, start_s=SUNG_AT_S
    )
    return TranscriptChecks(repeats=(sung,), total=1, compression_ratio=SUNG_RATIO)


def worker_jobs(batch: BatchDetail) -> tuple[DemoJob, ...]:
    """Return the batch's transcriptions in the worker's order (by language), each with its demo outcome."""
    seconds = {media.name: media.minutes * MINUTE for media in DEMO_MEDIA}
    jobs = [
        DemoJob(_simulated(source.item_id, source.name, job.language), seconds[source.name])
        for source in batch.items
        for job in source.jobs
        if job.kind == "transcribe"
    ]
    return tuple(sorted(jobs, key=lambda demo_job: DEMO_LANGUAGES.index(demo_job.job.language)))


def _simulated(item_id: str, name: str, language: str) -> SimulatedJob:
    return SimulatedJob(item_id, language, _outcome(name, language), checks=_checks(name, language))


def _write_results(cloud: Cloud, store: R2ObjectStore, run_id: str, batch_id: str, jobs: tuple[DemoJob, ...]) -> None:
    """The worker transcribes the jobs one after the other at its pace, writing each result; the clock follows."""
    for done in jobs:
        spent = timedelta(seconds=done.audio_s * WORKER_PACE)
        cloud.clock.advance(spent)
        write_job_result(store, batch_id, done.job, run_id, cloud.clock.now(), audio_s=done.audio_s, spent=spent)


def worker_transcribing(cloud: Cloud, store: R2ObjectStore, run_id: str, batch: BatchDetail) -> None:
    """The worker loaded its model, finished some transcriptions at its pace and works on the next one.

    The clock moves to that moment; the heartbeat names the transcription in progress.
    """
    jobs = worker_jobs(batch)
    batch_id = batch.summary.batch_id
    cloud.clock.advance(WORKER_STARTUP)
    _write_results(cloud, store, run_id, batch_id, jobs[:DONE_WHEN_PICTURED])
    cloud.clock.advance(IN_PROGRESS)
    current = jobs[DONE_WHEN_PICTURED].job
    working_on = JobRef(batch_id=batch_id, item_id=current.item_id, language=current.language)
    write_status(
        store,
        run_id,
        "transcribing",
        cloud.clock.now(),
        current=working_on,
        done_jobs=DONE_WHEN_PICTURED,
        total_jobs=len(jobs),
    )


def worker_finished(cloud: Cloud, store: R2ObjectStore, run_id: str, batch: BatchDetail) -> None:
    """The worker transcribes the rest at its pace, writes `_done.json` and its final heartbeat, and ends its pod."""
    jobs = worker_jobs(batch)
    _write_results(cloud, store, run_id, batch.summary.batch_id, jobs[DONE_WHEN_PICTURED:])
    end_run(cloud, store, run_id, batch.summary.batch_id, job_counts(demo_job.job for demo_job in jobs))
