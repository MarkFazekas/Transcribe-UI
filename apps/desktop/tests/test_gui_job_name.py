"""The job page's name field with Rename (plan m8 M8.13; architecture §3.1 "Jobs", §3.3 "Names").

The window runs offscreen over the seeded scenarios. The field shows the backend's name (the
default `YYYYMMDD_<folder>`); Rename sends `rename_batch`, and the page and the list show the new
name; an empty name gives the default back. A reload keeps a name being typed (also one typed
while another was sent), and a name the request refuses leaves Rename disabled.
"""

from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit
from pytestqt.qtbot import QtBot

from support.actions import scenario_batch_id
from support.gated import wait_for
from support.gui import window_over
from support.jobs import RecordingRunner, scenario_ports
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.ports import Ports
from transcribe_ui.gui.constants import PAGE_JOBS
from transcribe_ui.gui.jobs.header import NameLine, OnRename
from transcribe_ui.gui.jobs.view import JobsPage
from transcribe_ui.gui.shell import MainWindow
from transcribe_ui.state.constants import BATCH_NAME_LENGTH

# The job renamed (a job still being composed).
SCENARIO = "composing"
# A name the user gives.
GIVEN = "Holiday 2025"
# A name with a control character (a bell, as pasted), which the request refuses.
REFUSED = "bell\x07name"
# The date that starts the job's default name (from its id).
DEFAULT_DATE = "20261127_"
# A job id and names for the name line alone.
BATCH_ID = "batch_20261127_130000"
OLD_NAME = "20261127_Videos"
OTHER_NAME = "Lectures"
# A name of the longest length a name may have, and one of emoji (two UTF-16 units each).
LONGEST = "n" * BATCH_NAME_LENGTH
EMOJI_NAME = "\U0001f600" * BATCH_NAME_LENGTH
# Another job's id.
OTHER_ID = "batch_20261127_130000_2"


@pytest.fixture
def ports(tmp_path: Path) -> Iterator[Ports]:
    """Return ports over a database holding every scenario's batch (closed afterwards)."""
    created = scenario_ports(tmp_path)
    with closing(created.state):
        yield created


@pytest.fixture
def runner(ports: Ports) -> RecordingRunner:
    """Return the seeded backend, recording the requests it gets."""
    return RecordingRunner(Backend(ports))


@pytest.fixture
def window(qtbot: QtBot, runner: RecordingRunner, tmp_path: Path) -> Iterator[MainWindow]:
    """Return the window over the recording backend, its start-up steps run; drained afterwards."""
    created = window_over(qtbot, runner, tmp_path)
    created.context.hooks.run()
    yield created
    wait_for(qtbot, lambda: not created.busy())


def _renames(runner: RecordingRunner) -> int:
    return sum(request.action == "rename_batch" for request in runner.requests)


def _opened(qtbot: QtBot, window: MainWindow) -> JobsPage:
    jobs = window.pages.page(PAGE_JOBS)
    assert isinstance(jobs, JobsPage)
    window.context.signals.open_job.emit(scenario_batch_id(SCENARIO))
    wait_for(qtbot, lambda: jobs.page_view.model.header is not None)
    return jobs


def _type(field: QLineEdit, text: str) -> None:
    """Replace the field's text as the user does (select all, then type or delete)."""
    field.setFocus()
    field.selectAll()
    if text:
        QTest.keyClicks(field, text)
    else:
        QTest.keyClick(field, Qt.Key.Key_Delete)


def _shown_name(jobs: JobsPage) -> str:
    header = jobs.page_view.model.header
    assert header is not None
    return header.name


def _listed_name(jobs: JobsPage) -> str:
    rows = jobs.list_view.model.rows
    return next((row.name for row in rows if row.batch_id == scenario_batch_id(SCENARIO)), "")


def test_rename_and_back_to_the_default(qtbot: QtBot, window: MainWindow) -> None:
    """The field shows the default name; Rename shows the new name on the page and in the list; empty: the default."""
    jobs = _opened(qtbot, window)
    line = jobs.page_view.header.name
    default = _shown_name(jobs)
    shown = (line.field.text(), default.startswith(DEFAULT_DATE), line.rename_button.isEnabled())
    assert shown == (default, True, False)
    _type(line.field, GIVEN)
    line.rename_button.click()
    wait_for(qtbot, lambda: _shown_name(jobs) == GIVEN and _listed_name(jobs) == GIVEN)
    assert (line.field.text(), line.rename_button.isEnabled()) == (GIVEN, False)
    _type(line.field, "")
    line.rename_button.click()
    wait_for(qtbot, lambda: _shown_name(jobs) == default)
    assert line.field.text() == default


def test_a_reload_keeps_a_name_being_typed(qtbot: QtBot, window: MainWindow) -> None:
    """A reload of the job (another change) leaves the typed name and Rename as they are."""
    jobs = _opened(qtbot, window)
    line = jobs.page_view.header.name
    _type(line.field, GIVEN)
    model = jobs.page_view.model
    model.header = None
    model.reload()
    wait_for(qtbot, lambda: model.header is not None and not window.busy())
    assert (line.field.text(), line.rename_button.isEnabled()) == (GIVEN, True)


def test_a_refused_name_cannot_be_sent(qtbot: QtBot, window: MainWindow, runner: RecordingRunner) -> None:
    """A name the request refuses (a control character) leaves Rename disabled; Enter sends nothing."""
    jobs = _opened(qtbot, window)
    line = jobs.page_view.header.name
    before = _shown_name(jobs)
    # Pasted (a control character cannot be typed).
    line.field.setText(REFUSED)
    line.field.setModified(True)
    line.field.returnPressed.emit()
    wait_for(qtbot, lambda: not window.busy())
    assert (line.rename_button.isEnabled(), _renames(runner), _shown_name(jobs)) == (False, 0, before)


def test_reopening_the_job_starts_afresh(qtbot: QtBot, window: MainWindow) -> None:
    """A half-typed name is gone when the job is left and opened again: the field shows the job's name."""
    jobs = _opened(qtbot, window)
    line = jobs.page_view.header.name
    default = _shown_name(jobs)
    _type(line.field, GIVEN)
    jobs.show_list()
    _opened(qtbot, window)
    wait_for(qtbot, lambda: line.field.text() == default)
    assert line.rename_button.isEnabled() is False


def _line(qtbot: QtBot, on_rename: OnRename) -> NameLine:
    line = NameLine(on_rename)
    qtbot.addWidget(line)
    return line


def test_an_untouched_long_name_cannot_be_renamed(qtbot: QtBot) -> None:
    """A default name of the longest length shows whole, and Rename stays disabled until it is edited."""
    line = _line(qtbot, lambda *_sent: None)
    line.show_name(LONGEST, BATCH_ID)
    assert (line.field.text(), line.rename_button.isEnabled()) == (LONGEST, False)


def _sent_line(qtbot: QtBot, stored: list[Callable[[], object]]) -> NameLine:
    """Return a name line showing `OLD_NAME` on which `GIVEN` was typed and sent; `stored` gets its callback."""
    line = _line(qtbot, lambda _batch_id, _name, done: stored.append(done))
    line.show_name(OLD_NAME, BATCH_ID)
    _type(line.field, GIVEN)
    line.rename_button.click()
    return line


def test_another_jobs_answer_keeps_the_typed_name(qtbot: QtBot) -> None:
    """A's rename stored after the line moved to job B leaves what is typed for B (B's reload keeps it)."""
    stored: list[Callable[[], object]] = []
    line = _sent_line(qtbot, stored)
    line.loading(OTHER_ID)
    line.show_name(OLD_NAME, OTHER_ID)
    _type(line.field, OTHER_NAME)
    stored[0]()
    line.show_name(OLD_NAME, OTHER_ID)
    assert line.field.text() == OTHER_NAME


def test_a_name_typed_while_one_is_sent_stays(qtbot: QtBot) -> None:
    """Another name typed before the sent one is stored stays in the field (the reload keeps it), Rename on."""
    stored: list[Callable[[], object]] = []
    line = _sent_line(qtbot, stored)
    _type(line.field, OTHER_NAME)
    stored[0]()
    line.show_name(GIVEN, BATCH_ID)
    assert (line.field.text(), line.rename_button.isEnabled()) == (OTHER_NAME, True)


def test_a_failed_load_keeps_the_typed_name(qtbot: QtBot) -> None:
    """While the job's load fails again and again (no header), the name typed for it stays."""
    line = _line(qtbot, lambda *_sent: None)
    line.show_name(OLD_NAME, BATCH_ID)
    _type(line.field, GIVEN)
    line.loading(BATCH_ID)
    assert line.field.text() == GIVEN


def test_an_untouched_emoji_name_shows_whole(qtbot: QtBot) -> None:
    """A longest name of characters outside the basic plane shows whole and cannot be sent back untouched."""
    line = _line(qtbot, lambda *_sent: None)
    line.show_name(EMOJI_NAME, BATCH_ID)
    assert (line.field.text(), line.rename_button.isEnabled()) == (EMOJI_NAME, False)


def test_a_rename_not_stored_keeps_the_typed_name(qtbot: QtBot) -> None:
    """Until the backend stored the name (refused in flight, an error), a reload keeps what was typed."""
    stored: list[Callable[[], object]] = []
    line = _sent_line(qtbot, stored)
    line.show_name(OLD_NAME, BATCH_ID)
    assert (len(stored), line.field.text()) == (1, GIVEN)


def test_a_stored_rename_shows_the_stored_name(qtbot: QtBot) -> None:
    """Once the backend stored it, the reload shows the stored name (trimmed, or the default)."""
    stored: list[Callable[[], object]] = []
    line = _sent_line(qtbot, stored)
    stored[0]()
    line.show_name(OTHER_NAME, BATCH_ID)
    assert line.field.text() == OTHER_NAME
