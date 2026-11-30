"""Pydantic payload of the `runs` rows (the JSON column of `state/models.py`)."""

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
)

from transcribe_contracts.classes import RunStatus as WorkerStatus
from transcribe_ui.api.base import FrozenModel
from transcribe_ui.runpod.classes import GpuCandidate
from transcribe_ui.runpod.constants import HTTP_CLIENT_ERROR, HTTP_SERVER_ERROR
from transcribe_ui.runs.classes import CostEstimate, EndReason, ProgressFraction
from transcribe_ui.runs.constants import GPU_CANDIDATES, REFERENCE_SPEED_FACTOR
from transcribe_ui.runs.stopping import KnownPod


def gpu_display_name(gpu_type_id: str | None, nvml_name: str | None = None) -> str | None:
    """Return a GPU's display name: the candidate's name of its type, else the name the worker read (NVML), else None."""
    names = [candidate.name for candidate in GPU_CANDIDATES if candidate.gpu_type_id == gpu_type_id]
    return names[0] if names else nvml_name


class StoredRecord(BaseModel):
    """Base of the stored parts of a run payload: plain fields, immutable, unknown keys ignored.

    So a later change of a response or launch model never makes stored runs unreadable.
    """

    model_config = ConfigDict(frozen=True, extra="ignore")


class StoredCurrentJob(StoredRecord):
    """The job a stored worker report names, with its file name (None when unknown here).

    Plain stored fields, unknown keys ignored: mapped to `CurrentJob` when shown.
    """

    batch_id: str
    item_id: str
    language: str
    name: str | None = None


class StoredWorkerReport(StoredRecord):
    """The worker report a refresh read, as stored in the run payload (mapped to `WorkerProgress` when shown).

    Plain stored fields, unknown keys ignored, so a later change of the response model does not
    make stored runs unreadable.
    """

    state: str
    updated_at: AwareDatetime | None = None
    current: StoredCurrentJob | None = None
    done_jobs: int = 0
    total_jobs: int = 0
    error: str | None = None


class LaunchAttempt(StoredRecord):
    """One pod request of the launch, as the pricing log keeps it (plans/secure-gpus.md §8).

    Plain stored fields, unknown keys ignored, so a later change of the launch does not make
    stored runs unreadable.
    """

    # The GPU type the request asked for (Runpod catalog id).
    gpu_type_id: str
    # The price per hour the plan used for it (USD) and where that price came from (`PriceSource`;
    # a plain text here, so a source a later version adds never makes a stored run unreadable).
    price_per_hour_usd: NonNegativeFloat
    price_source: str
    # The speed factor the plan used for it (relative to the A5000) and where it came from
    # (`SpeedSource`, kept as a plain text for the same reason).
    speed_factor: PositiveFloat
    speed_source: str
    # The HTTP status Runpod answered (None without an answer: a timeout or a lost connection; a
    # step cancelled during the client's retries keeps the last refusal it retried, None when only
    # failed connections were retried).
    http_status: int | None = None
    # Whether the last attempt sent carried `queue` (deploy when available; only a queued step's can).
    queued: bool = False
    # What the answer created: the pod of a `201`, the queued pod (and a pod it named) of a `202`.
    pod_id: str | None = None
    queued_pod_id: str | None = None

    def refused(self) -> bool:
        """Return whether Runpod refused the request (a 4xx: nothing was created; also a step cancelled after one).

        Any other kept step created a pod or queued pod (201, 202) or may have (an ambiguous
        answer: none, a 5xx, a redirect or a 2xx with an unexpected status).
        """
        status = self.http_status
        return status is not None and HTTP_CLIENT_ERROR <= status < HTTP_SERVER_ERROR


class QueuedPodRecord(StoredRecord):
    """One queued pod of the run (plans/secure-gpus.md §5a), as its create answer and the reads since show it.

    Plain stored fields, unknown keys ignored.
    """

    queued_pod_id: str
    # The GPU type its create asked for (None for one adopted by the run's name: the list does not say).
    gpu_type_id: str | None = None
    # The pod it deployed (`podId`) and when (`resolvedAt`), once a read showed them, and whether
    # the pod list showed that pod (from then on its absence means it is gone, `KnownPod`).
    pod_id: str | None = None
    deployed_at: AwareDatetime | None = None
    pod_seen: bool = False
    # Its status as last read (None until read again after its create).
    status: str | None = None
    # It can no longer deploy: a read showed it ended without a pod, or it vanished after the settle time.
    ended: bool = False
    # When a cancel of it was first acknowledged (the settle anchor of a vanished queued pod).
    cancel_acknowledged_at: AwareDatetime | None = None
    # When a read first found it unknown to Runpod (404): it deploys nothing after that, so it
    # settles from then too; and the first empty read after the settle time (the rule needs two).
    # Both are cleared by a read that shows it again.
    first_missing_at: AwareDatetime | None = None
    first_empty_lookup_at: AwareDatetime | None = None


class ReleasedRecord(StoredRecord):
    """A claimant that gave the run back (`runs/<run_id>/released-<pod_id>.json`), as the run keeps it.

    Plain stored fields, unknown keys ignored. `status` is the release's `failed` status (its error
    and GPU diagnostic included).
    """

    pod_id: str
    # The GPU type its create asked for (from `queued_pods` or `launch_attempts`; None when unknown).
    gpu_type_id: str | None = None
    # The GPU name the worker read (NVML; None when it could not).
    gpu_name: str | None = None
    reason: str
    claimed_at: AwareDatetime
    status: WorkerStatus


class LoserRecord(StoredRecord):
    """A pod of the run other than its claimant, as the desktop saw it (for the pricing log, §8).

    Plain stored fields, unknown keys ignored.
    """

    pod_id: str
    gpu_type_id: str | None = None
    price_per_hour_usd: NonNegativeFloat | None = None
    created_at: AwareDatetime | None = None
    # When the desktop first saw it ended (an upper bound of its end: up to one refresh late).
    ended_at: AwareDatetime | None = None


class RunPayload(FrozenModel):
    """What a run row keeps besides its id, status and pod name.

    Written before the pod is requested (§3.7); the pod or queued-pod id follows once known.
    """

    # `MAX_RUNTIME_S` given to the worker.
    max_runtime_s: PositiveInt
    test_mode: bool
    # Wait for a machine the run was started with.
    wait_s: PositiveInt
    # The queue's `expiresAt`: after it, a queued pod that has not deployed never will.
    queue_expires_at: AwareDatetime
    # Deadline in the pod name (rounded up to the minute), after which the reaper terminates it.
    name_deadline: AwareDatetime
    # Batches whose manifest the run covers (the confirmed launch scope).
    covered_batch_ids: tuple[str, ...]
    # The covered batches this database knew at the launch: their progress is followed from the
    # database, the others' (another computer's, adopted later too) from R2, as the launch counted
    # them. None for a run launched before it was kept: the covered batches the database has.
    known_batch_ids: tuple[str, ...] | None = None
    # Fingerprint of the confirmed launch scope.
    fingerprint: str
    # Pending audio of the confirmed scope (seconds) and the confirmed cost estimate.
    pending_duration_s: NonNegativeFloat
    estimate: CostEstimate
    # Pending audio of the covered batches this database knows, `careful` jobs weighted
    # (seconds): the jobs whose progress the app follows. None for a run launched before it was kept.
    weighted_known_duration_s: NonNegativeFloat | None = None
    # Runtime of the pending jobs of the covered batches this database does not know (another
    # computer's), by the launch estimate's factors without the margin: in the remaining time until
    # the worker's pace is measured. None for a run launched before it was kept.
    unknown_runtime_s: NonNegativeFloat | None = None
    # Runpod ids once known.
    pod_id: str | None = None
    queued_pod_id: str | None = None
    # Whether a pod read (create answer, pod list or lookup) showed the pod; False for a pod id
    # known only from the queued pod, whose deploy time (`resolvedAt`) is then kept.
    pod_seen: bool = False
    pod_deployed_at: AwareDatetime | None = None
    # When this run first recorded its pod id (set by `update_run`): the settle anchor of a pod
    # that was not seen when the queued pod gives no `resolvedAt`.
    pod_recorded_at: AwareDatetime | None = None
    # When the latest attempt of the pod request was about to be sent (written before each one).
    sending_at: AwareDatetime | None = None
    # When the pod request had been sent at the latest (its answer or failure arrived).
    posted_at: AwareDatetime | None = None
    # First lookup after the settle time that found the pod name in neither list.
    first_empty_lookup_at: AwareDatetime | None = None
    # First time `refresh_status` read the pod `RUNNING`: the desktop deadline counts from it.
    first_running_at: AwareDatetime | None = None
    # The pod's creation (`createdAt`, else its first sighting): elapsed time and cost count from it.
    pod_created_at: AwareDatetime | None = None
    # The pod's price (USD per hour) and status as last read.
    price_per_hour_usd: NonNegativeFloat | None = None
    pod_status: str | None = None
    # What the pod reads tell about the machine (plans/secure-gpus.md §8), each from the first
    # read of the run's pod that carries it: the GPU type (`gpu.id`), the host's CUDA version,
    # the data center and the price Runpod bills (`cost`, USD per hour). None until a read
    # carried it; cleared when the run follows another pod.
    gpu_type_id: str | None = None
    cuda_version: str | None = None
    data_center_id: str | None = None
    pod_price_per_hour_usd: NonNegativeFloat | None = None
    # Reads by id (`GET /pods/{id}`) for the host facts the `RUNNING` list item lacked, at most
    # `POD_FACT_READS_MAX` (each read counts, failed or not).
    pod_fact_reads: NonNegativeInt = 0
    # The refresh before the one that first read the pod `RUNNING` (None: that was the first): the
    # pod started running between the two, so it bounds how approximate `first_running_at` is.
    refreshed_before_running_at: AwareDatetime | None = None
    # Whether the run's pricing summary was logged (once per run, at its collection).
    pricing_logged: bool = False
    # The checked GPU type ids in the plan's order (the cheapest first), written with the run before
    # any pod request: the launch tries them in this order. Empty for a run of an older version.
    gpu_candidates: tuple[str, ...] = ()
    # The launch's pod requests, in order, with the price and speed the plan used for each.
    launch_attempts: tuple[LaunchAttempt, ...] = ()
    # A multi-queue run (plans/secure-gpus.md §5a): its launch planned more than one queued create, so
    # every pod of it may hand the run over (`TRANSCRIBE_HANDOFF`); written before the first of them is sent.
    handoff: bool = False
    # The run's queued pods in the plan's order (`queued_pod_id` is the first one's).
    queued_pods: tuple[QueuedPodRecord, ...] = ()
    # The claimant (`runs/<run_id>/claim.json`) the run follows: its pod, its GPU name (NVML; None when
    # unknown) and when it claimed; cleared by a release. Only for a multi-queue run.
    claimed_pod_id: str | None = None
    claimed_gpu: str | None = None
    claimed_at: AwareDatetime | None = None
    # Every claimant that released the run, in claim order (merged by pod id, never replaced).
    released: tuple[ReleasedRecord, ...] = ()
    # The run's pods other than its claimant the desktop saw (the pricing log's losers).
    losers: tuple[LoserRecord, ...] = ()
    # The GPU reports kept in the log dir (`gpu-report-<run_id>-<pod_id>.txt`), once per pod.
    gpu_reports: tuple[str, ...] = ()
    # When `refresh_status` (or the deadline stop) saw the run end, and why.
    ended_at: AwareDatetime | None = None
    end_reason: EndReason | None = None
    # The worker's last `runs/<run_id>/status.json` (when readable), kept once the run has ended.
    final_status: WorkerStatus | None = None
    # Whether `runs/<run_id>/` was kept locally (status here, `worker.log` in the log dir) and deleted.
    objects_collected: bool = False
    # The worker's report as last read (by `refresh_status`, or by the collection of a final run),
    # as the frontends show it; None while none was read. `list_runs` shows it after a restart.
    worker: StoredWorkerReport | None = None
    # Error code of the deadline stop of the last refresh that did not show yet; None otherwise.
    stop_error: str | None = None
    # When `refresh_status` last followed the run: elapsed time and cost are as of then (or `ended_at`).
    refreshed_at: AwareDatetime | None = None
    # When a cancel of the run's queued pod was first acknowledged (recorded only after the success
    # answer): no pod deploys after it, so a vanished queued pod settles from it (`stopping`).
    cancel_acknowledged_at: AwareDatetime | None = None
    # The progress as of `refreshed_at` (`runs/remaining.py`): the done share of the followed audio,
    # the remaining processing time and when it ends; None when unknown, the last two also once final.
    progress_fraction: ProgressFraction | None = None
    # `updated_at` (worker clock) of the first worker report that showed `transcribing` with a current job.
    transcribing_since: AwareDatetime | None = None
    remaining_estimate_s: NonNegativeInt | None = None
    estimated_finish_at: AwareDatetime | None = None
    # The remaining time follows the worker's measured pace; False: the typical pace before the first result.
    remaining_measured: bool = False

    def gpu_name(self) -> str | None:
        """Return the display name of the GPU the pod reports (its type id when it is not a candidate)."""
        names = [candidate.name for candidate in GPU_CANDIDATES if candidate.gpu_type_id == self.gpu_type_id]
        return names[0] if names else self.gpu_type_id

    def speed_factor(self, gpus: tuple[GpuCandidate, ...]) -> float:
        """Return the speed factor of the run's GPU among the candidates (relative to the RTX A5000).

        In this order: the GPU the pod reports; the GPU of the queued pod that deployed the run's
        pod; the GPU of the only launch step Runpod did not refuse (a pod, 201; a queued pod, 202,
        whose pod is of the GPU it was created for; or an ambiguous answer: what the lookup by name
        adopted was made by that step), since with several (queued on several GPUs) the pod may be
        of any of them; the first (cheapest) checked candidate; else 1, that of the RTX A5000 (a
        run of an older version).
        """
        factors = {candidate.gpu_type_id: float(candidate.speed_factor) for candidate in gpus}
        created = [step.gpu_type_id for step in self.launch_attempts if not step.refused()]
        only = created if len(created) == 1 else []
        deployed = self.pod_gpu_type_id(self.pod_id)
        cheapest = self.gpu_candidates[:1]
        ordered = (self.gpu_type_id, deployed, *only, *cheapest)
        known = [factors[gpu_type] for gpu_type in ordered if gpu_type in factors]
        return known[0] if known else REFERENCE_SPEED_FACTOR

    def pod_gpu_type_id(self, pod_id: str | None) -> str | None:
        """Return the GPU type the run's create asked for the pod (None when unknown).

        From the queued pod that deployed it, else from the launch step whose `201` returned it; a
        pod read's GPU type (`gpu_type_id`) is the followed pod's only and is cleared when the run
        follows another pod, so it cannot name an earlier pod.
        """
        if pod_id is None:
            return None
        queued = [entry.gpu_type_id for entry in self.queued_pods if entry.pod_id == pod_id]
        created = [step.gpu_type_id for step in self.launch_attempts if step.pod_id == pod_id]
        known = [gpu_type for gpu_type in (*queued, *created) if gpu_type is not None]
        return known[0] if known else None

    def known_pod(self) -> KnownPod | None:
        """Return the run's pod with what is known of its sightings (None without a pod id).

        A pod not seen settles from its deploy (`resolvedAt`), else from when the run recorded it.
        """
        if self.pod_id is None:
            return None
        deployed = self.pod_deployed_at or self.pod_recorded_at
        return KnownPod(self.pod_id, seen=self.pod_seen, deployed_at=deployed)
