"""Constants of the run-activity check and the launch scope (architecture §3.7)."""

import os
from decimal import Decimal
from types import MappingProxyType
from typing import Final

from transcribe_ui.runpod.classes import GpuCandidate
from transcribe_ui.runpod.constants import (
    CONNECT_TIMEOUT_S,
    HTTP_ACCEPTED,
    HTTP_CLIENT_ERROR,
    HTTP_CREATED,
    HTTP_FORBIDDEN,
    MAX_ATTEMPTS,
    QUEUED_POD_CANCELLED,
    QUEUED_POD_EXPIRED,
    QUEUED_POD_FAILED,
    READ_TIMEOUT_S,
    RETRY_AFTER_MAX_S,
)

# Local run statuses after which the run can no longer start or run a worker; any other status
# (`launching`, `queued`, `running`, or one this version does not know) counts as active.
FINAL_RUN_STATUSES: Final = frozenset(("finished", "failed", "cancelled", "launch_failed"))
# Queued-pod statuses that never lead to a pod; every other status counts as active (fail closed).
IGNORED_QUEUED_POD_STATUSES: Final = frozenset((QUEUED_POD_FAILED, QUEUED_POD_EXPIRED, QUEUED_POD_CANCELLED))
# Worker run states after which the worker writes nothing more (`runs/<run_id>/status.json`).
FINAL_WORKER_STATES: Final = frozenset(("finished", "failed"))
# Seconds after its `updated_at` a non-final `status.json` still counts as a live worker; the
# worker writes it every ~30 s, and a stuck upload may take a few minutes of retries.
HEARTBEAT_STALE_S: Final = 600
# Seconds of clock difference (between R2 and this computer) and of upload delay tolerated on
# top of `HEARTBEAT_STALE_S`: a heartbeat object written, or updated, longer ago than both is
# never active, and an `updated_at` is never taken as later than the run's deadline plus this.
HEARTBEAT_MARGIN_S: Final = 300
# Seconds after a queued pod's deploy (`resolvedAt`) by which its pod must show in the pod list;
# before that, a pod missing from the list (or a 404 for it) may be list lag and counts as active.
DEPLOY_SETTLE_S: Final = 600
# Object name the heartbeat keys end with, below `runs/<run_id>`.
STATUS_KEY_SUFFIX: Final = "/status.json"
# Number of decimals of the total pending duration in the launch scope fingerprint.
FINGERPRINT_DURATION_DECIMALS: Final = 3
# Worker state recorded for a heartbeat object that cannot be read (it counts as active).
UNREADABLE_STATE: Final = "unreadable"

# Error code: a worker run is active, so the request was refused; nothing was changed.
ERROR_RUN_ACTIVE: Final = "run_active"

# Request field that confirms a launch (set to the plan's fingerprint).
CONFIRM_FINGERPRINT_FIELD: Final = "confirm_fingerprint"
# Request field that confirms a selection of GPUs above the cost ratio (set to the plan's fingerprint).
CONFIRM_GPU_COST_FIELD: Final = "confirm_gpu_cost"
# Request field that confirms a stop (`cancel_worker`, `terminate_pod`, `cancel_queued_pod`).
CONFIRM_STOP_FIELD: Final = "confirm"
# Confirmation code: a worker is started on the launch plan.
CONFIRMATION_LAUNCH: Final = "launch_plan"
# Confirmation code: the checked GPUs include one whose cost per 100 h of audio is above the cost ratio.
CONFIRMATION_GPU_COST: Final = "launch_gpu_cost"
# Confirmation code: a pod is terminated.
CONFIRMATION_TERMINATE_POD: Final = "terminate_pod"
# Confirmation code: a queued pod is cancelled.
CONFIRMATION_CANCEL_QUEUED_POD: Final = "cancel_queued_pod"
# Run stages before a cloud machine works on the run: stopping it then only ends the wait for a machine.
WAITING_RUN_STAGES: Final = frozenset(("launching", "waiting"))
# Confirmation code: a run is stopped (`cancel_worker`; details: the run and its stage).
CONFIRMATION_CANCEL_WORKER: Final = "cancel_worker"

# Launch (plan m5 §1 "Run deadline and wait", "Cost estimate", "Pod create body"). The runtime and
# cost factors are placeholders until M7 measures a real run.

# The GPU types a launch may request, all on Secure Cloud (plans/secure-gpus.md §2; architect answers 35, 37, 38), one row
# each: the Runpod type id, the display name, the memory (GB), the speed factor relative to the RTX A5000
# and its source (from `docs/gpus.md` of 2026-11-30; only that of the A5000 is measured), and the fallback
# price per hour (USD, the Runpod Secure list of 2026-11-30). The order here is not the launch order:
# each plan orders them by their cost per 100 h of audio (`runs/gpu_options.py`).
GPU_CANDIDATE_ROWS: Final = (
    ("NVIDIA RTX A4500", "RTX A4500", 20, "0.93", "derived", "0.25"),
    ("NVIDIA RTX A5000", "RTX A5000", 24, "1.00", "measured", "0.27"),
    ("NVIDIA RTX A4000", "RTX A4000", 16, "0.86", "article", "0.25"),
    ("NVIDIA RTX 4000 Ada Generation", "RTX 4000 Ada", 20, "0.80", "derived", "0.28"),
    ("NVIDIA GeForce RTX 3090", "RTX 3090", 24, "0.97", "article", "0.50"),
    ("NVIDIA RTX PRO 4500 Blackwell", "RTX PRO 4500", 32, "1.00", "derived", "0.72"),
    ("NVIDIA GeForce RTX 4090", "RTX 4090", 24, "1.02", "article", "0.89"),
)
# Those rows as the candidates the Runpod port gives by default (`runpod/access.py`; tests pass their own).
GPU_CANDIDATES: Final = tuple(GpuCandidate.of_row(row) for row in GPU_CANDIDATE_ROWS)
# Speed factor of a run whose GPU is unknown (a run of an older version): that of the RTX A5000.
REFERENCE_SPEED_FACTOR: Final = 1.0
# A selection whose cost per 100 h of audio is more than this times that of the cheapest asks first (the
# architect's 30%; compared exactly, `option x 10 > cheapest x 13`).
COST_CONFIRM_RATIO: Final = Decimal("1.3")
# The most GPU type ids a plan or launch request may name (repeats included).
GPU_TYPES_MAX: Final = 64
# Longest GPU type id a request may name.
GPU_TYPE_ID_MAX_LENGTH: Final = 128
# GPUs per pod.
GPU_COUNT: Final = 1
# Lowest CUDA version the host must offer (excludes A5000 hosts that report CUDA 12.4).
MIN_CUDA_VERSION: Final = "12.8"
# Runpod cloud of the pod: on-demand secure cloud (the only one `queue` accepts).
POD_CLOUD: Final = "SECURE"
# Container disk of the pod, in GB.
POD_DISK_GB: Final = 60
# Where the Global Volume is mounted in the pod.
VOLUME_MOUNT_PATH: Final = "/workspace"
# Worker env variable: the run id (`transcribe_worker.pipeline.constants.ENV_RUN_ID`).
ENV_RUN_ID: Final = "TRANSCRIBE_RUN_ID"
# Worker env variable: seconds after which the worker's watchdog terminates the pod.
ENV_MAX_RUNTIME_S: Final = "MAX_RUNTIME_S"
# Worker env variable: keep the pod until its deadline after the work (test mode).
ENV_KEEP_POD_ALIVE: Final = "KEEP_POD_ALIVE"
# Worker env variable: a multi-queue run, whose claimant gives the run back when its GPU fails
# before it is ready (`transcribe_worker.pipeline.constants.ENV_HANDOFF`, plans/secure-gpus.md §5a).
ENV_HANDOFF: Final = "TRANSCRIBE_HANDOFF"
# Env value of a true flag.
ENV_TRUE: Final = "true"
# Env value of a false flag.
ENV_FALSE: Final = "false"

# Shortest wait for a machine (queue `expiresAt` after the launch), in seconds (A19).
WAIT_MIN_S: Final = 300
# Longest wait for a machine (24 h; A19).
WAIT_MAX_S: Final = 86400
# Default wait for a machine (1 h, requirements "Runpod control").
WAIT_DEFAULT_S: Final = 3600
# Start-up allowance of `MAX_RUNTIME_S` (image pull, model load).
STARTUP_ALLOWANCE_S: Final = 1200
# Real-time factor of `MAX_RUNTIME_S` per second of audio (pessimistic).
RUNTIME_REAL_TIME_FACTOR: Final = 0.2
# Safety margin multiplied onto that factor.
RUNTIME_MARGIN: Final = 2
# Fixed overhead per pending job in `MAX_RUNTIME_S` (download, alignment, upload).
RUNTIME_JOB_OVERHEAD_S: Final = 60
# Weight of a `careful` job in the runtime and the cost: careful decoding took about three times the GPU
# time of normal mode in the first long run (12 against 34 times real time on the A5000 GPU).
CAREFUL_WEIGHT: Final = 3
# The remaining time before the first result of a run (requirements T13, Q47): the typical pace, not the
# pessimistic launch factors (measurements: docs/ai/research/runpod-run-2026-11-30.md). Normal mode
# ran at about 33.8 times real time on the A5000, so a second of audio takes about 0.03 s.
EXPECTED_REAL_TIME_FACTOR: Final = 0.03
# Seconds between two jobs on the worker (that run: 2.9 s on average, 6 s at most).
EXPECTED_JOB_OVERHEAD_S: Final = 5
# Seconds from the first `RUNNING` sighting until the first job starts: the image is up in about
# 4 min 17 s (that run), then the model loads.
EXPECTED_STARTUP_S: Final = 420
# The least time left shown while the pace is not measured and work is pending, in seconds: a
# first file slower than the typical pace never makes it "0 s left" (requirements T13).
UNMEASURED_FLOOR_S: Final = 60
# Upper bound of `MAX_RUNTIME_S` (the worker caps it the same way).
MAX_RUNTIME_CAP_S: Final = 86400
# `MAX_RUNTIME_S` of a test-mode run (requirements "Deployed app").
TEST_MODE_RUNTIME_S: Final = 7200
# Seconds added after `MAX_RUNTIME_S` to the pod name deadline (queue `expiresAt` + runtime + this).
NAME_DEADLINE_MARGIN_S: Final = 600
# Start-up time of the low cost estimate.
COST_STARTUP_LOW_S: Final = 300
# Start-up time of the high cost estimate.
COST_STARTUP_HIGH_S: Final = 1200
# Real-time factor of the low cost estimate (Q47: normal mode ran 30-34 times real time, research/runpod-run-2026-11-30.md).
COST_FACTOR_LOW: Final = 0.03
# Real-time factor of the high cost estimate (Q47: about three times the pace in research/runpod-run-2026-11-30.md).
COST_FACTOR_HIGH: Final = 0.1
# Decimals of the dollar amounts of the estimate.
COST_DECIMALS: Final = 2
# Seconds per hour.
SECONDS_PER_HOUR: Final = 3600
# Audio of the GPUs' comparison figure, the cost per 100 h of audio (seconds): one typical start-up
# (`EXPECTED_STARTUP_S`, 7 min) plus 100 h at the typical pace (`EXPECTED_REAL_TIME_FACTOR` / the speed
# factor). It is an average for comparing GPUs (and ordering them), so it uses the typical figures,
# while the cost range bounds one run's cost with `COST_STARTUP_LOW_S`/`COST_STARTUP_HIGH_S` and
# `COST_FACTOR_LOW`/`COST_FACTOR_HIGH`.
HUNDRED_HOURS_AUDIO_S: Final = 360_000
# Decimals of that figure in the plan and the launch log.
HUNDRED_HOURS_DECIMALS: Final = 3
# Decimals of an option's `cost_ratio` (for display only; the cost question compares exactly).
COST_RATIO_DECIMALS: Final = 4
# Percent of a whole (the cost question's percentages).
PERCENT: Final = 100
# Runs `list_runs` returns when the request gives no `limit`.
LIST_RUNS_DEFAULT: Final = 20
# Most runs one `list_runs` returns.
LIST_RUNS_MAX: Final = 1000
# Key of the checked GPU type ids in the file that keeps them for the next start (`recent_gpus.json`).
RECENT_GPUS_KEY: Final = "gpu_types"
# Prefix of the temp file that file is written through (its stale ones are removed).
RECENT_GPUS_TEMP_PREFIX: Final = ".recent_gpus-"

# Seconds after the pod request (`POST /pods`) before an empty name lookup may count; a pod
# missing from the lists earlier may be list lag.
LAUNCH_SETTLE_S: Final = 600
# Seconds after the launch's budget started (just before the lease write) after which no step of
# the launch sequence starts (plans/secure-gpus.md §5).
LAUNCH_SEQUENCE_BUDGET_S: Final = 240
# Seconds after the budget started after which no immediate step starts (the rest go straight to
# the queued step, which may start until `LAUNCH_SEQUENCE_BUDGET_S`).
IMMEDIATE_STEPS_BUDGET_S: Final = 120
# The longest one create takes in normal operation (440 s): every attempt's connect and read
# timeouts plus the longest `Retry-After` the client honours between them (`runpod/constants.py`).
CREATE_BOUND_S: Final = round(
    MAX_ATTEMPTS * (CONNECT_TIMEOUT_S + READ_TIMEOUT_S) + (MAX_ATTEMPTS - 1) * RETRY_AFTER_MAX_S,
)
# Seconds after its R2 write a run lease counts without a pod of its run in the Runpod lists: the
# latest create (`LAUNCH_SEQUENCE_BUDGET_S` + `CREATE_BOUND_S` after the lease write), its list
# lag (`LAUNCH_SETTLE_S`) and the clock difference to R2 (`HEARTBEAT_MARGIN_S`): 1580 s.
LEASE_LAUNCH_WINDOW_S: Final = LAUNCH_SETTLE_S + LAUNCH_SEQUENCE_BUDGET_S + CREATE_BOUND_S + HEARTBEAT_MARGIN_S
# Answers to an immediate step after which the sequence goes on to the next step: a 400 (a rule or no
# capacity, indistinguishable) or a 403 (no access to that GPU's pool); nothing was created.
STEP_REFUSALS_GOING_ON: Final = frozenset((HTTP_CLIENT_ERROR, HTTP_FORBIDDEN))
# Answers of a pod request that created something: a pod (201) or a queued pod (202).
CREATED_STATUSES: Final = frozenset((HTTP_CREATED, HTTP_ACCEPTED))
# The least wait for a machine left (seconds) with which the queued step still sends `queue`;
# with less, it is sent without (an immediate try), so `expiresAt` is never in the past.
QUEUE_MIN_LEFT_S: Final = 60
# Seconds between the two empty lookups (both after the settle time) that make a `launching`
# run `launch_failed`.
LAUNCH_LOOKUP_GAP_S: Final = 60
# Kind of a Runpod pod in activity sources, reconcile entries and error details.
POD_KIND: Final = "pod"
# Kind of a Runpod queued pod.
QUEUED_POD_KIND: Final = "queued_pod"
# Ids of pods and queued pods the requests accept (the reaper's rule).
RUNPOD_ID_PATTERN: Final = r"^[A-Za-z0-9_-]{1,64}$"

# Error code: no pending job in the launch scope, so no worker is started.
ERROR_NOTHING_TO_LAUNCH: Final = "nothing_to_launch"
# Error code: Runpod refused the pod request; nothing was created (details: the HTTP status).
ERROR_LAUNCH_REFUSED: Final = "launch_refused"
# Error code: the launch's budget was spent before its first pod request; nothing was created.
ERROR_LAUNCH_TOO_SLOW: Final = "launch_too_slow"
# Error code: a request names a GPU type that is not a candidate (details: the candidates' ids).
ERROR_GPU_TYPE_UNKNOWN: Final = "gpu_type_unknown"
# Error code: the request names a run this database does not know.
ERROR_RUN_NOT_FOUND: Final = "run_not_found"
# Error code: the run has ended already (finished, failed or launch_failed).
ERROR_RUN_NOT_ACTIVE: Final = "run_not_active"
# Error code: the run's pod request has an unknown outcome and its pod is not listed yet.
ERROR_LAUNCH_UNRESOLVED: Final = "launch_unresolved"
# Error code: a terminate or cancel was sent but the follow-up read does not show it done.
ERROR_STOP_UNVERIFIED: Final = "stop_unverified"
# Error code: Runpod does not know the pod or queued pod.
ERROR_POD_NOT_FOUND: Final = "pod_not_found"
# Monitoring (`refresh_status`, plan m5 §1 "Run deadline and wait", "Run objects").

# Seconds added to `MAX_RUNTIME_S` after the first `RUNNING` sighting for the desktop deadline.
DESKTOP_DEADLINE_MARGIN_S: Final = 600
# Worker state while the worker transcribes (the stage the app shows).
WORKER_TRANSCRIBING: Final = "transcribing"
# Worker state of a worker that is starting up (reading its plan); it reports `transcribing` before
# it loads the model, and names its first job (`current`) once the model is loaded, except for jobs
# restored from a backup, which it names before (the remaining time then starts early; rare).
WORKER_STARTING: Final = "starting"
# Worker state of a worker that finished every job it could.
WORKER_FINISHED: Final = "finished"
# Worker state of a worker that failed.
WORKER_FAILED: Final = "failed"
# Worker state a final run shows when its worker last reported `starting` or `transcribing`: the run
# ended (stopped, deadline, machine gone) before the worker reported its own end.
WORKER_STOPPED: Final = "stopped"
# Worker states of a worker still at work (a final run shows them as `WORKER_STOPPED`).
WORKING_STATES: Final = frozenset((WORKER_STARTING, WORKER_TRANSCRIBING))
# Batch phase whose `_done.json` and job results `refresh_status` looks for.
READY_PHASE: Final = "ready"
# Batch phase a `ready` batch moves to once its `_done.json` is there.
TRANSCRIBED_PHASE: Final = "transcribed"
# Job status of a transcribe job whose result reports a failure (or could not be read in time).
JOB_FAILED: Final = "failed"
# Failure reason of a job whose result JSON could not be read once its batch had `_done.json`.
UNREADABLE_RESULT_ERROR: Final = "unreadable result"
# Failure reason of a job that has no result JSON although its batch has `_done.json`.
MISSING_RESULT_ERROR: Final = "missing result"
# Code of `UNREADABLE_RESULT_ERROR`.
UNREADABLE_RESULT_CODE: Final = "result_unreadable"
# Code of `MISSING_RESULT_ERROR`.
MISSING_RESULT_CODE: Final = "result_missing"
# Kind of the jobs the worker runs.
TRANSCRIBE_KIND: Final = "transcribe"
# Suffix of a job's result JSON (its "done" marker).
RESULT_SUFFIX: Final = ".json"
# Name of a run's worker log in the user log dir, kept after `runs/<run_id>/` is deleted.
WORKER_LOG_NAME: Final = "worker-{run_id}.log"
# Name of a further worker log of the run (collected again after a straggler; first number 2).
WORKER_LOG_EXTRA_NAME: Final = "worker-{run_id}-{number}.log"
# Number of the first further worker log of a run.
FIRST_EXTRA_LOG_NUMBER: Final = 2
# Prefix of the temp file a worker log is written to before it is published (by run id).
WORKER_LOG_TEMP_PREFIX: Final = ".worker-{run_id}-"
# Suffix of that temp file (never matches a kept log's name).
WORKER_LOG_TEMP_SUFFIX: Final = ".part"
# Permissions of a worker log created without a hard link (POSIX; like the temp file's).
WORKER_LOG_FILE_MODE: Final = 0o600
# Flags of that exclusive create for writing: it fails with `FileExistsError` on a taken name.
WORKER_LOG_CREATE_FLAGS: Final = os.O_CREAT | os.O_EXCL | os.O_WRONLY
# Decimals of the cost so far (dollars).
COST_SO_FAR_DECIMALS: Final = 2
# Decimals of a run's `progress_fraction` (rounded down, so 1 means every followed job is done).
PROGRESS_FRACTION_DECIMALS: Final = 4
# Job statuses whose processing time measures the worker's pace (a failed job may have taken none).
PACED_JOB_STATUSES: Final = frozenset(("ok", "no_speech"))

# Error code: the pod or queued pod is not one of the app's (`transcribe-ui-*`).
ERROR_NOT_APP_POD: Final = "not_an_app_pod"
# Error code: a cloud cleanup of a batch was interrupted, so no worker may start until it is repeated.
ERROR_CLEANUP_PENDING: Final = "cleanup_pending"
# JSON path of a batch's interrupted cleanup in its batch payload (its `cleanup_pending`).
CLEANUP_PENDING_PATH: Final = "$.cleanup_pending"
# Longest span a run lease can count after its R2 write: the longest wait for a machine, the
# longest runtime, the pod name deadline's margin and the heartbeat's clock margin.
LEASE_MAX_SPAN_S: Final = WAIT_MAX_S + MAX_RUNTIME_CAP_S + NAME_DEADLINE_MARGIN_S + HEARTBEAT_MARGIN_S
# Activity status of a run lease that counts and can be read.
LEASE_LIVE: Final = "live"
# Content type of a run lease object.
LEASE_CONTENT_TYPE: Final = "application/json"

# Pricing log (plans/secure-gpus.md §8): one line per launch step and one summary per collected run.

# Prefix of the log line of one pod request of a launch (grep-able).
LAUNCH_STEP_PREFIX: Final = "launch step:"
# Prefix of a run's one-line pricing summary (grep-able; the worker logs one with the same prefix and `run_id`).
PRICING_PREFIX: Final = "pricing summary:"
# Characters that make a value of those lines quoted (with any white space).
PRICING_QUOTED_CHARS: Final = frozenset('"=\\')
# Value of an unknown figure in those lines.
PRICING_UNKNOWN: Final = "unknown"
# The run payload's fields of the machine's facts (the price Runpod bills included).
FACT_FIELDS: Final = ("gpu_type_id", "cuda_version", "data_center_id", "pod_price_per_hour_usd")
# Those only a read of the running pod gives for sure (the host's; the answer to a create or a list item may lack them).
HOST_FACT_FIELDS: Final = ("gpu_type_id", "cuda_version", "data_center_id")
# Reads by id of a running run's pod for the host facts its list item lacks, at most (each read,
# failed or not, counts: a pod whose reads never carry them costs a few requests, not one per refresh).
POD_FACT_READS_MAX: Final = 3
# Decimals of the cost in the pricing summary (finer than the cost so far shown, for refining prices).
SUMMARY_COST_DECIMALS: Final = 4

# A multi-queue run's claim and its releases (plans/secure-gpus.md §5a).

# Reason of a release the desktop makes for a claimant that died before it was ready.
RELEASE_DIED: Final = "died"
# The error of that release's status.
RELEASE_DIED_ERROR: Final = "the machine stopped before it was ready"
# Content type of a release report the desktop writes.
RELEASE_REPORT_CONTENT_TYPE: Final = "application/json"
# Content type of a released log the desktop copies (the worker's log content type).
RELEASE_LOG_CONTENT_TYPE: Final = "application/x-ndjson; charset=utf-8"
# The run payload's fields of the pod it follows, with their reset values: reset when the run
# follows another pod (its claimant, or none after a release); the caller sets the pod id.
PER_POD_RESET: Final = MappingProxyType(
    {
        "gpu_type_id": None,
        "cuda_version": None,
        "data_center_id": None,
        "pod_price_per_hour_usd": None,
        "pod_fact_reads": 0,
        "first_running_at": None,
        "refreshed_before_running_at": None,
        "pod_created_at": None,
        "pod_deployed_at": None,
        "pod_status": None,
        "price_per_hour_usd": None,
        "pod_seen": False,
    },
)
# Prefix of the log line of a loser pod of a multi-queue run (grep-able; the pricing log, §8).
LOSER_POD_PREFIX: Final = "loser pod:"
# Start-up time of a loser pod until it loses the claim and ends itself (the image pull and the
# container start, about 4 min 17 s in the A5000 run, then the lease read and the claim), in
# seconds: the overall cost range's high end adds it for each checked GPU but the cheapest.
LOSER_STARTUP_S: Final = 300
# Name of a run's GPU report in the user log dir (one per released or failed pod).
GPU_REPORT_NAME: Final = "gpu-report-{run_id}-{pod_id}.txt"
# Prefix of the temp file a GPU report is written to before it is published.
GPU_REPORT_TEMP_PREFIX: Final = ".gpu-report-{run_id}-"
# A pod id that may go into a local file name: letters and digits only, at most 64 (as a claim's;
# matched whole), so a file name never grows too long for the file system.
REPORT_POD_ID_PATTERN: Final = r"[A-Za-z0-9]{1,64}"
# Prefix of the app log's line that points to a kept GPU report.
GPU_REPORT_POINTER: Final = "gpu report:"
# What a GPU without a known name is called in the logs and reports.
UNKNOWN_GPU_TEXT: Final = "an unknown GPU"
# Unicode categories stripped from the worker-supplied texts of a GPU report: control characters
# (`Cc`, line breaks included), format characters (`Cf`: the bidi controls and other invisible ones)
# and the Unicode line and paragraph separators.
STRIPPED_CATEGORIES: Final = frozenset(("Cc", "Cf", "Zl", "Zp"))
# Stage prefix of a diagnostic from a GPU self-test step (its reason is then `self_test`).
SELF_TEST_STAGE_PREFIX: Final = "self_test"
# Reason of a single pod's GPU report whose self-test failed.
SELF_TEST_REASON: Final = "self_test"
# Reason of a single pod's GPU report whose engine could not start (a model load, or an unknown stage).
ENGINE_START_REASON: Final = "engine_start"
# The least span of a status the desktop builds for a released claimant (its deadline must follow its start).
MIN_STATUS_SPAN_S: Final = 1
