"""The start dialog's GPUs and cost question, and a run's GPUs on the Cloud page (plans/secure-gpus.md §7, part A4).

The page runs over the Cloud area's view-models and the fake Runpod API (its catalog at the
prices of 2026-11-30); where the order of answers matters, a manual executor holds them. The
run panel's and the history's GPU lines are checked on stored runs with the GPU fields set.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QMessageBox, QPushButton
from pytestqt.qtbot import QtBot

from support.cloud import CloudArea, CloudWorld, ManualExecutor, cloud_area, cloud_world
from support.launch import A4000, A4500, A5000, ORDERED, RTX3090
from support.runpod_api import FAKE_GPU_PRICES
from transcribe_ui.api.classes import ErrorBody, ErrorResponse, Request
from transcribe_ui.api.constants import ERROR_CANCELLED
from transcribe_ui.gui.cloud.constants import HISTORY_ACTION_COLUMN
from transcribe_ui.gui.cloud.display import run_view
from transcribe_ui.gui.cloud.gpu_display import gpu_notes, wait_hours
from transcribe_ui.gui.cloud.start_options import GpuSection
from transcribe_ui.gui.cloud.start_view import StartDialog
from transcribe_ui.gui.cloud.view import CloudPage, PageCallbacks
from transcribe_ui.runs.classes import LaunchPlan, LaunchWorkerRequest, PlanLaunchRequest, WaitBounds
from transcribe_ui.runs.responses import FailedGpu, GetRecentGpusResponse, RunProgress

PLAN = "plan_launch"
LAUNCH = "launch_worker"
RECENT = "get_recent_gpus"
# The lines below the grid for an `article` and a `derived` speed.
ARTICLE_LINE = "* Speed from Runpod's measurements, not yet measured by this app."
DERIVED_LINE = "(rough) Speed estimated from similar GPUs, a rough estimate; it decides this GPU's place in the order."
# A failed GPU's display name.
PRO4500_NAME = "RTX PRO 4500"
# Seconds in an hour, and a wait of an hour and a half.
HOUR_S = 3600
HOUR_AND_HALF_S = 5400
# A wait the spin box is set to, in hours.
THREE_HOURS = 3


@pytest.fixture
def world(tmp_path: Path) -> Iterator[CloudWorld]:
    """Return a launch leg: the cloud set up, the published batch and another computer's job waiting."""
    with cloud_world(tmp_path) as created:
        yield created


@pytest.fixture
def area(world: CloudWorld) -> CloudArea:
    """Return the Cloud area's view-models on `SyncExecutor` over the world's backend."""
    return cloud_area(world.backend)[0]


@pytest.fixture
def page(qtbot: QtBot, world: CloudWorld, area: CloudArea) -> CloudPage:
    """Return the shown Cloud page over the area."""
    callbacks = PageCallbacks(
        open_job=lambda _batch_id: None,
        open_download=lambda _batch_id: None,
        delete_unknown=lambda _batch_id: None,
        fix=lambda _fix: None,
        retry_checks=lambda: None,
        open_machines=lambda: None,
    )
    created = CloudPage(area.models, callbacks, world.now)
    qtbot.addWidget(created)
    created.show()
    qtbot.waitExposed(created)
    return created


@pytest.fixture
def dialog(qtbot: QtBot, page: CloudPage) -> Iterator[StartDialog]:
    """Return the start dialog, opened and planned."""
    page.open_start()
    shown = page.start_dialog
    qtbot.waitExposed(shown)
    yield shown
    shown.reject()


def _sent(area: CloudArea, action: str) -> list[Request]:
    return [request for request in area.runner.requests if request.action == action]


def _last_launch(area: CloudArea) -> LaunchWorkerRequest:
    launched = _sent(area, LAUNCH)[-1]
    assert isinstance(launched, LaunchWorkerRequest)
    return launched


def _plan(area: CloudArea) -> LaunchPlan:
    plan = area.models.start.form.plan
    assert plan is not None
    return plan


def _gpus(dialog: StartDialog) -> GpuSection:
    return dialog.options.gpus


def test_the_rows_follow_the_plan(dialog: StartDialog, area: CloudArea) -> None:
    """One row per GPU in the plan's order; the cheapest is checked and cannot be unchecked."""
    boxes = _gpus(dialog).boxes
    assert tuple(boxes) == tuple(option.gpu_type_id for option in _plan(area).gpu_options) == ORDERED
    states = {gpu: (box.isChecked(), box.isEnabled()) for gpu, box in boxes.items()}
    assert states == {gpu: (gpu == A4500, gpu != A4500) for gpu in ORDERED}
    assert (boxes[A4500].toolTip(), boxes[A5000].accessibleName()) == ("The cheapest GPU is always used.", "RTX A5000")


def test_a_row_s_figures_and_marks(dialog: StartDialog) -> None:
    """A row's memory, price, cost of 100 h of audio with its speed's mark, and the jobs' cost; a line per mark."""
    section = _gpus(dialog)
    figures = {gpu: tuple(label.text() for label in section.figures[gpu]) for gpu in (A4500, A5000, A4000)}
    assert (figures[A5000][:2], figures[A5000][3].startswith("These jobs: ")) == (("24 GB", "0.27 USD/h"), True)
    # A5000 measured: no mark; A4000 from the article of Runpod: "*"; A4500 derived: "(rough)".
    costs = [figures[gpu][2] for gpu in (A5000, A4000, A4500)]
    assert [cost.startswith("100 h of audio ≈ ") for cost in costs] == [True, True, True]
    assert [costs[0].endswith(" USD"), costs[1].endswith(" USD*"), costs[2].endswith(" USD (rough)")] == [
        True,
        True,
        True,
    ]
    assert section.notes.text().split("\n")[:2] == [ARTICLE_LINE, DERIVED_LINE]


def test_a_mark_s_line_shows_only_with_its_mark(area: CloudArea) -> None:
    """Without an `article` or a `derived` speed, no line explains a mark; the two lines on the order stay."""
    area.models.start.show_dialog()
    plan = _plan(area)
    measured = tuple(option.model_copy(update={"speed_source": "measured"}) for option in plan.gpu_options)
    lines = gpu_notes(plan.model_copy(update={"gpu_options": measured}))
    assert (len(lines), ARTICLE_LINE in lines, DERIVED_LINE in lines) == (2, False, False)
    assert len(gpu_notes(plan)) == len(lines) + 2


def test_a_box_plans_again_and_start_sends_the_gpus(dialog: StartDialog, area: CloudArea) -> None:
    """Checking a box plans with the new set; Start sends it with `remember` and the plan's fingerprint."""
    plans = len(_sent(area, PLAN))
    box = _gpus(dialog).boxes[A5000]
    box.click()
    planned = _sent(area, PLAN)[-1]
    assert isinstance(planned, PlanLaunchRequest)
    assert (len(_sent(area, PLAN)), planned.gpu_types, box.isChecked()) == (plans + 1, (A4500, A5000), True)
    fingerprint = _plan(area).fingerprint
    dialog.start_button.click()
    launched = _last_launch(area)
    assert (launched.gpu_types, launched.remember, launched.confirm_fingerprint) == ((A4500, A5000), True, fingerprint)
    assert area.models.start.phase == "launched"


def test_the_wait_is_whole_hours(dialog: StartDialog, area: CloudArea) -> None:
    """The wait is a spin box of whole hours within the backend's bounds (1 to 24), one hour first; Start sends seconds."""
    spin = dialog.options.wait
    assert (spin.minimum(), spin.maximum(), spin.value(), spin.suffix()) == (1, 24, 1, " h")
    spin.setValue(THREE_HOURS)
    dialog.start_button.click()
    assert _last_launch(area).wait_s == THREE_HOURS * HOUR_S
    # Bounds that are not whole hours: the whole hours within them.
    odd = WaitBounds(default_s=HOUR_AND_HALF_S, min_s=HOUR_AND_HALF_S, max_s=THREE_HOURS * HOUR_S - 1)
    assert wait_hours(odd) == (2, 2)


def _question(qtbot: QtBot, dialog: StartDialog) -> QMessageBox:
    qtbot.waitUntil(lambda: dialog.cost_question is not None)
    box = dialog.cost_question
    assert isinstance(box, QMessageBox)
    return box


def _press(box: QMessageBox, text: str) -> None:
    found = [button for button in box.buttons() if button.text() == text]
    assert len(found) == 1, [button.text() for button in box.buttons()]
    button = found[0]
    assert isinstance(button, QPushButton)
    button.click()
    QApplication.processEvents()


def test_the_cost_question(qtbot: QtBot, dialog: StartDialog, area: CloudArea) -> None:
    """A GPU above the cost line asks first: Back starts nothing; Start anyway sends `confirm_gpu_cost`."""
    _gpus(dialog).boxes[RTX3090].click()
    dialog.start_button.click()
    box = _question(qtbot, dialog)
    assert ("RTX 3090" in box.text(), box.text().endswith("Start anyway?")) == (True, True)
    _press(box, "Back")
    launches = len(_sent(area, LAUNCH))
    shown = (dialog.isVisible(), area.models.start.phase, dialog.cost_question, _last_launch(area).confirm_gpu_cost)
    assert shown == (True, "ready", None, None)
    dialog.start_button.click()
    _press(_question(qtbot, dialog), "Start anyway")
    launched = _last_launch(area)
    assert (len(_sent(area, LAUNCH)), launched.confirm_gpu_cost) == (launches + 2, _plan(area).fingerprint)
    assert (launched.gpu_types, area.models.start.phase) == ((A4500, RTX3090), "launched")


def test_a_reordered_plan_shows_the_new_rows(world: CloudWorld, dialog: StartDialog, area: CloudArea) -> None:
    """A price change that reorders the GPUs: Start shows the new order and says that the GPUs changed.

    At 0.24 USD per hour the RTX A5000 is the cheapest per 100 h of audio, the RTX A4500 within 30% of it.
    """
    world.cloud.settings.gpu_prices = {**FAKE_GPU_PRICES, A5000: 0.24}
    dialog.start_button.click()
    assert (area.models.start.phase, dialog.changed_notice.isVisible()) == ("ready", True)
    assert dialog.changed_notice.text().startswith("The work or the GPUs changed since you saw it.")
    boxes = _gpus(dialog).boxes
    assert tuple(boxes)[:2] == (A5000, A4500)
    assert [(box.isChecked(), box.isEnabled()) for box in (boxes[A5000], boxes[A4500])] == [(True, False), (True, True)]
    dialog.start_button.click()
    assert (_last_launch(area).gpu_types, area.models.start.phase) == ((A5000, A4500), "launched")


def _manual_dialog(qtbot: QtBot, world: CloudWorld) -> tuple[StartDialog, CloudArea, ManualExecutor]:
    created, manual = cloud_area(world.backend, manual=True)
    assert manual is not None
    shown = StartDialog(created.models.start, lambda _batch_id: None, lambda _fix: None)
    qtbot.addWidget(shown)
    created.models.start.show_dialog()
    return shown, created, manual


def test_the_boxes_are_disabled_while_launching(qtbot: QtBot, world: CloudWorld) -> None:
    """While Start is sent, no box, no wait and no test mode can change."""
    shown, created, manual = _manual_dialog(qtbot, world)
    manual.answer(RECENT)
    manual.answer(PLAN)
    boxes = _gpus(shown).boxes
    assert {gpu for gpu, box in boxes.items() if box.isEnabled()} == set(ORDERED) - {A4500}
    created.models.start.start()
    enabled = {gpu for gpu, box in boxes.items() if box.isEnabled()}
    assert (enabled, shown.options.wait.isEnabled(), shown.options.test_mode.isEnabled()) == (set(), False, False)
    manual.answer_all()


def test_the_dialog_opens_with_the_remembered_gpus(qtbot: QtBot, world: CloudWorld) -> None:
    """The GPUs of the last start plan first; a failed read plans with the cheapest only."""
    shown, created, manual = _manual_dialog(qtbot, world)
    manual.answer(RECENT, GetRecentGpusResponse(gpu_types=(A4500, RTX3090)))
    planned = manual.pending(PLAN)[0].request
    assert isinstance(planned, PlanLaunchRequest)
    assert planned.gpu_types == (A4500, RTX3090)
    manual.answer(PLAN)
    assert [gpu for gpu, box in _gpus(shown).boxes.items() if box.isChecked()] == [A4500, RTX3090]
    created.models.start.show_dialog()
    failed = ErrorResponse(action=RECENT, error=ErrorBody(code="internal_error", message="Unreadable."))
    manual.answer(RECENT, failed)
    planned = manual.pending(PLAN)[0].request
    assert isinstance(planned, PlanLaunchRequest)
    assert planned.gpu_types == ()
    manual.answer_all()


def _stored(area: CloudArea, **fields: object) -> RunProgress:
    """Start a run, then return it as listed with `fields` set."""
    start = area.models.start
    start.show_dialog()
    start.start()
    current = area.models.runs.current
    assert current is not None
    return current.model_copy(update=fields)


def _show_runs(area: CloudArea, *runs: RunProgress) -> None:
    area.models.runs.runs = runs
    area.models.runs.changed()


def test_the_run_panel_shows_the_gpus(page: CloudPage, area: CloudArea) -> None:
    """The panel shows the machine's GPU and price, the wait on several GPU types, and each GPU that failed."""
    failed = (FailedGpu(gpu_name=PRO4500_NAME, reason="self_test"), FailedGpu(gpu_name=None, reason="engine_start"))
    waiting_fields = {"stage": "waiting", "queued_gpu_names": ("RTX A4500", "RTX A5000"), "gpu_name": None}
    waiting = _stored(area, failed_gpus=failed, **waiting_fields)
    _show_runs(area, waiting)
    labels = page.run_panel.fields.labels
    lines = "RTX PRO 4500 failed its GPU self-test.\nAn unknown GPU could not start the transcription engine."
    queued = "Waiting for a machine: queued on 2 GPU types (RTX A4500, RTX A5000)"
    assert (labels["stage"].text(), labels["failed_gpus"].text(), labels["gpu"].text()) == (queued, lines, "")
    running = waiting.model_copy(update={"stage": "transcribing", "gpu_name": "RTX A5000", "price_per_hour_usd": 0.27})
    _show_runs(area, running)
    assert (labels["gpu"].text(), labels["stage"].text()) == ("RTX A5000, 0.27 USD per hour", "Transcribing")
    assert run_view(running.model_copy(update={"price_per_hour_usd": None})).gpu == "RTX A5000"


def test_the_gpu_report_button(
    page: CloudPage, area: CloudArea, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run with a kept GPU report has the button (its column shows without a worker log); it opens the report."""
    opened: list[Path] = []
    monkeypatch.setattr("transcribe_ui.gui.cloud.sections.open_file", opened.append)
    report = tmp_path / "gpu-report-run-pod.txt"
    log = tmp_path / "worker-run.log"
    failed = (FailedGpu(gpu_name=PRO4500_NAME, reason="self_test"),)
    run = _stored(area, gpu_reports=(str(report),), failed_gpus=failed)
    table = page.history.table
    _show_runs(area, run.model_copy(update={"gpu_reports": ()}))
    assert table.isColumnHidden(HISTORY_ACTION_COLUMN)
    _show_runs(area, run)
    assert (table.isColumnHidden(HISTORY_ACTION_COLUMN), _buttons(page, 0)) == (False, ["GPU report"])
    outcome = page.history.rows[0].end_reason
    assert outcome.endswith("RTX PRO 4500 failed its GPU self-test.")
    _button(page, 0, "GPU report").click()
    both = run.model_copy(update={"worker_log": str(log)})
    _show_runs(area, both, run.model_copy(update={"gpu_reports": (), "failed_gpus": ()}))
    assert [_buttons(page, 0), _buttons(page, 1)] == [["Worker log", "GPU report"], []]
    _button(page, 0, "Worker log").click()
    assert opened == [report, log]


def _buttons(page: CloudPage, row: int) -> list[str]:
    cell = page.history.table.cellWidget(row, HISTORY_ACTION_COLUMN)
    if cell is None:
        return []
    return [button.text() for button in cell.findChildren(QPushButton)]


def _button(page: CloudPage, row: int, text: str) -> QPushButton:
    cell = page.history.table.cellWidget(row, HISTORY_ACTION_COLUMN)
    assert cell is not None
    found = [button for button in cell.findChildren(QPushButton) if button.text() == text]
    assert len(found) == 1
    return found[0]


def _boxes(dialog: StartDialog) -> dict[str, QCheckBox]:
    return dialog.options.gpus.boxes


def _checked(dialog: StartDialog) -> list[str]:
    return [gpu for gpu, box in _boxes(dialog).items() if box.isChecked()]


def _enabled(dialog: StartDialog) -> set[str]:
    return {gpu for gpu, box in _boxes(dialog).items() if box.isEnabled()}


def _planned_manually(qtbot: QtBot, world: CloudWorld) -> tuple[StartDialog, CloudArea, ManualExecutor]:
    planned = _manual_dialog(qtbot, world)
    manual = planned[2]
    manual.answer(RECENT)
    manual.answer(PLAN)
    return planned


def test_a_click_stays_while_its_plan_is_on_its_way(qtbot: QtBot, world: CloudWorld) -> None:
    """A ticked box stays ticked before its plan answers, and after."""
    shown, _created, manual = _planned_manually(qtbot, world)
    _boxes(shown)[A5000].click()
    assert (_checked(shown), len(manual.pending(PLAN))) == ([A4500, A5000], 1)
    manual.answer_all()
    assert _checked(shown) == [A4500, A5000]


def test_the_last_click_s_plan_is_shown(qtbot: QtBot, world: CloudWorld) -> None:
    """Two quick clicks: the first plan, answered late, is dropped; the second is shown (latest wins)."""
    shown, cloud, manual = _planned_manually(qtbot, world)
    boxes = _boxes(shown)
    boxes[A5000].click()
    boxes[A4000].click()
    asked = [held.request.model_dump().get("gpu_types") for held in manual.pending(PLAN)]
    assert asked == [(A4500, A5000), (A4500, A5000, A4000)]
    manual.answer(PLAN)
    form = cloud.models.start.form
    assert (_checked(shown), form.gpu_types) == ([A4500, A5000, A4000], (A4500, A5000, A4000))
    manual.answer(PLAN)
    plan = form.plan
    assert plan is not None
    assert tuple(option.gpu_type_id for option in plan.gpu_options if option.checked) == (A4500, A5000, A4000)


def test_no_start_after_a_failed_plan(qtbot: QtBot, world: CloudWorld) -> None:
    """A plan of a new GPU set that failed leaves the old plan shown: Start waits for Retry's plan."""
    shown, cloud, manual = _planned_manually(qtbot, world)
    start = cloud.models.start
    assert start.can_start
    _boxes(shown)[A5000].click()
    manual.answer(PLAN, ErrorResponse(action=PLAN, error=ErrorBody(code="cloud_unreachable", message="Down.")))
    assert (start.can_start, shown.start_button.isEnabled()) == (False, False)
    start.retry()
    manual.answer(PLAN)
    assert (start.can_start, shown.start_button.isEnabled()) == (True, True)


@pytest.mark.parametrize("answer", ["error", "cancelled", "changed"])
def test_the_boxes_come_back_after_no_start(qtbot: QtBot, world: CloudWorld, answer: str) -> None:
    """After a launch error, a cancelled launch or a changed plan, the boxes and the wait can change again."""
    shown, cloud, manual = _planned_manually(qtbot, world)
    cloud.models.start.start()
    assert _enabled(shown) == set()
    required = A4500
    if answer == "changed":
        world.cloud.settings.gpu_prices = {**FAKE_GPU_PRICES, A5000: 0.24}
        required = A5000
        manual.answer(LAUNCH)
    else:
        code = ERROR_CANCELLED if answer == "cancelled" else "cloud_unreachable"
        manual.answer(LAUNCH, ErrorResponse(action=LAUNCH, error=ErrorBody(code=code, message="No.")))
    phase = cloud.models.start.phase
    assert (phase, _enabled(shown), shown.options.wait.isEnabled()) == ("ready", set(ORDERED) - {required}, True)
    manual.answer_all()


def _asked(qtbot: QtBot, dialog: StartDialog) -> QMessageBox:
    """Tick the RTX 3090 (above the cost line), press Start; return the cost question."""
    _boxes(dialog)[RTX3090].click()
    dialog.start_button.click()
    return _question(qtbot, dialog)


def test_escape_or_closing_the_dialog_starts_nothing(qtbot: QtBot, dialog: StartDialog, area: CloudArea) -> None:
    """Escape answers Back and keeps the dialog; closing the dialog with the question open starts nothing."""
    QTest.keyClick(_asked(qtbot, dialog), Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: dialog.cost_question is None)
    launches = len(_sent(area, LAUNCH))
    form = area.models.start.form
    assert (dialog.isVisible(), area.models.start.phase, form.cost_question) == (True, "ready", None)
    dialog.start_button.click()
    _question(qtbot, dialog)
    dialog.reject()
    QApplication.processEvents()
    closed = (len(_sent(area, LAUNCH)), area.models.start.phase, dialog.cost_question, form.cost_question)
    assert closed == (launches + 1, "closed", None, None)


def test_a_new_plan_closes_the_question(qtbot: QtBot, dialog: StartDialog, area: CloudArea) -> None:
    """A plan made while the question is open (a job deleted elsewhere) closes it; nothing is started."""
    _asked(qtbot, dialog)
    launches = len(_sent(area, LAUNCH))
    area.models.start.plan_again()
    QApplication.processEvents()
    shown = (dialog.cost_question, area.models.start.form.cost_question, len(_sent(area, LAUNCH)))
    assert shown == (None, None, launches)
    assert area.models.start.phase == "ready"
