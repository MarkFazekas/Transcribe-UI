"""The job page's name field with Rename (plan m8 M8.13; architecture §3.1 "Jobs", §3.3 "Names").

The window runs offscreen over the seeded scenarios. The field shows the backend's name (the
default `YYYYMMDD_<folder>`); Rename sends `rename_batch`, and the page and the list show the new
name; an empty name gives the default back. A reload keeps a name being typed, and a name the
request refuses leaves Rename disabled.
"""

from collections.abc import Iterator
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
from support.jobs import scenario_ports
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.ports import Ports
from transcribe_ui.gui.constants import PAGE_JOBS
from transcribe_ui.gui.jobs.view import JobsPage
from transcribe_ui.gui.shell import MainWindow

# The job renamed (a job still being composed).
SCENARIO = "composing"
# A name the user gives.
GIVEN = "Holiday 2025"
# A name with a control character (a bell, as pasted), which the request refuses.
REFUSED = "bell\x07name"
# The date that starts the job's default name (from its id).
DEFAULT_DATE = "20261127_"


@pytest.fixture
def ports(tmp_path: Path) -> Iterator[Ports]:
    """Return ports over a database holding every scenario's batch (closed afterwards)."""
    created = scenario_ports(tmp_path)
    with closing(created.state):
        yield created


@pytest.fixture
def window(qtbot: QtBot, ports: Ports, tmp_path: Path) -> Iterator[MainWindow]:
    """Return the window over the seeded backend, its start-up steps run; drained afterwards."""
    created = window_over(qtbot, Backend(ports), tmp_path)
    created.context.hooks.run()
    yield created
    wait_for(qtbot, lambda: not created.busy())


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


def test_a_refused_name_cannot_be_sent(qtbot: QtBot, window: MainWindow) -> None:
    """A name the request refuses (a control character) leaves Rename disabled; Enter sends nothing."""
    jobs = _opened(qtbot, window)
    line = jobs.page_view.header.name
    # Pasted (a control character cannot be typed).
    line.field.setText(REFUSED)
    line.field.setModified(True)
    sent_before = window.busy()
    line.field.returnPressed.emit()
    assert (line.rename_button.isEnabled(), window.busy(), _shown_name(jobs)) == (False, sent_before, _shown_name(jobs))
