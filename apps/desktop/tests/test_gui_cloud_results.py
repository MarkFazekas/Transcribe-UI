"""The Cloud area without a Runpod key, and the results poll (plan m6 M6.13; architecture §3.9 "Roles", "Results poll").

On the Cloud area's view-models over the launch world, driven by a manual executor and timer:
without a key the start-up still checks the runs and results (`refresh_status`) and leaves out
only the machines check; the poll runs while the last check says results are awaited, and stops
once it says they are not (a retrying error keeps the last answer); a change of jobs elsewhere
starts it again; Refresh now during a check checks once more after it (several asked for meanwhile
merge into one follow-up, which answers for the job changes made during the first check).
"""

from collections.abc import Iterator
from pathlib import Path

import pytest

from support.cloud import CloudArea, CloudWorld, ManualExecutor, ManualTimer, cloud_area, cloud_world
from transcribe_ui.api.classes import ErrorBody, ErrorResponse
from transcribe_ui.credentials.classes import CredentialsStatusResponse, CredentialStatus
from transcribe_ui.gui.cloud.poll import CloudPoll
from transcribe_ui.gui.cloud.startup import register_startup
from transcribe_ui.gui.signals import StartupHooks
from transcribe_ui.runs.responses import RefreshStatusResponse

REFRESH = "refresh_status"
LIST = "list_runs"
CREDENTIALS = "credentials_status"
# A job id `batches_changed` names.
FIRST_JOB = "batch_20260101_000001"


@pytest.fixture
def world(tmp_path: Path) -> Iterator[CloudWorld]:
    """Return a launch leg: the published batch (awaiting its results) and another computer's job."""
    with cloud_world(tmp_path) as created:
        yield created


@pytest.fixture
def manual_area(world: CloudWorld) -> tuple[CloudArea, ManualExecutor]:
    """Return the Cloud area's view-models on a manual executor."""
    area, manual = cloud_area(world.backend, manual=True)
    assert manual is not None
    return area, manual


def _credentials(*, key_set: bool) -> CredentialsStatusResponse:
    """Return a status whose Runpod key is found nowhere: whether it counts as set is the backend's `runpod_key_set`."""
    key = CredentialStatus(name="runpod_api_key", environment_variable="RUNPOD_API_KEY", source="missing")
    return CredentialsStatusResponse(keyring="available", credentials=(key,), runpod_key_set=key_set, r2_set=True)


def _refreshed(*, awaiting: bool) -> RefreshStatusResponse:
    return RefreshStatusResponse(runs=(), batches=(), awaiting_results=awaiting)


def _actions(manual: ManualExecutor) -> list[str]:
    return [held.request.action for held in manual.held]


def _rechecks(manual: ManualExecutor) -> list[bool | None]:
    """Return `recheck` of each held check of the cloud."""
    return [getattr(held.request, "recheck", None) for held in manual.held if held.request.action == REFRESH]


def test_no_key_still_checks_the_results(manual_area: tuple[CloudArea, ManualExecutor]) -> None:
    """A missing key leaves out only `reconcile_cloud`; `refresh_status` checks the results, and the poll follows them."""
    area, manual = manual_area
    hooks = StartupHooks()
    register_startup(hooks, area.models)
    done: list[bool] = []
    hooks.run(lambda: done.append(True))
    manual.answer(LIST)
    manual.answer(CREDENTIALS, _credentials(key_set=False))
    assert (area.models.key.missing, _actions(manual)) == (True, [LIST, CREDENTIALS, REFRESH])
    assert _rechecks(manual) == [True], "the start-up check looks again for jobs marked removed"
    # The world's published batch waits for its results.
    manual.answer(REFRESH)
    assert (done, area.models.poll.awaiting, area.timers.poll.active) == ([True], True, True)


def test_a_key_also_checks_the_machines(manual_area: tuple[CloudArea, ManualExecutor]) -> None:
    """With the key, the start-up checks the cloud machines before the runs and results."""
    area, manual = manual_area
    hooks = StartupHooks()
    register_startup(hooks, area.models)
    hooks.run()
    manual.answer(LIST)
    manual.answer(CREDENTIALS, _credentials(key_set=True))
    manual.answer("reconcile_cloud")
    assert (area.models.key.missing, _actions(manual)[-2:]) == (False, [LIST, REFRESH])


def test_a_check_on_show_answers_for_the_start_up(manual_area: tuple[CloudArea, ManualExecutor]) -> None:
    """The start-up waits for the key check the page's showing sent: without a key, no machines check follows."""
    models = manual_area[0].models
    manual = manual_area[1]
    hooks = StartupHooks()
    register_startup(hooks, models)
    # The Cloud page was shown before the start-up reached its key check.
    models.key.check()
    done: list[bool] = []
    hooks.run(lambda: done.append(True))
    manual.answer(LIST)
    assert _actions(manual) == [CREDENTIALS, LIST], "the check in flight answers for the start-up"
    manual.answer(CREDENTIALS, _credentials(key_set=False))
    manual.answer(REFRESH)
    sent = _actions(manual)
    assert (done, models.key.missing, sent[:3], "reconcile_cloud" in sent) == (
        [True],
        True,
        [CREDENTIALS, LIST, REFRESH],
        False,
    )


def test_no_machines_error_shows_without_a_key(manual_area: tuple[CloudArea, ManualExecutor]) -> None:
    """A machines check that failed before the key was known shows no error once the key is known missing."""
    models = manual_area[0].models
    manual = manual_area[1]
    models.machines.check()
    missing = ErrorResponse(action="reconcile_cloud", error=ErrorBody(code="credentials_missing", message="No key."))
    manual.answer("reconcile_cloud", missing)
    assert models.machines_error() is not None
    models.key.check()
    manual.answer(CREDENTIALS, _credentials(key_set=False))
    assert (models.machines_error(), models.key.missing) == (None, True)


def test_the_key_follows_the_backends_rule(manual_area: tuple[CloudArea, ManualExecutor]) -> None:
    """Whether the key counts as set is the response's `runpod_key_set` (a failed keyring counts), not the sources."""
    key = manual_area[0].models.key
    manual = manual_area[1]
    key.check()
    manual.answer(CREDENTIALS, _credentials(key_set=True))
    assert (key.present, key.missing) == (True, False)


def test_the_poll_runs_while_results_are_awaited(manual_area: tuple[CloudArea, ManualExecutor]) -> None:
    """Awaited results keep the poll going without a run; a retrying error keeps it; "not awaited" stops it."""
    area, manual = manual_area
    poll = area.models.poll
    timer = area.timers.poll
    poll.tick()
    manual.answer(REFRESH, _refreshed(awaiting=True))
    assert timer.active
    timer.fire()
    busy = ErrorResponse(action=REFRESH, error=ErrorBody(code="cloud_unreachable", message="Unreachable."))
    manual.answer(REFRESH, busy)
    assert (timer.active, poll.awaiting) == (True, True)
    timer.fire()
    manual.answer(REFRESH, _refreshed(awaiting=False))
    assert (timer.active, poll.awaiting) == (False, False)


def test_a_change_of_jobs_starts_the_poll_again(manual_area: tuple[CloudArea, ManualExecutor]) -> None:
    """`batches_changed` (an upload, an adoption) starts a stopped poll; its next check decides whether it goes on."""
    area, manual = manual_area
    timer = area.timers.poll
    area.models.poll.start((FIRST_JOB,))
    assert (timer.active, _actions(manual)) == (True, [])
    starts = timer.starts
    area.models.poll.start(())
    assert timer.starts == starts, "a running poll keeps its interval"
    timer.fire()
    manual.answer(REFRESH, _refreshed(awaiting=False))
    assert not timer.active


def test_refresh_now_during_a_check_checks_again(manual_area: tuple[CloudArea, ManualExecutor]) -> None:
    """Refresh now while a check is in flight (a job was just adopted) sends one more check once it answered."""
    area, manual = manual_area
    poll = area.models.poll
    poll.tick()
    poll.refresh_now()
    poll.refresh_now()
    assert _actions(manual) == [REFRESH]
    manual.answer(REFRESH, _refreshed(awaiting=False))
    assert [held.request.action for held in manual.pending(REFRESH)] == [REFRESH]
    manual.answer(REFRESH, _refreshed(awaiting=False))
    assert not manual.pending(REFRESH)


def _poll_parts(manual_area: tuple[CloudArea, ManualExecutor]) -> tuple[CloudPoll, ManualTimer, ManualExecutor]:
    """Return the area's poll, its timer and the executor."""
    cloud, executor = manual_area
    return cloud.models.poll, cloud.timers.poll, executor


@pytest.mark.parametrize(
    ("asked", "rechecks"),
    [((False, False), [False, False]), ((False, True), [False, True]), ((True, False), [False, True])],
    ids=["plain-plain", "plain-full", "full-plain"],
)
def test_follow_ups_asked_during_a_check_merge(
    manual_area: tuple[CloudArea, ManualExecutor],
    asked: tuple[bool, bool],
    rechecks: list[bool],
) -> None:
    """Several checks asked for while one is in flight become one follow-up: a recheck if any of them asked for one.

    A plain one is what a stopped run asks for (`refresh_now(full=False)`), a full one is Refresh now.
    """
    poll, _timer, manual = _poll_parts(manual_area)
    poll.tick()
    for full in asked:
        poll.refresh_now(full=full)
    manual.answer(REFRESH, _refreshed(awaiting=True))
    assert _rechecks(manual) == rechecks
    manual.answer(REFRESH, _refreshed(awaiting=True))
    assert not manual.pending(REFRESH)


def test_a_follow_up_answers_for_changes_meanwhile(manual_area: tuple[CloudArea, ManualExecutor]) -> None:
    """Jobs changed while a check is in flight: its answer does not stop the poll, the follow-up's answer does."""
    poll, timer, manual = _poll_parts(manual_area)
    poll.tick()
    poll.start((FIRST_JOB,))
    poll.refresh_now(full=False)
    # The first answer leaves the poll running and sends the follow-up, whose answer stops it.
    for running in (True, False):
        manual.answer(REFRESH, _refreshed(awaiting=False))
        assert (timer.active, len(manual.pending(REFRESH))) == (running, int(running))


def test_removed_jobs_are_rechecked_on_demand(manual_area: tuple[CloudArea, ManualExecutor]) -> None:
    """Refresh now (and the start-up check) look again for jobs marked removed; the timer's checks do not."""
    manual = manual_area[1]
    manual_area[0].models.poll.refresh_now()
    manual.answer(REFRESH, _refreshed(awaiting=True))
    manual_area[0].timers.poll.fire()
    assert _rechecks(manual) == [True, False]


def test_a_check_in_flight_at_start_up_rechecks_after(manual_area: tuple[CloudArea, ManualExecutor]) -> None:
    """A timer's check in flight when the start-up reaches its check: the start-up goes on, a recheck follows it."""
    area = manual_area[0]
    manual = manual_area[1]
    area.models.poll.tick()
    hooks = StartupHooks()
    register_startup(hooks, area.models)
    done: list[bool] = []
    hooks.run(lambda: done.append(True))
    manual.answer(LIST)
    manual.answer(CREDENTIALS, _credentials(key_set=False))
    assert (done, _rechecks(manual)) == ([True], [False])
    manual.answer(REFRESH, _refreshed(awaiting=False))
    assert _rechecks(manual) == [False, True]


def test_a_change_of_jobs_owes_a_check(manual_area: tuple[CloudArea, ManualExecutor]) -> None:
    """After `batches_changed` only a check's answer may stop the poll; a load of the run list does not."""
    area = manual_area[0]
    manual = manual_area[1]
    area.models.poll.start((FIRST_JOB,))
    area.models.runs.announce()
    manual.answer(LIST)
    assert area.timers.poll.active
    area.timers.poll.fire()
    manual.answer(REFRESH, _refreshed(awaiting=False))
    assert not area.timers.poll.active
