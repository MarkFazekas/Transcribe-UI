"""Helpers of the launch sequence tests (plans/secure-gpus.md §5): what a launch sent and kept, and its timing.

The fake Runpod API runs on the test's clock; these hooks move that clock as slow requests,
`Retry-After` waits or a slow lease listing would, or stop the app at a chosen pod request.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest

from support.launch import (
    LAUNCH,
    ORDERED,
    PODS,
    POST,
    launch_on,
    plan_fingerprint,
    posted_steps,
    posts,
    run_ids,
    run_row,
)
from support.runpod_api import Failure
from support.runs import RunsWorld
from transcribe_ui.api.classes import Response
from transcribe_ui.runpod.constants import (
    CONNECT_TIMEOUT_S,
    HTTP_TOO_MANY_REQUESTS,
    MAX_ATTEMPTS,
    READ_TIMEOUT_S,
    RETRY_AFTER_MAX_S,
)
from transcribe_ui.runs.leases import concurrent_leases

# Where the launch lists the leases after its lease write (patched to make it slow).
LEASE_LISTING = "transcribe_ui.runs.starting.concurrent_leases"
# Round 1 of an all-checked launch: each candidate immediately, in the plan's order.
ROUND_ONE = tuple((gpu_type, False) for gpu_type in ORDERED)
# Round 2 of it: a queued create per candidate, in the plan's order (plans/secure-gpus.md §5a).
ROUND_TWO = tuple((gpu_type, True) for gpu_type in ORDERED)
# The fourteen steps of an all-checked launch that places nothing at once.
ALL_STEPS = (*ROUND_ONE, *ROUND_TWO)
# Answers Runpod gives a refused step: a rule or no capacity, no access to the GPU's pool, no balance.
REFUSED = 400
FORBIDDEN = 403
NO_BALANCE = 402
# The answer to a queued create.
QUEUED = 202
# A rate limit asking for the longest wait the client honours.
RATE_LIMITED = Failure(status=HTTP_TOO_MANY_REQUESTS, retry_after=str(int(RETRY_AFTER_MAX_S)))
# A rate limit that lasts through every attempt of one create.
RATE_LIMITED_CREATE = (RATE_LIMITED,) * MAX_ATTEMPTS
# A refused step.
REFUSAL = Failure(status=REFUSED)
# The longest one attempt of a create may take in normal operation (connect and read timeouts).
ATTEMPT = timedelta(seconds=CONNECT_TIMEOUT_S + READ_TIMEOUT_S)
# The status of a launch that created nothing.
LAUNCH_FAILED = "launch_failed"

# A kept launch step: its GPU, the status Runpod answered and whether it carried `queue`.
type Kept = tuple[str, int | None, bool]


@dataclass(frozen=True)
class Ran:
    """What one launch answered, sent and kept."""

    response: Response
    # Every pod request that reached the fake: (GPU type id, whether it carried `queue`).
    steps: list[tuple[str, bool]]
    # The run's status and kept launch steps (None without a run).
    status: str | None
    kept: list[Kept] = field(default_factory=list)
    end_reason: str | None = None

    @property
    def code(self) -> str | None:
        """Return the error code of the answer (None for another answer)."""
        error = getattr(self.response, "error", None)
        return None if error is None else str(error.code)

    @property
    def details(self) -> dict[str, Any]:
        """Return the details of an error answer (empty for another answer)."""
        error = getattr(self.response, "error", None)
        return {} if error is None else dict(error.details)


def outcome(world: RunsWorld, response: Response) -> Ran:
    """Return what the launch that gave this answer sent and kept (its run, the only one, if any)."""
    found = run_ids(world)
    if not found:
        return Ran(response, posted_steps(world), None)
    status, payload = run_row(world, found[-1])
    kept = [(step.gpu_type_id, step.http_status, step.queued) for step in payload.launch_attempts]
    return Ran(response, posted_steps(world), status, kept, payload.end_reason)


def launched(world: RunsWorld, gpu_types: tuple[str, ...], *failures: Failure, **fields: object) -> Ran:
    """Refuse the next pod requests with these failures, launch on these GPUs (confirmed); return the outcome.

    `fields`: further fields of the `launch_worker` request (such as `wait_s`).
    """
    if failures:
        world.cloud.api.fail(POST, PODS, *failures)
    return outcome(world, launch_on(world, gpu_types, **fields))


def confirmed_launch(world: RunsWorld, gpu_types: tuple[str, ...]) -> str:
    """Return a `launch_worker` document on these GPUs, confirming their plan and its cost question."""
    fingerprint = plan_fingerprint(world, gpu_types=list(gpu_types))
    fields = {"gpu_types": list(gpu_types), "confirm_fingerprint": fingerprint, "confirm_gpu_cost": fingerprint}
    return json.dumps({"action": LAUNCH, **fields})


class CancelWhen:
    """A cancel token that reads cancelled once its condition holds."""

    def __init__(self, condition: Callable[[], bool]) -> None:
        """Cancel once `condition` returns True."""
        self._condition = condition

    def is_cancelled(self) -> bool:
        """Return whether the condition holds."""
        return self._condition()


def is_pod_request(request: httpx.Request) -> bool:
    """Return whether the request is a pod create."""
    return (request.method, request.url.path) == (POST, PODS)


@dataclass(frozen=True)
class AdvanceAt:
    """A request hook: the clock moves on by `delta` while the `at_post`-th pod request (from 1) is answered."""

    world: RunsWorld
    at_post: int
    delta: timedelta

    def __call__(self, request: httpx.Request) -> None:
        """Move the clock at that pod request."""
        if is_pod_request(request) and posts(self.world) == self.at_post:
            self.world.cloud.clock.advance(self.delta)


@dataclass(frozen=True)
class CrashAt:
    """A request hook: the app stops (raises) as the `at_post`-th pod request is about to be answered."""

    world: RunsWorld
    at_post: int

    def __call__(self, request: httpx.Request) -> None:
        """Raise at that pod request."""
        if is_pod_request(request) and posts(self.world) == self.at_post:
            msg = "the app stopped here"
            raise RuntimeError(msg)


@dataclass
class TimedAttempts:
    """A request hook: each pod request is recorded with its time, then takes `ATTEMPT` on the clock."""

    world: RunsWorld
    sent: list[datetime] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> None:
        """Record the attempt's time and let it take its longest normal time."""
        if is_pod_request(request):
            clock = self.world.cloud.clock
            self.sent.append(clock.now())
            clock.advance(ATTEMPT)


@dataclass(frozen=True)
class FullWaits:
    """A wait hook: every retry wait takes its full delay on the clock."""

    world: RunsWorld

    def __call__(self) -> None:
        """Move the clock by the wait just recorded."""
        cloud = self.world.cloud
        cloud.clock.advance(timedelta(seconds=cloud.sleeps.delays[-1]))


@dataclass(frozen=True)
class SlowListing:
    """The lease listing after the lease write, taking `delta` on the clock (the launch's budget is running)."""

    world: RunsWorld
    delta: timedelta
    listing: Callable[..., object]

    def __call__(self, *args: object) -> object:
        """Move the clock, then list as usual."""
        self.world.cloud.clock.advance(self.delta)
        return self.listing(*args)


def slow_lease_listing(monkeypatch: pytest.MonkeyPatch, world: RunsWorld, delta: timedelta) -> None:
    """Let the listing of the leases after the lease write take `delta`."""
    monkeypatch.setattr(LEASE_LISTING, SlowListing(world, delta, concurrent_leases))


def crash(*_args: object) -> None:
    """Stop the app here (a stand-in for a function the test patches)."""
    msg = "the app stopped here"
    raise RuntimeError(msg)
