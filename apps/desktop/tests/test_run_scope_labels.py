"""The labels of several installations on one bucket (architecture §3.9): `waits_for_current_run`, `removed_from_cloud`.

A `ready` batch that no live run lists waits for the current run: known from the local open run,
or from another computer's lease that the last refresh read and judged as the launch does (past
its settle time, only while a live Runpod entry of its run is listed). A `ready` batch whose manifest and
`_done.json` another computer deleted is marked removed from the cloud, no longer polled, and kept
in the history.
"""

from contextlib import closing
from datetime import timedelta

import pytest

from support.batches import FIRST_BATCH_ID, SECOND_BATCH_ID
from support.buckets import create_bucket
from support.cleanup import confirmed
from support.cleanup import send as send_document
from support.credentials import TEST_BUCKET, store_request
from support.launch import launch, launch_run, ok_as, pods_of, send, set_up_cloud
from support.launch_seed import seed_audio_batch
from support.monitor import end_pod, write_status
from support.runs import JSON_TYPE, OTHER_RUN_ID, OUTAGE, RunsWorld, app_pod_name, seed_ready, set_run_status
from transcribe_contracts.layout import manifest_key, run_lease_key
from transcribe_ui.batches.responses import BatchSummary, ListBatchesResponse
from transcribe_ui.batches.run_scope import run_scope
from transcribe_ui.runpod.constants import MAX_ATTEMPTS, QUEUED_POD_DEPLOYED
from transcribe_ui.runs.constants import LEASE_LAUNCH_WINDOW_S
from transcribe_ui.runs.leases import write_lease
from transcribe_ui.runs.records import has_uncollected, open_runs
from transcribe_ui.runs.responses import RefreshStatusResponse
from transcribe_ui.state.leases import known_leases
from transcribe_ui.state.store import LocalState

# Item of the second batch.
SECOND_ITEM = "01JDZZZZZZZZZZZZZZZZZZZZ31"
# The label of a batch outside the current run.
WAITS = "waits_for_current_run"
# A bucket name nobody created (a typo), and another bucket of the same account.
MISSING_BUCKET = "no-such-bucket"
OTHER_BUCKET = "another-bucket"
# The batch an orphan lease of another computer lists (its pod request never created a pod).
LEASED_BATCH = "batch_20261130_131410"
# Past the lease's launch window, which covers the latest create of a launch, its list lag and the
# clock margin; a lease's run should be in the Runpod lists by then.
SETTLED = timedelta(seconds=LEASE_LAUNCH_WINDOW_S + 60)
# The pod list the refresh reads for the leases.
PODS_LIST = "/v2/pods"
# A deployed pod the pod list does not show, and its lookup path.
UNLISTED_POD = "pod-unlisted"
UNLISTED_PATH = f"/v2/pods/{UNLISTED_POD}"


def _summaries(world: RunsWorld) -> dict[str, BatchSummary]:
    listed = ok_as(send(world, "list_batches", include_hidden=True), ListBatchesResponse)
    return {summary.batch_id: summary for summary in listed.batches}


def _waiting(world: RunsWorld) -> list[str]:
    return sorted(batch_id for batch_id, summary in _summaries(world).items() if WAITS in summary.labels)


def _refresh(world: RunsWorld) -> RefreshStatusResponse:
    return ok_as(send(world, "refresh_status"), RefreshStatusResponse)


def _refreshed_ok(world: RunsWorld) -> bool:
    """Send `refresh_status`; return whether it succeeded."""
    return send(world, "refresh_status").status == "ok"


def _second_published(world: RunsWorld) -> None:
    seed_audio_batch(world, SECOND_BATCH_ID, SECOND_ITEM)
    world.step(SECOND_BATCH_ID)


def _other_computers_run(runs_world: RunsWorld, r2_only_world: RunsWorld) -> None:
    """Launch on `runs_world`, publish the second batch on `r2_only_world`, which then refreshes."""
    seed_ready(runs_world)
    set_up_cloud(runs_world)
    launch(runs_world)
    _second_published(r2_only_world)
    _refresh(r2_only_world)


def test_batch_published_during_a_local_run_waits(runs_world: RunsWorld) -> None:
    """The local open run lists only its scope; the batch published since waits until the run ends."""
    seed_ready(runs_world)
    set_up_cloud(runs_world)
    run_id = launch(runs_world).run.run_id
    _second_published(runs_world)
    during = _waiting(runs_world)
    write_status(runs_world.store, run_id, "finished", runs_world.now())
    end_pod(runs_world, pods_of(runs_world)[0][0])
    _refresh(runs_world)
    assert (during, _waiting(runs_world)) == ([SECOND_BATCH_ID], [])


def test_batch_waits_for_another_computers_run(runs_world: RunsWorld, r2_only_world: RunsWorld) -> None:
    """The R2-only computer learns of the other computer's run from its lease at the next refresh."""
    seed_ready(runs_world)
    set_up_cloud(runs_world)
    launch(runs_world)
    _second_published(r2_only_world)
    before = _waiting(r2_only_world)
    _refresh(r2_only_world)
    assert (before, _waiting(r2_only_world)) == ([], [SECOND_BATCH_ID])


def test_batch_removed_by_another_computer(runs_world: RunsWorld, r2_only_world: RunsWorld) -> None:
    """Deleted from the cloud by another computer: marked, not polled any more, hidden on request, kept."""
    seed_ready(runs_world)
    assert send_document(r2_only_world, confirmed("everything")).status == "ok"
    marked = _refresh(runs_world)
    summary = _summaries(runs_world)[FIRST_BATCH_ID]
    assert (marked.awaiting_results, summary.stage, summary.labels, summary.actions) == (
        False,
        "done",
        ("removed_from_cloud",),
        ("hide_batch",),
    )
    assert not _refresh(runs_world).batches
    assert send(runs_world, "set_batch_hidden", batch_id=FIRST_BATCH_ID, hidden=True).status == "ok"
    assert _summaries(runs_world)[FIRST_BATCH_ID].hidden


def _use_bucket(world: RunsWorld, bucket: str) -> None:
    """Store another bucket name (a mistyped one, or another bucket of the account)."""
    assert world.leg.backend.execute_json(store_request(r2_bucket=bucket)).status == "ok"


def _labels(world: RunsWorld) -> tuple[str, ...]:
    return _summaries(world)[FIRST_BATCH_ID].labels


def test_a_missing_bucket_marks_nothing(runs_world: RunsWorld) -> None:
    """A mistyped bucket name: the refresh fails (a HEAD there finds nothing), and no batch is marked removed."""
    seed_ready(runs_world)
    _use_bucket(runs_world, MISSING_BUCKET)
    failed = send(runs_world, "refresh_status")
    _use_bucket(runs_world, TEST_BUCKET)
    assert (failed.status, _labels(runs_world), _refresh(runs_world).awaiting_results) == ("error", (), True)


def test_switching_back_to_the_bucket_restores(runs_world: RunsWorld) -> None:
    """Another existing bucket marks the batch removed; back on the right one, a refresh with the recheck follows it again."""
    seed_ready(runs_world)
    create_bucket(OTHER_BUCKET)
    _use_bucket(runs_world, OTHER_BUCKET)
    _refresh(runs_world)
    marked = _labels(runs_world)
    _use_bucket(runs_world, TEST_BUCKET)
    still = None if _refresh(runs_world).batches else _labels(runs_world)
    restored = ok_as(send(runs_world, "refresh_status", recheck=True), RefreshStatusResponse)
    assert (marked, still, _labels(runs_world), restored.awaiting_results) == (
        ("removed_from_cloud",),
        ("removed_from_cloud",),
        (),
        True,
    )


def test_a_republished_manifest_is_followed_again(seeded: RunsWorld) -> None:
    """Its manifest withdrawn (marked removed), then published again: the recheck follows the batch again."""
    key = manifest_key(FIRST_BATCH_ID)
    body = seeded.store.read(key)
    assert body is not None
    seeded.store.delete(key)
    _refresh(seeded)
    marked = _labels(seeded)
    seeded.store.write(key, body, JSON_TYPE)
    send(seeded, "refresh_status", recheck=True)
    assert (marked, _labels(seeded)) == (("removed_from_cloud",), ())


def test_another_process_sees_the_same_run_scope(runs_world: RunsWorld, r2_only_world: RunsWorld) -> None:
    """The leases the refresh read are stored: a fresh process (a CLI call) gives the same label as the GUI's backend."""
    _other_computers_run(runs_world, r2_only_world)
    state = r2_only_world.ports.state
    state.close()
    fresh = LocalState(state.paths)
    with closing(fresh), fresh.session() as session:
        scope = run_scope(session, r2_only_world.now())
    assert (scope.waits(SECOND_BATCH_ID), scope.waits(FIRST_BATCH_ID)) == (True, False)


def test_a_stored_lease_past_its_end_does_not_count(runs_world: RunsWorld, r2_only_world: RunsWorld) -> None:
    """Days later, without a refresh (a CLI call), a stored lease past its end no longer makes the batch wait."""
    _other_computers_run(runs_world, r2_only_world)
    during = _waiting(r2_only_world)
    runs_world.cloud.clock.advance(timedelta(days=3))
    assert (during, _waiting(r2_only_world)) == ([SECOND_BATCH_ID], [])


def _other_lease(world: RunsWorld) -> None:
    """Another computer's lease of a run that lists only `LEASED_BATCH`, its deadline hours away."""
    write_lease(world.store, OTHER_RUN_ID, (LEASED_BATCH,), world.now() + timedelta(hours=3))


@pytest.fixture
def seeded(runs_world: RunsWorld) -> RunsWorld:
    """The seeded batch `ready` on a computer with a Runpod key and no run."""
    seed_ready(runs_world)
    return runs_world


@pytest.fixture
def leased(seeded: RunsWorld) -> RunsWorld:
    """The seeded batch `ready` on a computer with a Runpod key and no run; another computer's lease lists another batch."""
    _other_lease(seeded)
    return seeded


def _waiting_after_refresh(world: RunsWorld) -> list[str]:
    _refresh(world)
    return _waiting(world)


def test_an_orphan_lease_makes_no_batch_wait(leased: RunsWorld) -> None:
    """Past its settle time with no pod of its run listed, a lease counts neither for the label nor for the launch."""
    leased.cloud.clock.advance(SETTLED)
    waiting = _waiting_after_refresh(leased)
    assert (waiting, _labels(leased), leased.activity().sources) == ([], (), ())


@pytest.mark.parametrize("kind", ["pod", "queued_pod"])
def test_a_lease_with_a_listed_entry_counts(leased: RunsWorld, kind: str) -> None:
    """Past its settle time, a lease whose run has a live pod (or only a waiting queued pod) listed still makes the batch wait."""
    api = leased.cloud.api
    entries = api.pods if kind == "pod" else api.queued_pods
    entries.add(app_pod_name(OTHER_RUN_ID, leased.now()))
    leased.cloud.clock.advance(SETTLED)
    assert _waiting_after_refresh(leased) == [FIRST_BATCH_ID]


def test_a_fresh_lease_counts_until_its_settle_time(leased: RunsWorld) -> None:
    """A lease whose pod is not listed yet counts; once its settle time passes it stops, even before the next refresh."""
    fresh = _waiting_after_refresh(leased)
    leased.cloud.clock.advance(SETTLED)
    settled = _waiting(leased)
    assert (fresh, settled, _waiting_after_refresh(leased)) == ([FIRST_BATCH_ID], [], [])


def test_unread_runpod_lists_keep_every_lease(leased: RunsWorld, r2_only_world: RunsWorld) -> None:
    """Runpod lists that cannot be read, or no Runpod key: every live lease counts (fail closed), and the refresh succeeds."""
    leased.cloud.clock.advance(SETTLED)
    leased.cloud.api.fail("GET", PODS_LIST, *OUTAGE)
    refreshed = _refreshed_ok(leased)
    _refresh(r2_only_world)
    with r2_only_world.ports.state.session() as session:
        r2_only = run_scope(session, r2_only_world.now()).waits(FIRST_BATCH_ID)
    assert (refreshed, _waiting(leased), r2_only) == (True, [FIRST_BATCH_ID], True)


def _list_reads(world: RunsWorld) -> int:
    return world.cloud.api.count("GET", PODS_LIST)


def _known_run_ids(world: RunsWorld) -> list[str]:
    with world.ports.state.session() as session:
        return [lease.run_id for lease in known_leases(session)]


def test_no_list_read_without_leases(seeded: RunsWorld) -> None:
    """With a Runpod key but no run, nothing to collect and no lease in R2, a refresh reads no Runpod list."""
    _refresh(seeded)
    assert _list_reads(seeded) == 0


def _uncollected_beside_a_lease(world: RunsWorld) -> int:
    """Leave a final run's objects waiting for collection (no run open) beside another computer's orphan lease.

    Returns:
        The list reads so far.
    """
    set_up_cloud(world)
    set_run_status(world, "cancelled", launch_run(world).run_id)
    _other_lease(world)
    world.cloud.clock.advance(SETTLED)
    # The refresh reads the lists for the collection, not for the leases.
    assert (has_uncollected(world.ports.state), open_runs(world.ports.state)) == (True, [])
    return _list_reads(world)


def test_one_list_read_for_collection_and_leases(seeded: RunsWorld) -> None:
    """The lists read for the collection judge the leases too: one read, and the orphan lease is not stored."""
    before = _uncollected_beside_a_lease(seeded)
    refreshed = _refreshed_ok(seeded)
    assert (refreshed, _list_reads(seeded) - before, OTHER_RUN_ID in _known_run_ids(seeded)) == (True, 1, False)


def test_failed_list_read_not_repeated_for_leases(seeded: RunsWorld) -> None:
    """Lists that failed for the collection are not read again for the leases: every lease is stored as read."""
    before = _uncollected_beside_a_lease(seeded)
    seeded.cloud.api.fail("GET", PODS_LIST, *OUTAGE)
    refreshed = _refreshed_ok(seeded)
    # One failed read (every attempt of it).
    assert (refreshed, _list_reads(seeded) - before) == (True, MAX_ATTEMPTS)
    assert OTHER_RUN_ID in _known_run_ids(seeded)


def test_a_failed_lookup_keeps_every_lease(leased: RunsWorld) -> None:
    """A deployed queued pod whose pod cannot be looked up: every live lease counts, and the refresh succeeds."""
    api = leased.cloud.api
    entry = api.queued_pods.add(app_pod_name(OTHER_RUN_ID, leased.now()), status=QUEUED_POD_DEPLOYED)
    entry.update({"podId": UNLISTED_POD, "resolvedAt": entry["createdAt"]})
    api.fail("GET", UNLISTED_PATH, *OUTAGE)
    leased.cloud.clock.advance(SETTLED)
    assert (_refreshed_ok(leased), _waiting(leased)) == (True, [FIRST_BATCH_ID])


def test_an_unreadable_orphan_lease_is_not_stored(seeded: RunsWorld) -> None:
    """An unreadable lease past its settle time with no pod of its run listed is stored for neither the label nor the launch."""
    seeded.store.write(run_lease_key(OTHER_RUN_ID), b"{broken", JSON_TYPE)
    _refresh(seeded)
    fresh = _known_run_ids(seeded)
    seeded.cloud.clock.advance(SETTLED)
    _refresh(seeded)
    assert (fresh, _known_run_ids(seeded), seeded.activity().sources) == ([OTHER_RUN_ID], [], ())


def test_a_local_run_beside_another_computers_lease(seeded: RunsWorld) -> None:
    """With a local open run, the other computer's lease is judged by the lists the refresh read (one read each time).

    The batch only that lease lists does not wait while it is recent; once it is an orphan, the batch waits.
    """
    set_up_cloud(seeded)
    launch(seeded)
    _second_published(seeded)
    write_lease(seeded.store, OTHER_RUN_ID, (SECOND_BATCH_ID,), seeded.now() + timedelta(hours=3))
    before = _list_reads(seeded)
    recent = _waiting_after_refresh(seeded)
    seeded.cloud.clock.advance(SETTLED)
    orphan = _waiting_after_refresh(seeded)
    assert (recent, orphan, _list_reads(seeded) - before) == ([], [SECOND_BATCH_ID], 2)
