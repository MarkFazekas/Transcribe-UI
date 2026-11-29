"""Which jobs a final run offers to download (`batches/listing.py` `downloadable_batches`; plan m8 M8.8).

Over every seeded scenario: the offered jobs are exactly those the batch list shows with
`plan_download` and `subtitles_ready`, so jobs already downloaded, cleaned, removed from the cloud
or still waiting for results (a retry batch among them) are never offered.
"""

from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from support.actions import ADOPTED, COPIED_SOURCE, COPYING_RETRY, PAST_RETRY, REMOVED, SCENARIOS, scenario_batch_id
from support.jobs import scenario_ports
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.ports import Ports
from transcribe_ui.batches.classes import ListBatchesRequest
from transcribe_ui.batches.listing import downloadable_batches
from transcribe_ui.batches.responses import ListBatchesResponse

# The scenarios whose subtitles can be downloaded now (results in, none placed yet).
OFFERED = frozenset(
    (
        "ready",
        "transcribed_flagged",
        "transcribed_clean",
        "transcribed_audio_pending",
        COPIED_SOURCE,
        ADOPTED,
    ),
)
# Scenarios never offered: downloaded, cleaned, removed from the cloud, a retry batch without results.
NEVER = frozenset(
    (
        "downloaded_no_speech",
        "downloaded_audio_deleted",
        "downloaded_hidden",
        "cleaned",
        "cleaned_pending",
        REMOVED,
        COPYING_RETRY,
        PAST_RETRY,
    ),
)


@pytest.fixture
def ports(tmp_path: Path) -> Iterator[Ports]:
    """Return ports over a database holding every scenario's batch (closed afterwards)."""
    created = scenario_ports(tmp_path)
    with closing(created.state):
        yield created


def _offered(ports: Ports, names: frozenset[str] | None = None) -> set[str]:
    ids = {scenario_batch_id(name) for name in names or SCENARIOS}
    with ports.state.session() as session:
        return set(downloadable_batches(session, ids))


def test_the_offered_jobs_follow_the_batch_list(ports: Ports) -> None:
    """Offered: exactly the batches the list shows with `plan_download` and `subtitles_ready`."""
    listed = Backend(ports).execute(ListBatchesRequest(action="list_batches", include_hidden=True), None, None)
    assert isinstance(listed, ListBatchesResponse)
    ready = {
        summary.batch_id
        for summary in listed.batches
        if "plan_download" in summary.actions and "subtitles_ready" in summary.labels
    }
    assert _offered(ports) == ready == {scenario_batch_id(name) for name in OFFERED}


def test_finished_or_gone_jobs_are_never_offered(ports: Ports) -> None:
    """Downloaded, cleaned, removed from the cloud, or a retry batch still without results: not offered."""
    assert _offered(ports, NEVER) == set()


def test_unknown_or_no_jobs_offer_nothing(ports: Ports) -> None:
    """No batch asked for, or one this database does not know: nothing."""
    with ports.state.session() as session:
        assert (downloadable_batches(session, ()), downloadable_batches(session, ("batch_20990101_000000",))) == (
            {},
            {},
        )
