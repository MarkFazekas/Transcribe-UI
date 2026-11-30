"""The job flow's state table (plan m8 §M8.14, architecture §3.1 "Job flow"): one row per phase and situation.

Qt-free. Each row takes a seeded scenario's summary as the backend lists it (`support/actions.py`;
its real stage, labels and actions), and what the window knows besides (a live run, an upload
running here), and checks the current step, the steps that can be opened, the current step's
primary (and whether it can be pressed) and Back from the current step. Next on an earlier step,
step 5's Download after the current one, and the steps of a job not created yet are checked on
their own.
"""

import json
from contextlib import closing
from dataclasses import dataclass, field
from types import MappingProxyType

import pytest

from support.actions import ADOPTED, COPYING_RETRY, PAST_RETRY, REMOVED, scenario_batch_id
from support.jobs import scenario_ports
from transcribe_ui.api.backend import Backend
from transcribe_ui.batches.responses import BatchSummary, ListBatchesResponse
from transcribe_ui.gui.steps.constants import STEPS, StepKey
from transcribe_ui.gui.steps.flow import job_flow
from transcribe_ui.gui.steps.primaries import WindowState

# Each step's number, for the readable rows below.
NUMBERS = MappingProxyType({key: index + 1 for index, key in enumerate(STEPS)})
# Every step, by number.
ALL = (1, 2, 3, 4, 5)
# The first step.
FILES: StepKey = "files"
# The last step, the download, and the key of its primary.
DOWNLOAD: StepKey = "download"


@dataclass(frozen=True)
class Row:
    """A row of the state table: the scenario, the window, and what the flow must say."""

    scenario: str
    current: int | None
    reachable: tuple[int, ...]
    # The current step's primary and whether it can be pressed (None: no primary).
    primary: tuple[str, bool] | None
    back: int | None
    window: WindowState = field(default_factory=WindowState)
    # Labels added to the scenario's summary (a situation no scenario is seeded in).
    labels: tuple[str, ...] = ()


ROWS = (
    Row("composing", 1, (1,), ("continue_review", True), None),
    Row("reviewing_open", 2, (1, 2), ("start_upload", False), 1),
    Row("reviewing_done", 2, (1, 2), ("start_upload", True), 1),
    # Files back in review during the upload: the check comes first, then the upload resumes (the
    # check's page keeps Resume disabled while a file still needs a choice).
    Row("uploading", 2, (1, 2), ("resume_upload", True), 1),
    Row("uploading_done", 3, (1, 2, 3), ("resume_upload", True), 2),
    Row("uploading_done", 3, (1, 2, 3), None, 2, WindowState(upload_running=True)),
    Row("ready", 4, ALL, ("start_transcription", True), 3),
    Row("ready", 4, ALL, ("open_run", True), 3, WindowState(run_active=True)),
    Row(
        "ready",
        4,
        ALL,
        ("start_transcription", False),
        3,
        WindowState(run_active=True),
        ("waits_for_current_run",),
    ),
    Row("transcribed_flagged", 5, ALL, (DOWNLOAD, True), 4),
    # Finished: the download page still downloads again while the subtitles are in the cloud (Q45).
    Row("downloaded_no_speech", None, ALL, (DOWNLOAD, True), 4),
    Row("downloaded_hidden", None, ALL, (DOWNLOAD, True), 4),
    Row("cleaned", None, ALL, None, 4),
    Row(COPYING_RETRY, 3, (1, 2, 3), ("resume_upload", True), 2),
    Row(PAST_RETRY, 4, (1, 2, 3, 4), ("start_transcription", True), 3),
    Row(ADOPTED, 5, (1, 4, 5), (DOWNLOAD, True), 4),
    Row(REMOVED, None, ALL, None, 4),
)


@pytest.fixture(scope="module")
def summaries(tmp_path_factory: pytest.TempPathFactory) -> dict[str, BatchSummary]:
    """Return every seeded scenario's summary as `list_batches` answers it, by batch id."""
    ports = scenario_ports(tmp_path_factory.mktemp("flow"))
    with closing(ports.state):
        response = Backend(ports).execute_json(json.dumps({"action": "list_batches", "include_hidden": True}))
    assert isinstance(response, ListBatchesResponse)
    return {summary.batch_id: summary for summary in response.batches}


def _number(key: StepKey | None) -> int | None:
    return None if key is None else NUMBERS[key]


@pytest.mark.parametrize("row", ROWS, ids=lambda row: f"{row.scenario}-{row.window}-{row.labels}")
def test_the_state_table(row: Row, summaries: dict[str, BatchSummary]) -> None:
    """The flow of each row: current step, the steps that can be opened, the primary and Back."""
    summary = summaries[scenario_batch_id(row.scenario)]
    if row.labels:
        summary = summary.model_copy(update={"labels": (*summary.labels, *row.labels)})
    flow = job_flow(summary, row.window)
    reachable = tuple(step.number for step in flow.steps if step.reachable)
    assert (_number(flow.current), reachable, _number(flow.back(flow.landing))) == (
        row.current,
        row.reachable,
        row.back,
    )
    assert all(step.hint for step in flow.steps if not step.reachable), "a step that cannot be opened says why"
    primary = flow.primary(flow.landing)
    shown = None if primary is None else (primary.key, primary.enabled)
    assert shown == row.primary
    # A disabled primary says what it waits for.
    assert primary is None or primary.enabled or primary.hint


def test_next_before_the_current_step_download_after(summaries: dict[str, BatchSummary]) -> None:
    """Before the current step the primary is Next (to the next step that can be opened); after it, only step 5's Download.

    The download page downloads the subtitles so far of a job still at its transcription (Q45).
    """
    flow = job_flow(summaries[scenario_batch_id("ready")])
    primary = flow.primary(FILES)
    download = flow.primary(DOWNLOAD)
    keys = (None if primary is None else primary.key, None if download is None else download.key)
    assert (keys, flow.forward(FILES)) == (("next", DOWNLOAD), "check")
    adopted = job_flow(summaries[scenario_batch_id(ADOPTED)])
    # Steps 2 and 3 happened on another computer: Next and Back skip them.
    assert (adopted.forward(FILES), adopted.back("transcription")) == ("transcription", FILES)


def test_a_job_not_created_yet_has_only_its_files() -> None:
    """New job: step 1 current, nothing else can be opened, no primary of the flow."""
    flow = job_flow(None)
    assert (flow.current, flow.landing) == (FILES, FILES)
    assert [step.reachable for step in flow.steps] == [True, False, False, False, False]
    assert flow.primary(FILES) is None
    assert flow.back(FILES) is None
