"""Windows' long paths: the placement limits follow the long-path state; `enable_long_paths` (architecture §3.5).

The legs plan for a Windows target (`windows_rules`) with a fake long-path switch, so the Windows
rules run on any OS and no test ever reaches the real administrator prompt.
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from support.batches import build_batch_tree
from support.download import PLAN_DOWNLOAD, placement, request, seed_download_batch
from support.download_gui import FakeChooser, download_area
from support.fakes import FakeLongPaths, seeded_ports
from support.parity import Leg, run_one
from transcribe_ui.api.ports import Ports
from transcribe_ui.discovery.rules import windows_rules
from transcribe_ui.gui.download.job_view import DownloadView
from transcribe_ui.long_paths.classes import LongPathState
from transcribe_ui.long_paths.ports import Elevation
from transcribe_ui.placement.classes import PlacementPlan
from transcribe_ui.placement.constants import WINDOWS_MAX_PATH_LENGTH
from transcribe_ui.placement.probe import OsPlacementProbe, TargetKind

# A folder name of 100 characters.
LONG_FOLDER = "a" * 100
# A Windows output folder of three such folders: every target below it is over 300 characters.
LONG_OUTPUT = f"C:\\{LONG_FOLDER}\\{LONG_FOLDER}\\{LONG_FOLDER}"
# Jobs of the seeded batch (one target each).
JOBS = 4
# The request that switches long paths on.
ENABLE = json.dumps({"action": "enable_long_paths"})
# Exit code of a request that failed (not invalid input).
EXIT_ERROR = 1
# The state of a switch that is off.
OFF: LongPathState = "disabled"
# A note of the page once long paths are on.
RESTART_NOTE = "Restart the app"


def _nothing_there(_probe: OsPlacementProbe, _path: str) -> TargetKind:
    """Answer the probe's `target_kind`: every target of these tests is below the long output folder."""
    return "missing"


@pytest.fixture(autouse=True)
def nothing_at_long_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    """The file system has nothing at the targets: every one is below the long output folder.

    It exists on no test machine, and on POSIX the whole Windows path is one name too long to ask
    for (`ENAMETOOLONG`, which the probe reports as unreadable).
    """
    monkeypatch.setattr(OsPlacementProbe, "target_kind", _nothing_there)


@dataclass
class WindowsLegs:
    """Ports factory of a leg: Windows' name rules, a fake switch of its own, the transcribed batch seeded."""

    # The switch every leg starts with.
    switch: FakeLongPaths
    # Whether each leg gets a copy of it (the two legs of a parity run), or it itself (one leg).
    copied: bool = True
    # The legs' switches, in the order of the legs.
    switches: list[FakeLongPaths] = field(default_factory=list)

    def __call__(self, root: Path) -> Ports:
        """Return the ports of one leg."""
        self.switches.append(replace(self.switch) if self.copied else self.switch)
        ports = seeded_ports(root, long_paths=self.switches[-1])
        ports = replace(ports, path_rules=windows_rules())
        seed_download_batch(ports.state, root, "transcribed")
        return ports


def _plan(tmp_path: Path, state: LongPathState) -> PlacementPlan:
    """Return the mirror plan into the long output folder (both legs agree)."""
    template = request(PLAN_DOWNLOAD, placement=placement("mirror", output_folder=LONG_OUTPUT))
    exchange = run_one(tmp_path, template, prepare=build_batch_tree, ports=WindowsLegs(FakeLongPaths(state)))
    assert exchange.exit_code == 0
    return PlacementPlan.model_validate(json.loads(exchange.response)["plan"])


def test_long_target_fits_with_long_paths(tmp_path: Path) -> None:
    """A process that can use long paths plans targets over 300 characters without an error."""
    plan = _plan(tmp_path, "enabled")
    assert not plan.errors
    assert all(len(entry.target_path or "") > WINDOWS_MAX_PATH_LENGTH for entry in plan.entries)


@pytest.mark.parametrize(
    ("state", "hint"),
    [
        (OFF, "send the enable_long_paths request"),
        ("needs_restart", "restart the app to use them"),
        ("not_applicable", "longer than Windows allows"),
    ],
)
def test_long_target_refused_with_state(tmp_path: Path, state: LongPathState, hint: str) -> None:
    """Otherwise each long target is `path_too_long`, with the state and, in the CLI's message, what lifts it."""
    errors = _plan(tmp_path, state).errors
    assert len(errors) == JOBS
    assert {(error.code, error.details["long_paths"]) for error in errors} == {("path_too_long", state)}
    assert all(hint in error.message for error in errors)


def _enable(tmp_path: Path, switch: FakeLongPaths) -> tuple[dict[str, object], int, list[FakeLongPaths]]:
    """Send `enable_long_paths` through both legs, each with a copy of `switch`; return the answer and the switches."""
    legs = WindowsLegs(switch)
    exchange = run_one(tmp_path, ENABLE, prepare=build_batch_tree, ports=legs)
    response: dict[str, object] = json.loads(exchange.response)
    return response, exchange.exit_code, legs.switches


def test_enable_switches_long_paths_on(tmp_path: Path) -> None:
    """Off: the elevated switch is set; the app uses it after a restart."""
    response, code, switches = _enable(tmp_path, FakeLongPaths(OFF))
    assert (response["state"], response["changed"], code) == ("needs_restart", True, 0)
    assert [switch.enabled_calls for switch in switches] == [1, 1]


@pytest.mark.parametrize("state", ["enabled", "needs_restart", "not_applicable"])
def test_enable_changes_nothing_unless_off(tmp_path: Path, state: LongPathState) -> None:
    """On already, or not Windows: no administrator prompt, the state as it is."""
    response, code, switches = _enable(tmp_path, FakeLongPaths(state))
    assert (response["state"], response["changed"], code) == (state, False, 0)
    assert [switch.enabled_calls for switch in switches] == [0, 0]


@pytest.mark.parametrize(
    ("switch", "code", "details"),
    [
        (FakeLongPaths(OFF, Elevation("declined")), "long_paths_declined", {}),
        (FakeLongPaths(OFF, Elevation("failed", "exit_code_5")), "long_paths_failed", {"reason": "exit_code_5"}),
        (FakeLongPaths(OFF, takes_effect=False), "long_paths_failed", {"reason": "not_set"}),
    ],
)
def test_enable_reports_declined_or_failed(
    tmp_path: Path,
    switch: FakeLongPaths,
    code: str,
    details: dict[str, str],
) -> None:
    """A declined prompt, a failed `reg.exe` and a switch still off afterwards are errors; it stays off."""
    response, exit_code, switches = _enable(tmp_path, switch)
    error = response["error"]
    assert isinstance(error, dict)
    assert (error["code"], error["details"], exit_code) == (code, details, EXIT_ERROR)
    assert [switch.current for switch in switches] == [OFF, OFF]


@dataclass
class PageOpener:
    """Opens the seeded batch's download page, planned for the long output folder, over a fake switch."""

    qtbot: QtBot
    tmp_path: Path
    legs: list[Leg] = field(default_factory=list)

    def __call__(self, switch: FakeLongPaths) -> DownloadView:
        """Return the page over a backend whose long-path switch is `switch`."""
        root = self.tmp_path / f"leg{len(self.legs)}"
        leg = Leg.create(root, None, build_batch_tree, WindowsLegs(switch, copied=False))
        self.legs.append(leg)
        area = download_area(leg)
        area.model.on_open()
        area.model.edit(strategy="mirror", output_folder=LONG_OUTPUT)
        view = DownloadView(area.model, FakeChooser())
        self.qtbot.addWidget(view)
        view.refresh()
        return view


@pytest.fixture
def open_page(qtbot: QtBot, tmp_path: Path) -> Iterator[PageOpener]:
    """Return what opens download pages; their legs' databases are closed afterwards."""
    opener = PageOpener(qtbot, tmp_path)
    yield opener
    for leg in opener.legs:
        leg.close()


@pytest.mark.parametrize(
    ("state", "note", "button"),
    [
        (OFF, "only when long paths are enabled", True),
        ("needs_restart", RESTART_NOTE, False),
        ("enabled", "", False),
    ],
)
def test_page_offers_enable_only_when_off(
    open_page: PageOpener,
    state: LongPathState,
    note: str,
    button: bool,  # noqa: FBT001 - a parametrized expectation
) -> None:
    """Next to the plan's path errors: the button while off, the restart note once on; nothing without errors."""
    view = open_page(FakeLongPaths(state))
    row = view.plan_panel.long_paths
    assert (row.isVisibleTo(view), row.enable_button.isVisibleTo(view)) == (bool(note), button)
    assert note in row.note.text()


def test_enable_button_asks_for_a_restart(open_page: PageOpener) -> None:
    """The button sends `enable_long_paths`; once on, the note asks for a restart and the button goes."""
    switch = FakeLongPaths(OFF)
    view = open_page(switch)
    row = view.plan_panel.long_paths
    row.enable_button.click()
    view.refresh()
    assert switch.enabled_calls == 1
    assert RESTART_NOTE in row.note.text()
    assert not row.enable_button.isVisibleTo(view)


def test_declined_prompt_keeps_the_button(open_page: PageOpener) -> None:
    """A declined administrator prompt is shown in the note; the button stays for another try."""
    view = open_page(FakeLongPaths(OFF, Elevation("declined")))
    row = view.plan_panel.long_paths
    row.enable_button.click()
    view.refresh()
    assert "the administrator prompt was declined" in row.note.text()
    assert row.enable_button.isVisibleTo(view)
