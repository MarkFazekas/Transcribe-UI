"""Display data of the Cloud page's download step: the jobs a final run offers to download (M8.8).

Qt-free. Each offered job is the backend's `RunDownload`; only its text is decided here: when
the job was made (local time), its files and its languages (named in the language of the texts),
so jobs are told apart in the menu.
"""

from dataclasses import dataclass

from transcribe_ui.gui.cloud.constants import LANGUAGE_LIST_SEPARATOR
from transcribe_ui.gui.cloud.display import local_time
from transcribe_ui.i18n.catalog import ntr
from transcribe_ui.i18n.language_names import language_name
from transcribe_ui.runs.responses import RunDownload, RunProgress


@dataclass(frozen=True)
class DownloadOffer:
    """A job whose subtitles can be downloaded now, and how the menu names it."""

    batch_id: str
    text: str


def offer_text(download: RunDownload) -> str:
    """Return a job as the download menu names it: when it was made, its files and languages."""
    text = ntr(
        "Job of {created}: {count} file ({languages})",
        "Job of {created}: {count} files ({languages})",
        download.files,
    )
    created = local_time(download.created_at)
    languages = LANGUAGE_LIST_SEPARATOR.join(language_name(code, code) for code in download.languages)
    return text.format(created=created, count=download.files, languages=languages)


def download_offers(progress: RunProgress) -> tuple[DownloadOffer, ...]:
    """Return the jobs the run offers to download (only a final run offers any)."""
    offered = progress.downloadable_batches
    return tuple(DownloadOffer(download.batch_id, offer_text(download)) for download in offered)
