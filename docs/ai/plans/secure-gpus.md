# Plan: several GPU types on Secure Cloud

One of the architect's three plans (`docs/human/requirements.md` "Cloud GPU types and Community
Cloud"; the others, general S3 compatibility and `plans/community-cloud.md`, are deferred).
Today the app requests exactly one GPU type, `NVIDIA RTX A5000` (`runs/constants.py`
`GPU_TYPE_ID`), on Secure Cloud (`POD_CLOUD`), and the catalog of 2026-11-30 morning showed no
free A5000 there. This plan replaces the single type with seven candidate GPU types on Secure
Cloud, chosen with checkboxes in the start dialog, and adds a pricing log so prices and speeds
can be refined.

The architect's decisions (requirements "Cloud GPU types and Community Cloud", 2026-11-30):
Secure Cloud only (A38); the top seven of the cost list go into the app (A35); all are
selectable at once (A37); a selection more than 30% above the cheapest asks back; the log
collects what refines the pricing; later, every GPU from the catalog API with its availability
(§11). When no checked GPU can start at once, every checked GPU is queued and the first pod to
start claims the run (part A3b, §5a).

The design it builds on: `architecture.md` §3.7 (launch, plan and estimate, resolving and
cancelling runs, monitoring and the remaining time), §5 (worker image, pipeline, phase log),
`research/runpod.md` §1, §2, §12 (one GPU type per create, catalog, cloud tiers, the image's
GPU support) and `research/runpod-run-2026-11-30.md` (the measured pace on the A5000).

Nothing in this plan starts anything on Runpod; the measurements below come from the
architect's approved runs.

## 1. Facts the plan rests on

- A pod create takes one GPU type. v2 has no list and no fallback ("This endpoint places one
  specific GPU type ... it does not fall back to a different GPU"). Pools are for serverless
  only. Runpod's own pattern is one create per candidate, in order of preference
  (`research/runpod.md` §12).
- `queue` (deploy when available) belongs to one create, so to one GPU type, and to Secure
  Cloud only.
- Measured on the A5000 (normal mode): about 33.8 times real time. A 59.5 h run took about 113
  min of pod time (start-up about 4.3 min, transcription 108.6 min), so about $0.51 at $0.27/h.
- GPU memory: the architect saw about 4 GB of VRAM in use during the work on the A5000
  (requirements, A37). The smallest candidate has 16 GB.
- Only the A5000's speed is measured. The others' speed factors come from Runpod's article or
  are derived (`docs/gpus.md`, §2).

## 2. The candidates

Seven GPU types, all on Secure Cloud, all offered from the start (A37). Catalog read of
2026-11-30 (`research/runpod.md` §12); speed factors relative to the A5000 from `docs/gpus.md`
(2026-11-30); in the order of §7:

- **RTX A4500**: id `NVIDIA RTX A4500`; 20 GB; Ampere, sm_86; pool `AMPERE_16`; Secure
  `maxCount` 4; hosts on CUDA 12.4, 12.8, 13.0, 13.2; $0.25/h; speed factor about 0.93
  (derived).
- **RTX A5000**: id `NVIDIA RTX A5000`; 24 GB; Ampere, sm_86; `AMPERE_24`; `maxCount` 10; CUDA
  12.4, 12.8, 13.0, 13.1, 13.2; $0.27/h; 1.00 (measured).
- **RTX A4000**: id `NVIDIA RTX A4000`; 16 GB; Ampere, sm_86; `AMPERE_16`; `maxCount` 8; CUDA
  12.4, 12.6, 13.0, 13.1, 13.2; $0.25/h; 0.86 (article).
- **RTX 4000 Ada**: id `NVIDIA RTX 4000 Ada Generation`; 20 GB; Ada, sm_89; `AMPERE_16`;
  `maxCount` 8; CUDA 12.7, 12.8, 13.2; $0.28/h; about 0.80 (derived from the L4).
- **RTX 3090**: id `NVIDIA GeForce RTX 3090`; 24 GB; Ampere, sm_86; `AMPERE_24`; `maxCount` 8;
  CUDA 12.4, 12.5, 12.7, 12.8, 12.9, 13.0, 13.2; $0.50/h; 0.97 (article). The catalog's
  `NVIDIA GeForce RTX 3090 Ti` is Community only.
- **RTX PRO 4500**: id `NVIDIA RTX PRO 4500 Blackwell`; 32 GB; Blackwell, sm_120;
  `BLACKWELL_32`; `maxCount` 8; CUDA 13.2 only; $0.72/h; about 1.00 (derived). The catalog
  also lists `NVIDIA RTX PRO 4500 Blackwell Server Edition` (same price and pool); it is not a
  candidate (§11 lists every type).
- **RTX 4090**: id `NVIDIA GeForce RTX 4090`; 24 GB; Ada, sm_89; `ADA_24`; `maxCount` 8; CUDA
  12.2 to 13.4; $0.89/h; 1.02 (article).

The list's form:

- Each entry has the GPU type id, a display name, its memory (GB), a speed factor (relative to
  the A5000) and whether that factor is measured, and a fallback price. All entries are Secure
  Cloud; there is no `enabled` flag.
- The default list lives in `runs/constants.py`. The launch, the plan and the remaining time get
  it injected through the backend's Runpod port (`api/ports.py`), so tests pass their own list
  instead of patching a module constant.
- The speed factors are taken from `docs/gpus.md`, the user page of expected speed per GPU
  (Runpod's article "best GPU for Whisper" and the app's own measurements; a measured value wins
  over the article's; a derived figure is the least certain). The figures above are its values
  of 2026-11-30; part A3 takes the constants from `docs/gpus.md` as it stands then, and every
  measurement updates both (A5). The constants' comments name `docs/gpus.md` and the date.
  Each entry's `speed_source` says where its factor comes from: `measured` (the app's own runs;
  today only the A5000's), `article` (Runpod's article, measured on its own set-up) or
  `derived` (estimated from similar GPUs, "derived, rough estimate" in `docs/gpus.md`). Only
  `measured` counts as measured; the dialog marks the other two, `derived` more strongly (§7).
- The fallback prices are the catalog's Secure prices of 2026-11-30, dated in their comments.
  The catalog's price wins at runtime (§7 "Prices").
- The list's order is not the launch order. Each plan orders the candidates by their cost per
  100 h of audio, cheapest first (§7), and the launch follows that order (§5). With the figures
  above: A4500 $0.836, A5000 $0.842, A4000 $0.90, 4000 Ada $1.08, 3090 $1.60, PRO 4500 $2.24,
  4090 $2.72.
- Pool against type: a pod cannot request a pool (`AMPERE_16`), and one pool holds cards of
  different speed, so the list names types.

## 3. VRAM

- The worker runs `large-v3` fp16 at batch 16 (`engine/constants.py` `BATCH_SIZE`) with one
  wav2vec2-large alignment model. The architect saw about 4 GB in use during the A5000 run
  (normal mode). Careful mode runs batch 1 (architecture §5.3); [I] its peak is lower.
- The tightest candidate is the RTX A4000 with 16 GB, about four times that figure. So there is
  no memory gate: every candidate is offered from part A3 on, with batch 16, and no per-GPU
  batch size.
- Part A1 (built) logs the device's memory peak per job (`engine phases:`) and per mode in the
  run's `pricing summary:` (§8), for diagnostics and pricing, not as a gate. A peak near a
  candidate's memory would be a reason for a per-GPU batch size later.
- If a run still runs out of GPU memory on a candidate: each job's engine error fails only that
  job (architecture §5.3), so every job of the run may fail one by one. The pod then ends as
  usual, the user pays the start-up and the time used, and Retry runs the jobs again (with that
  GPU unchecked, on another type).

## 4. CUDA and the worker image

The image: `nvidia/cuda:12.8.1-base-ubuntu24.04`; torch 2.8.0+cu128 (the `pytorch-cu128`
index); CTranslate2 4.9.1 (`uv.lock`; `apps/worker/pyproject.toml` allows `>=4.5,<5`); cuBLAS
12.8.4 and cuDNN 9.10.2 from the torch wheels; compute type `float16`
(`engine/constants.py`). Sources in `research/runpod.md` §12 "The worker image and the GPU
generations".

Per architecture:

- **Ampere, sm_86** (A5000, A4500, A4000, 3090): what the image runs today.
- **Ada, sm_89** (4000 Ada, 4090): torch's cu128 wheels and CTranslate2's wheels carry sm_86
  code, which runs on sm_89 (the same major architecture). Fine with today's image.
- **Blackwell, sm_120** (PRO 4500):
  - torch's cu128 wheels include sm_120 kernels [I, from PyTorch forum answers seen in search
    results: every CUDA 12.8 binary since 2.7 supports sm_120; not checked on the 2.8.0 wheel].
  - CTranslate2's CUDA 12 wheels are built with CUDA 12.8 for
    `53-real;60-real;61-real;70-real;75-real;80-real;86;100-real;120-real` [V, its build script
    at v4.9.1]; its changelog adds the Blackwell targets in 4.9.1, so older versions have no
    sm_120 code.
  - CTranslate2 disables INT8 on sm_120; the worker uses `float16`, so that does not matter.
  - [I] cuBLAS 12.8 and cuDNN 9.10 support Blackwell (cuDNN since 9.7).
  - So the PRO 4500 should work with today's image, without a change to its base or stack. It
    is not run yet [I]. One safeguard: part A1 raises the worker's floor to
    `ctranslate2>=4.9.1,<5` (with the lock's `requires-dist` refreshed and the worker image
    republished), so a later re-lock cannot fall back to a version without Blackwell code.
  - Its hosts report only CUDA 13.2 (the driver), so it also depends on the CUDA 12.8 image
    running on a 13.x driver (`research/runpod.md` "Items to test" 4). [I] NVIDIA drivers run
    older CUDA runtimes, and the A5000 runs on 13.x hosts answer the same question.
  - If it fails anyway: today's engine start (`assert_gpu` and the model loads,
    `engine/whisperx_engine.py`) runs no GPU kernel, so a missing kernel image would only
    appear in each job's engine step, and every job would fail one by one, each as a result.
    So A1 adds a GPU self-test at the engine's start (below), which turns it into a failed
    engine start: the run stops before its first job with a clear log line, the user pays the
    start-up and unchecks the PRO 4500. A5 records the first PRO 4500 run.
- The GPU self-test (part A1): after the models are loaded, in the engine process, the engine
  runs one short Whisper decode on one second of silence (`WhisperModel.transcribe` directly,
  without the VAD, greedy, the generator consumed) and one small torch operation on the device
  followed by `torch.cuda.synchronize()`. That exercises CTranslate2's and torch's kernels on
  this GPU. A failure fails the engine start (`engine/host.py`), so `EngineProcess.start` raises
  `EngineStartError` and the run stops (`pipeline/process.py`), with the log line "GPU
  self-test failed on {GPU name} (sm_{cc}) after {s} s: {error}; the image may not support this
  GPU". The image smoke test checks the self-test's call options against the installed
  faster-whisper on the CPU. Its
  cost: [I] about 1–3 s of pod time per run (one 30 s encoder window and a few decoder steps);
  the log line gives its time.
- `minCudaVersion: "12.8"` for every candidate (the image's CUDA). Every candidate has 12.8 or
  newer hosts; the PRO 4500's are 13.2 only.
- In the catalog reads, mostly 13.x hosts had capacity (A5000 13.2, A4500 13.0, 4090 13.2,
  3090 13.0). A2 records the pod's `cudaVersion` and A1 the driver's version, so the next run
  answers item 4.

## 5. How the launch picks

The lease (`runs/<run_id>/launch.json`) is written once, before the sequence, as today. Then
the launch makes one create per checked candidate (§7), all with the run's pod name, in the
plan's order (cheapest first):

1. Each checked candidate in order, without `queue` (an immediate try). With only one checked
   candidate (the cheapest) this step is skipped: the queued create below tries it first
   anyway.
2. Last, with `queue: {expiresAt}`, the first checked candidate whose immediate step was not
   answered `403` (no access to that GPU's pool), so the run never waits for a pool the key may
   not use; normally that is the cheapest again, today's request. With every checked candidate
   answered `403`, the cheapest (its `403` then gives the key code, below). It again tries to
   deploy first, and queues only on a capacity failure.

With all seven checked and today's figures that is A4500, A5000, A4000, 4000 Ada, 3090, PRO
4500, 4090, then the queued A4500: eight creates. With only the cheapest checked (the default),
the sequence is a single queued create, today's request with the cheapest's `gpu.id` (with
today's figures the A4500, no longer the A5000). An unchecked candidate is never tried.

The queue's `expiresAt`:

- It is the launch's, computed once at the start as today. The pod name's deadline rests on it,
  so it is never moved later.
- The earlier steps shorten the wait the user chose. Normally that is by seconds, but slow
  creates can use up to the sequence budget below (4 min).
- Each attempt's body is built when it is sent (`runs/creating.py` `StepBody`, through the
  client's per-attempt body): an attempt of the last step sent with less than 60 s of it left
  (`QUEUE_MIN_LEFT_S`; after 429 retries of up to 4 min) goes without `queue` (an immediate try
  only). So it is never sent in the past. The step's record keeps whether its last attempt
  carried `queue`.
- With the shortest wait (5 min, `WAIT_MIN_S`), a sequence that used most of its budget
  therefore may send its last attempts without `queue`. With a normal, seconds-long sequence
  the queue is sent as today.

The sequence budget:

- The budget starts on this computer's clock just before `write_lease`.
- No step starts more than `LAUNCH_SEQUENCE_BUDGET_S` (240 s) after that.
- No immediate step starts more than `IMMEDIATE_STEPS_BUDGET_S` (120 s) after that. Once that
  share is spent, the remaining immediate steps are skipped and the sequence goes straight to
  the queued step, which may still start until 240 s. With up to seven immediate tries, slow
  creates (429s and their waits) could otherwise spend the whole budget on the dearer GPUs and
  skip the queued cheapest, the only step that waits for the user.
- A step that the budget no longer allows is not sent. When the queued step itself is not
  allowed, the last answer received is mapped as the last step's: a `400` or `429` gives
  `launch_refused` with its status, a `403` the key code. Nothing was created, the run ends
  `launch_failed`, and the user starts again. In normal operation the whole sequence takes
  seconds (each refusal is one short request).
- The immediate share does not protect the queued step against one slow create: a step started
  just before 120 s can take up to `CREATE_BOUND_S` (440 s) with 429 waits, so the queued step
  would start after 240 s and is not sent (the outcome above). That needs a rate limit lasting
  minutes, and it is accepted as rare.
- The budget can already be spent before step 1, after a slow lease write or a slow
  `concurrent_leases` listing (`runs/starting.py`). Then nothing is sent: the run ends
  `launch_failed` with `posted` false, and the answer is a new code, `launch_too_slow` ("the
  start took too long; nothing was created; start again").

The lease window:

- The invariant: the last create is sent early enough that its pod (or queued pod) is listed by
  Runpod before the run's lease lapses on other computers.
  - The lease is written once, before the sequence. Another computer drops a lease older than
    its window, measured from R2's write time, when no live Runpod entry names the run
    (`runs/leases.py` `LAUNCH_SETTLE`).
  - Until a create succeeds and the lists show its result, no entry names the run. The list
    lag after a create is real: architecture §3.7 waits `LAUNCH_SETTLE_S` (600 s) before an
    empty lookup counts.
- One create's bound, derived from the Runpod client's constants (`runpod/constants.py`) and
  kept as `CREATE_BOUND_S`:
  `MAX_ATTEMPTS × (CONNECT_TIMEOUT_S + READ_TIMEOUT_S) + (MAX_ATTEMPTS − 1) × RETRY_AFTER_MAX_S`
  = 5 × (10 + 30) + 4 × 60 = 440 s. (The backoff, at most `RETRY_MAX_DELAY_S` 30 s, is below
  `RETRY_AFTER_MAX_S`. A sent request that timed out is ambiguous and ends the sequence.)
  - It is a bound for normal operation, not a hard one: httpx's read timeout runs between
    received bytes, not over the whole answer, and the client's write and pool timeouts are 30
    s too (`runpod/session.py`, `httpx.Timeout(read, connect=...)`), with a pool timeout
    retried. An answer trickling in byte by byte could take longer. That is accepted as rare;
    the flow test below checks the bound with the client's maximal 429 waits.
- The bound does not depend on the number of steps: whichever step is last starts at most
  `LAUNCH_SEQUENCE_BUDGET_S` after the budget started and ends at most `CREATE_BOUND_S` later,
  so the last create is sent at most 240 + 440 = 680 s after the budget started, with two
  steps or eight.
- Its result needs up to `LAUNCH_SETTLE_S` of list lag. On top of that, `HEARTBEAT_MARGIN_S`
  (300 s) covers the clock difference between this computer and R2's write time.
- The window today is `LAUNCH_SETTLE_S` + `HEARTBEAT_MARGIN_S` = 900 s, which would leave only
  220 s for the lag after a late create. A3 derives the window in `runs/leases.py` as
  `LAUNCH_SETTLE_S + LAUNCH_SEQUENCE_BUDGET_S + CREATE_BOUND_S + HEARTBEAT_MARGIN_S`
  = 600 + 240 + 440 + 300 = 1580 s (about 26 min).
  - The cost: the lease of a launch that died before creating anything blocks other computers'
    starts about 11 min longer than today (26 instead of 15 min). That is rare, and the block
    names the run.
  - The alternative, keeping 900 s and accepting the shrunken lag allowance, risks a second
    worker on another computer; it is not taken.
- A flow test checks the bound rather than restating the formula: on an injected clock, every
  step of an all-checked launch answers `429` with the largest `Retry-After` until its retries
  run out, and a step starts as late as the budget allows. The test asserts that the last send
  happens at most the lease window − `LAUNCH_SETTLE_S` − `HEARTBEAT_MARGIN_S` after the budget
  started, so a later change to the timeouts, attempts or budgets cannot silently break it.
- `runs/activity.py`'s docstring says `LAUNCH_SETTLE_S` alone for the lease window; A3 corrects
  it.

Outcomes per step:

- A `201` ends the sequence (`outcome` `pod`). A `202` on the last step is today's `queued`.
- A `400` (a rule or no capacity: indistinguishable, `research/runpod.md` §12) or a `403` (no
  access to that GPU's pool) on a step before the last goes on to the next step.
- A `429` that is still there after the client's retries, on an immediate step, skips the
  remaining immediate steps: the sequence goes straight to the queued step, under the same
  budget rules (the rate limit may have passed by then, and the queued step is the one that
  waits). A `429` on the queued step itself is final and mapped as today.
- The last step's answer is mapped exactly as today (`runs/errors.py` `launch_refusal`):
  - `401`, `403` and a failed connection give the key and reachability codes (`403`:
    `runpod_key_missing_scope`);
  - any other `4xx` gives `launch_refused` with the HTTP status.
  So a key without pod write access, which gets `403` on every step, still ends with the key
  code. So does a plan without deploy-when-available, which gets `403` on the queued step.
- On a step before the last, any other answer stops the sequence and is mapped as today. That
  includes `401`, a failed connection, `402` (no balance), `409` (account limits or a full
  queue), `413`, `422`, and every other `4xx`.
- An ambiguous create (`AmbiguousCreateError`) on any step stops the sequence. That covers a
  timeout, a dropped connection and a `5xx`. Runpod's sample retries a `5xx` on the same
  candidate, but a create `5xx` stays ambiguous here as today (architecture §3.7, plans/m5.md
  §1 "Create calls are never re-sent"). Nothing more is sent, and the run is resolved by its
  name as today (adopt, `unconfirmed`, the settle rule). A second create after an ambiguous one
  could make two pods.
- A cancel between steps is a cancel before sending: the run becomes `launch_failed`, as today.
  The client checks the request's cancel token before every attempt (`runpod/session.py`,
  `timing.stopped()`).
- `sending_at` is written before every attempt and `posted_at` after it. A crash between steps
  leaves the run `launching`. A crash right after a `201` does too. `resolve_launching` settles
  it from the latest `sending_at`: it adopts a pod or queued pod that any step made (all carry
  the run's name), else the run is `launch_failed` after the settle time and two empty
  lookups.
- The payload keeps each step's GPU, price and HTTP status (`launch_attempts`, §8), for the log
  and support.
- The runs lock is held for the whole sequence, as today: at most `LAUNCH_SEQUENCE_BUDGET_S` +
  `CREATE_BOUND_S` (680 s, about 11 min) after the lease write, normally seconds. Requests
  that need the lock wait meanwhile.
- The pod name's deadline does not change: every step uses the launch's `expiresAt`, so a pod
  that starts at an immediate step gets the same, later-than-needed deadline as today's
  immediate deploy.
- The bodies of all steps are identical except `gpu.id` and, on the last step only, `queue`.

Rejected alternatives:

- One queued pod per GPU type, without more: two may deploy (two workers, double bill), against
  the single-worker rule. Part A3b (§5a) takes it up with a claim: the first pod to start owns
  the run, and the others end themselves before any work.
- Retrying the other GPUs from the desktop while the cheapest waits in the queue: a queued pod
  that deploys during that create gives two pods. It needs a "stop the other" path and works
  only while the app is open. It could come later if waits stay long (§12).
- Queuing another type instead, or whichever type the catalog shows more of: the catalog is a
  sample and reserves nothing.
- Ordering by the catalog's availability: the catalog is a sample and reserves nothing. The
  order follows the cost per 100 h only (§7).

## 5a. Queue on every checked GPU; the first to start claims the run (part A3b)

The architect's question (requirements "Cloud GPU types and Community Cloud", 2026-11-30): when
no checked GPU can start at once, queue all of them (deploy when available), and let the first
machine that starts claim the job atomically. Two pods may still deploy, but only the one that
holds the claim works; the others end themselves before any work. With only the cheapest
checked (the default), nothing changes: one queued create, as in A3.

Terms used below:

- A *multi-queue run* (payload `handoff: true`) is one whose round 2 runs with more than one
  checked GPU, so it plans more than one queued create. This is known before the first round-2
  send: every round-2 body then carries the env `TRANSCRIBE_HANDOFF=true`, and `handoff` is
  recorded in the same write as the first round-2 `sending_at` (`creating.py`
  `_record_sending`), before that create is sent. So the body flag and the payload always
  agree, also for a flagged pod that ends up alone (a `201` on the first round-2 create, a
  `409` or the budget after one `202`, an ambiguous create, a crash after the send). A round-1
  pod, a single queued create and every A3 launch carry neither. Every rule of this section
  that differs from today applies only to multi-queue runs.
- The *claimant* is the pod `claim.json` names.
- The claimant is *settled* once a `status.json` whose `pod_id` is the claimant's shows
  `engine_ready` (set after the GPU self-test passed) or a final state (`finished` or
  `failed`); a status of another pod never settles it. Before that it may still give the run
  back (a *release*), so the other queued pods are kept for the hand-off; after it they are
  stopped, by the owner pod and by the desktop alike (A39 (e): cancel after the self-test).

The guarantees: never two workers (the claim), no pod billing unseen (every pod and queued pod
carries the run's name and the run stays open while any of them may run), and no lost
hand-off (a claimant that fails on its GPU, or dies, before it is settled releases the run to
the queued pods still waiting).

### Rounds

- **Round 1** is A3's immediate steps, unchanged: each checked candidate in the plan's order,
  without `queue`; a `201` ends the sequence (§5). It is skipped with only the cheapest checked,
  as in A3.
- **Round 2**, when round 1 placed nothing: one create with `queue: {expiresAt}` per checked
  candidate, in the plan's order (cheapest first), instead of only the cheapest. Every create
  carries the run's pod name and the launch's `expiresAt`, so all share one name deadline. The
  bodies differ only in `gpu.id` (all carry `TRANSCRIBE_HANDOFF=true` in a multi-queue run);
  A3's rule that an attempt with less than 60 s of the wait left goes without `queue` applies to
  each create's attempts. A candidate whose round-1 create was answered `403` (no access to its
  pool) is left out of round 2, as A3's queued step skips it (§5); with every one answered so,
  round 2 is the cheapest alone (its `403` then gives the key code).
- A queued create tries to deploy first (`research/runpod.md` §2), so a round-2 create may
  answer `201`. That ends the sequence (`outcome` `pod`). The queued pods round 2 made before it
  stay recorded and are handled by the refresh like any other: kept until the claimant is
  settled, then stopped. So one rule covers both rounds.
- Per create in round 2:
  - `202`: the queued-pod id and its GPU are recorded (`launch_attempts` and the run's queued
    pods, in one write), and round 2 goes on;
  - `400` or `403`: the next create, as in round 1;
  - `409` (the account's queue is full, `research/runpod.md` §2) or a `429` still there after
    the client's retries: round 2 stops. With at least one `202` the run is `queued` on those
    GPUs (logged); without one, the answer is mapped as A3's last step;
  - an ambiguous create stops the sequence, as in A3; the lookup by name adopts every queued
    pod and pod under the run's name;
  - when every create of round 2 answers `400` or `403`, the last answer is mapped as A3's last
    step (`launch_refused`, or the key code for a `403`).
- The budget (§5) is unchanged: no create starts after `LAUNCH_SEQUENCE_BUDGET_S`, and the
  immediate share (`IMMEDIATE_STEPS_BUDGET_S`) now leaves room for all of round 2. A create the
  budget no longer allows is not sent; with at least one `202` the run is `queued` on those,
  else A3's mapping applies.
- The answer: `outcome` `queued` (or `pod`) with every queued pod (id and GPU type, in the
  plan's order); `queued_pod_id` stays the first one's.

### Only a claiming image

- Today the template `transcribe-ui-worker-schema-<major>` pins the rolling tag
  `schema-<major>` (`runpod/constants.py` `TEMPLATE_NAME`, `WORKER_IMAGE`). A host may hold an
  older image under that tag, and a desktop of A3 and one of A3b on the same account would
  share that template.
- The scheme: the worker's release workflow also pushes the tag
  `schema-<major>-claim` on every release, moved like `schema-<major>` (the claim is in every
  image from A3b on). A3b's desktop uses its own template,
  `transcribe-ui-worker-schema-<major>-claim`, pinning that tag. So:
  - no host can hold a non-claiming image under a tag first pushed with the claim;
  - the tag never goes stale: every later release moves it, and every later image claims;
  - an A3 desktop and an A3b desktop on one account keep their own templates and never mark
    each other's `outdated`;
  - the first A3b start finds its template `missing` and asks for the cloud setup, as a new
    major does today.
- With that, every pod of a multi-queue run claims. There is no fallback for a pod that does not
  claim.

### The worker

- The start, in `run_worker`, before `start_status` (the first `status.json`), the backup
  restore, the first log upload and the engine start (the model download and load):
  1. **The lease** (`runs/<run_id>/launch.json`, one `GET`). Missing: the run is over (its end
     deleted the lease, §3.9 "Lease removal"); the pod logs "run {run_id} is over" to the
     container log, writes nothing in R2 and exits `EXIT_CLAIM_LOST`. So a pod that starts after
     the run was final leaves no orphan objects (a `status.json` would count as activity,
     `runs/heartbeats.py`). Unreadable: today's `RunLeaseError` path, after the claim.
  2. **The claim**: a conditional put of `runs/<run_id>/claim.json` (`write_new`,
     `pipeline/storage.py`, `If-None-Match: *`; R2 supports it, and the desktop's
     `storage/r2.py` uses the same call). The object is a new contract `RunClaim`
     (`packages/contracts` `claims.py`, schema 1.3; with `schema_version` and `run_id`, like
     every stored object, so the reader checks it against its key): `pod_id` (the worker's
     `config.pod_id`, which is `RUNPOD_POD_ID` or `local` outside Runpod; non-empty,
     `[A-Za-z0-9]+`, so a malformed id fails the claim: `EXIT_FAILED`, nothing written), `gpu`
     (the NVML device name through A1's NVML reader, read in the worker's main process, since
     NVML opens no CUDA context; `unknown` without NVML, which every reader treats as a missing
     name: `RunClaim.gpu_name` is then None, and the worker logs "an unknown GPU") and
     `claimed_at` (the worker's clock, UTC).
- The put's answers:
  - `True`: this pod owns the run, logs "claimed run {run_id} on {gpu}" and goes on;
  - `False` (`412`) or an ambiguous error (a timeout, a `5xx` after botocore's retries, a
    dropped connection): the worker reads the claim. Its own `pod_id` means it owns the run
    (botocore retried a put whose first answer was lost, as `storage/r2.py` `write_new`
    documents, or Runpod restarted this pod's container, §5.2). Another pod's id, or an
    unreadable claim (invalid, another major), means the claim is lost. A missing claim (just
    released, or the run collected) sends it back to step 1.
  - Steps 1 and 2 repeat with backoff until `CLAIM_BUDGET_S` (300 s) after the first attempt;
    then the child logs "could not claim run {run_id}: R2 is unreachable", writes nothing more
    and exits `EXIT_FAILED`, and the entry ends the pod as for any failed run.
- A lost claim: the child logs "run {run_id} is claimed by pod {pod_id} ({gpu}) since
  {claimed_at}; this pod ({gpu}) ends itself" to the container log only (Runpod's console). It
  writes nothing in R2 or in its backup folder. It exits with the new `EXIT_CLAIM_LOST` (87, an
  otherwise unused code next to the existing 70, 124 and 143), and the entry, on exactly that
  code, terminates the pod at once (`entry/supervisor.py` `terminate_until_gone` with the
  pod-scoped key, `entry/pod_api.py`), even with `KEEP_POD_ALIVE`. Every other code keeps
  today's behaviour, so an unrelated failure still keeps a test pod.
- `RunStatus` gains `engine_ready` (default false; the same contracts minor), set once the
  engine is ready (models loaded, the GPU self-test passed, §4). A run whose every job is
  restored from backups never starts the engine; its final `finished` settles it.
- Every pod claims, also a round-1 pod and a run's single queued pod: one code path. Its cost:
  one lease `GET`, one conditional `PUT` and at most a few reads per pod.

### The release

The release gives the run back so that another queued pod can claim it. It has one definition
and two actors.

- What it does, in this order; every step is idempotent, so a release cut short is simply run
  again (by the worker's retry or by the desktop) and continues where it stopped:
  1. the claimant's release report is written to `runs/<run_id>/released-<pod_id>.json`, a
     new contract `RunRelease` (the same contracts minor): `claim` (the claimant's
     `RunClaim`: its pod id, GPU name and `claimed_at`), `reason` (`self_test`,
     `engine_start` or `died`) and `status`, the `failed` status with its error that
     `StatusReporter.finish` would have written. By the desktop (`reason` `died`): the claim
     from the run's recorded `claimed_*` fields, and the claimant's last `status.json` marked
     `failed` with "the machine stopped before it was ready", its `updated_at` the desktop's
     now; without any `status.json`, a status the desktop builds with the same error, the
     claimant's `pod_id`, `claimed_at` as its start, the desktop's now as `updated_at`, the
     run's name deadline and no jobs done. Its log goes to
     `runs/<run_id>/released-<pod_id>.log` (the worker copies its local log file, the desktop
     the run's `worker.log`). Both are written with the conditional put, so an existing one is
     never overwritten; a missing source (no log yet) is skipped. The next claimant writes
     `status.json` and `worker.log` anew;
  2. `status.json` is deleted, then `worker.log` (already missing: nothing to do), so a run
     that nothing takes over has no stale `worker.log` for collection to keep first; the
     released log holds it. Without `status.json` the run looks like a
     queued run that has not started: the lease keeps counting (`runs/leases.py` `_ended`
     sees no final or stale status) and no stale `failed` heartbeat counts
     (`runs/heartbeats.py`), so cleanup and the withdrawal keep protecting the batches, and no
     frontend shows the released pod's `failed`;
  3. last, `claim.json` is deleted, only when a read shows that it still names this claimant
     (`RunRelease` is `claims.py` too: `reason` and the diagnostic's `stage` are open sets of
     lower-case names, so a later value does not make the object unreadable).
     The claim can only be created, never replaced, so no other pod can have written it while
     it exists, and nobody can claim before this delete. The read and the delete are two
     calls (R2's `DeleteObject` honours no `If-Match`): only another releaser could delete the
     claim between them, so the desktop releases only a claimant verified gone, which no
     longer runs this step. Already missing: nothing to do.
- **By the worker**, only in a multi-queue run (`TRANSCRIBE_HANDOFF=true`), when the claimant
  fails on its GPU before it is settled: an engine start failure (a model load included) or a
  GPU self-test failure (the named risk of the PRO 4500). Every other run fails as today, with
  its final `failed` `status.json` and error text, since no queued pod could take over; so a
  single pod, and every A3 desktop that a claiming image reaches, see no change except the
  added diagnostic (below). Before step 1
  it stops the heartbeat thread and waits for its upload in flight; if that does not end
  within `THREAD_STOP_TIMEOUT_S`, it skips the release (a late heartbeat could otherwise
  recreate `status.json` after step 2), and the desktop's release below applies. The release
  path, skipped or failed included, never calls `StatusReporter.finish` (`pipeline/status.py`;
  `pipeline/ending.py` `close_run` releases instead): its final report is the released one, and a skipped or failed release
  leaves a non-final `status.json`, which the desktop reads as a dead claimant, never as a
  deliberate run-wide failure. It then exits `EXIT_FAILED` (the entry ends the pod; test mode
  keeps it, as today). Run-wide failures (an unreadable lease, a failed backup restore, R2
  failing) keep the claim: the run fails as today, since every other pod would fail the same
  way. The worker's `ObjectStore` (`pipeline/storage.py`) and its fake gain `delete`. The
  worker tries its release `RELEASE_ATTEMPTS` (3) times; it logs "releasing run {run_id} on
  {gpu}: {reason}" before step 1 (so the released log holds it) and "released run ..." after
  step 3.
- **By the desktop**, when the claimant died before it was settled and could not release
  itself (the child killed by its timeout or a signal, out of memory, a lost host, or the
  skipped release above): the claimant is verified gone (the `KnownPod` rules), its
  `status.json` is missing or neither final nor `engine_ready`, and a successor may still
  claim: a recorded queued pod still waits, or another pod of the run (not the claimant, not
  one that released the run) may still live, one that deployed while the claimant held the
  claim and is still starting, so the release lets it take over instead of losing it. A gone
  pod cannot write, so the desktop can do steps 1 to 3 safely. A claimant that wrote a final
  `failed` decided not to release (a run-wide failure): the run ends.
- With the app closed, only the worker's release can happen; a claimant that dies then leaves
  the run without a worker until the app's next refresh releases it (if a queued pod still
  waits) or ends it. A released run whose queued pods all ended without a claimant keeps its
  lease (no `status.json`) until the app ends the run or the lease's bound, as a queued run
  does today while the app is closed.

### The desktop

- What the run records: `queued_pods` in the payload (queued-pod id and GPU type id each, in
  the plan's order), written with each `202` in the same write as its `launch_attempts` entry;
  the paths that follow, stop and settle a queued pod take the list instead of the single
  `queued_pod_id`, which stays the first one's for the run list. `handoff` (a multi-queue
  run, written before the first round-2 send, as defined above). `claimed_pod_id`,
  `claimed_gpu` and `claimed_at`, optional, cleared by a release.
- **The refresh order** for a multi-queue run (`refreshing._refresh_run`): `follow_run` reads
  the pods and queued pods as today; then the claim step reads `claim.json` (`runs/worker.py`,
  one `GET`); only then come the gone check, the report read and the deadline
  (`past_deadline`, today computed before the report read, moves after the claim step). The
  pod read comes first, and a release deletes the claim before its pod ends, so a claim that
  still names a pod this refresh saw gone was not released: no second read is needed.
- **The claim step**:
  - A claim that cannot be read (R2 failure, unreadable): logged, and no gone, end or release
    decision for this run in this refresh; the deadline stop still applies.
  - A claim naming a pod: the run follows the claimant. Its id is used only when it is the
    `podId` of one of the run's recorded queued pods, or a pod listed under the run's name, or
    `GET /v2/pods/{id}` returns a pod with the run's name; otherwise it is logged and treated
    as an unreadable claim. A claimant read by id that later reads 404 is gone by the existing
    `KnownPod` rules (after `DEPLOY_SETTLE_S`), so a claimant that finished and left the pod
    list does not keep the run open.
  - The switch to the claimant, when the run followed another pod, resets every per-pod field:
    the facts (`FACT_FIELDS`, `pod_fact_reads`, as `pricing.switched_pod` does today) and also
    `first_running_at`, `refreshed_before_running_at`, `pod_created_at`, `pod_deployed_at`,
    `pod_status`, `price_per_hour_usd` and `pod_seen`; the claimant's reads fill them again
    (`following._sighting`). So the desktop deadline and the pricing summary's `pod_s` and
    `cost_usd` are the claimant's. The refresh that switches makes no gone, end or release
    decision for the run (its `gone` is about the old pod); those wait for the next refresh,
    which reads the claimant.
  - No claim: the run follows any deployed pod of it (today's rule) but is never ended by that
    pod being gone while a recorded queued pod still waits or another live pod carries its
    name; it follows that pod instead, or goes back to `queued` (clearing `pod_id`, `pod_seen`
    and the per-pod fields above, since `follow_run` follows queued pods only without a
    `pod_id`). It ends, as today, only when nothing of it is left. After a release it ends
    `failed` (`worker_failed`), not `queue_ended`, also when its queued pods then expire, with
    the last release's `status` as its worker's report: the release whose `claim.claimed_at`
    is the latest (a claim exists only after the previous one was deleted, so claims follow
    one another; equal times fall back to the pod id). Its pod is gone by then.
  - A gone claimant: the desktop's release (above) when its conditions hold, after which the
    "no claim" rule applies; otherwise the run ends as today (`end_run`).
- **The deadline**: until a claim is recorded, a multi-queue run uses the name deadline alone
  (the rule for a pod never seen running), since `first_running_at` may be another pod's; once
  recorded, the desktop deadline runs from the claimant's `first_running_at`.
- **Stopping the rest**: once the claimant is settled, the claimant itself cancels the other
  queued pods of the run ("The owner cancels the rest" below). The desktop is the backstop: it
  cancels every recorded queued pod still waiting and terminates every other live pod under the
  run's name, each verified (the queued-stop and `stopping.stop_named_pods` rules). Before that,
  nothing of the run is stopped: a pod deployed meanwhile either claims (after a release) or
  loses and ends itself. This uses a new `halting.cancel_losing_queue`, which, unlike
  `cancel_waiting_queue`, never re-points the run (no `on_deployed`): the run follows the
  claimant only.
- **The owner cancels the rest** (A39 (d), (e)). A claimant of a multi-queue run
  (`TRANSCRIBE_HANDOFF=true`) tries once to cancel the run's other queued pods, best effort,
  after its GPU self-test: once the heartbeat upload that carries `engine_ready` has completed,
  so the desktop sees the claimant settled too.
  - Strictly this run: it reads its own pod (`GET /v2/pods/{RUNPOD_POD_ID}`) for the run's pod
    name and goes on only when that name parses (`transcribe_contracts.pods.parse_pod_name`)
    and its run id equals `config.run_id`; a malformed name or another run's id cancels
    nothing (logged). It then lists `GET /v2/queued-pods`, following `pagination.nextCursor`
    within the budget, and cancels (`DELETE /v2/queued-pods/{id}`) only those whose name equals
    its own pod's name exactly, whose status is `QUEUED`, and whose `podId` is not its own. The
    worker does not know the desktop's records; the name, which carries the run id, is the
    run's identity. A pod or queued pod of another run on the same account (a later A29 run,
    another computer's run) has another name and is never touched. Deployed losers are not
    touched either: they end themselves at their claim.
  - It runs in a background thread, so transcription starts at once; the run's end
    (`pipeline/ending.py` `close_run`) waits for it at most until its budget ends. A queued create the launch sends after the pass (the
    launch's sequence may still be running) is left to the desktop's backstop and the
    reaper.
  - Every attempt is logged in `worker.log`: "cancelling queued pod {id} of run {run_id}:
    {outcome}" (`cancelled`, `refused` with the HTTP status, `failed` with the error code), and
    one line with the counts. Ids and statuses only, no response bodies.
  - It lives in the worker's child, in a new `pipeline/competitors.py`, which imports the
    entry's `entry/pod_api.ApiSession` rather than copying it: one implementation of the host
    check (the pod-scoped key sent only to `api.runpod.io`), the refused redirects and the
    error messages without request or response data. The import goes from the app to the
    entry, so the entry stays stdlib-only and imports no app module. Its budget is
    `COMPETITOR_CANCEL_BUDGET_S` (60 s); nothing it does fails the run.
  - Whether the pod-scoped key may read the pod and list and cancel queued pods is not
    verified (`research/runpod.md` "Items to test" 12). If it may not, the worker logs the
    refusal once ("the pod key may not cancel queued pods; the desktop does it") and goes on,
    and the desktop's cancel above and the reaper do it as before.
- **The end**: the run becomes final only while no recorded queued pod can still deploy and no
  live pod carries its name (today's invariant, over all of them). So `end_run`, the deadline
  stop (`halting.stop_run`) and `cancel_worker` first stop the rest as above; an unverified
  stop keeps the run open with `stop_unverified`.
- **The user's stops of one entry** (`terminate_pod`, `cancel_queued_pod`,
  `straggler_stops._follow_other_named`): stopping one queued pod or a loser removes it; the run
  stays open while another recorded queued pod waits or a live pod carries its name. Stopping
  the claimant before it is settled makes it a gone claimant: the desktop's release applies.
  Stopping one queued pod never looks pods up by the run's name after the cancel (that would
  find the claimant); a queued pod gone after it counts as cancelled by the settle rule, kept on
  its entry. `cancel_worker` stops the whole run, also the queued pods listed under its name that
  it has not recorded (a create whose answer was lost).
- Unchanged, because every pod and queued pod carries the run's name:
  - the activity check (`check_activity`): Start stays refused while any of them waits, and
    the refusal names the run;
  - `may_still_run` and the 1580 s lease window: a lease older than the window stays live while
    any of them is listed, and the window bounds the last create's send whatever the number of
    creates (§5);
  - the reaper (`reaper.yml`): it cancels each `QUEUED` queued pod and terminates each pod past
    the shared name deadline; the queues expire long before that.
- Resolving (`resolve_launching`, and the launch's lookup after an ambiguous create): every
  queued pod listed under the run's name is adopted, not only one; a pod under the name wins,
  as today.
- `reconcile_cloud` (`runs/reconcile.py`, `runs/entries.py`): a live pod or queued pod under the
  name of an open run is an entry of that run (`role` `current`); after the run's end they are
  stragglers, as today.
- Collection (`runs/collect.py`, `runs/lingering.py`): `straggler_listed` also excludes every
  recorded queued pod (their end is verified by the end path) and still waits for any other
  live pod or queued pod under the name. It deletes `claim.json` last (after the listing's
  other objects), so a pod that started meanwhile finds no lease and writes nothing. The
  `released-` listing and its records run before that delete loop (`collect.py`). The released
  logs keep `worker_logs.py`'s numbering: the run's `worker.log` first (`worker-<run_id>.log`,
  the one the **Worker log** button opens), then each `released-<pod_id>.log` in claim order
  through `keep_log` (`worker-<run_id>-<n>.log` from 2, with its same-bytes rule); no pod id
  goes into a log's name. A run that ended with no `worker.log` (nothing took over) keeps its
  last release's log first, under the plain name `worker-<run_id>.log`, then the others in
  claim order as `-<n>`; a retried collection keeps nothing twice (the same-bytes rule).
- The Cloud page and the CLI: `RunProgress.queued_gpu_names`, the display names of the queued
  pods still waiting, in the plan's order. The run panel (A4) shows "Waiting for a machine:
  queued on 3 GPU types (RTX A4500, RTX A5000, RTX A4000)"; with one, today's text.
- The pricing and attempt log (§8): each queued create is an attempt (`launch_attempts`, a
  `launch step:` line with status `202` and its queued-pod id). Each loser pod the desktop
  stops or sees end logs a `loser pod:` line (pod id, GPU, its price, its time from creation to
  the end when known). The desktop's `pricing summary:` adds `queued_gpus`, `losers`,
  `loser_cost_usd` (`unknown` when a loser was not seen, for example while the app was closed)
  and `released` (each release as `<gpu>:<reason>`, quoted, in claim order); `pod_s` and
  `cost_usd` are the claimant's.

### The released GPUs and the GPU report

Every pod that released the run is recorded and shown with one line (A39 (e)), and a GPU
failure leaves a durable diagnostic report that the user can send as feedback (Q49).

- **Recorded** (the payload is the single source of truth): the `released` list, one entry per
  `released-<pod_id>.json`, in claim order: the pod id, the GPU type id, the claim's GPU name
  (NVML), `reason`, the error text, `claimed_at`, and the release status's `diagnostic`. The
  desktop lists `runs/<run_id>/released-` (one `LIST`) whenever it records a new claim or a
  release (its own, or a claim found missing), and once more at collection, so a release that
  happened while the app was closed is recorded too.
  - The GPU type id: from the run's `queued_pods` entry whose deployed pod is that pod (the
    desktop records a queued pod's `podId` on its entry when a read shows it), else from the
    `launch_attempts` entry whose `201` returned that pod; the per-pod fields cannot serve, as
    the switch to a claimant clears them. Its display name is the catalog's (the candidate's
    name); without a type id, the claim's NVML name; without that, "an unknown GPU". Both
    halves of a hand-off line use these names.
- **Worker log**: the releasing pod logs the failure as today (A1's self-test line, or the
  engine's error), then "releasing run {run_id} on {gpu}: {reason}" (before the log is copied,
  so the released log ends with it) and, once done, "released run {run_id} on {gpu}:
  {reason}". The next claimant lists
  the `released-` reports after its claim and logs one line per release ("run {run_id} was
  released by pod {pod_id} on {gpu}: {reason}"), so its `worker.log` tells the whole story.
- **The Cloud page and the CLI**: `RunProgress.handoffs`, one per release in claim order, with
  the GPU's display name, the reason and a state. `RunProgress` only: the run history's rows
  are built from `RunProgress` too (`gui/cloud/display.py`), so the run list needs no field of
  its own. The run panel and the run history (A4) show one line each, by state:
  - **moved**: "RTX PRO 4500 failed its GPU self-test; the run moved to RTX A5000.";
  - **waiting** (queued pods of the run still wait): "RTX PRO 4500 failed its GPU self-test;
    waiting for another GPU.";
  - **ended** (the run is final and nothing took over): "RTX PRO 4500 failed its GPU
    self-test; no other GPU took over." The run then ends `failed` with that error, as a
    failed run shows it today.
  "No other GPU took over" shows only for a final run, never while a queued pod waits. For
  `engine_start` the first half reads "RTX PRO 4500 could not start the transcription engine",
  for `died` "The machine on RTX PRO 4500 stopped before it was ready". English and Hungarian
  texts.
- **The diagnostic** (`RunStatus.diagnostic`, a new optional field of the same contracts
  minor; the only place it lives in the contracts: a release carries it inside
  `RunRelease.status`, a single-pod run in its final status). A validator allows it only when
  `state` is `failed`, as the `error` rule does (`transcribe_contracts/classes.py`). The worker
  fills it on a model load or GPU self-test failure, in a handoff run and a single-pod run
  alike. It is an allow-list of these fields, each `None` when unknown, and nothing else (never
  `os.environ`, never request or response data):
  - the pod id and the time;
  - the GPU name (NVML) and its compute capability;
  - the driver and the CUDA version it supports;
  - the torch, CUDA build, cuDNN and CTranslate2 versions (`GpuFacts.runtime`, when the engine
    got that far), the contracts schema version and the base image's `CUDA_VERSION` (already
    logged, `LOGGED_ENVIRONMENT`); no image tag or digest, which the worker does not know;
  - `stage`: `model_load`, `self_test_decode` or `self_test_torch` (the self-test's two
    steps, §4);
  - the error and a traceback summary (exception types and the last frames' file, line and
    function, at most `DIAGNOSTIC_FRAMES_MAX` (10) frames, no locals or arguments).
  A desktop-built release (`died`) has no diagnostic. Every field is bounded in the contract
  (`max_length` on each string, on the frames list and on the runtime map), so a status read
  from R2 cannot bloat the payload.
- **Where the engine's part comes from**: a start failure happens in the engine process
  (`engine/host.py`, the spawned child), and today it crosses the pipe as
  `(MESSAGE_START_FAILED, describe(error))`, a bare string; the parent's traceback is only its
  own raise, and the runtime versions travel only in `ReadyReport`, so they are missing on a
  first-start failure. So:
  - the start-failed message becomes a model, `StartFailure` (`engine/classes.py`, built in
    `engine/failure.py`): the stage, the sanitized error, the child's own bounded frames
    (`DiagnosticFrame` of the contracts) and the runtime versions. The versions come from a
    module-level reader of the engine module (`runtime_versions()` of the factory's module,
    `engine/failure.py` `read_runtime`), called inside the start's `try` before the models
    load; it never raises (any failure, an `ImportError` included, is returned as
    `{"error": ...}`), so an import error cannot end the child without a `StartFailure`;
  - the self-test is two `Transcriber` methods, `self_test_decode` and `self_test_torch`, run
    in that order by the engine process (`engine/startup.py`), so the failing one is the
    stage (`self_test_decode` or `self_test_torch`); a failure while loading the models is
    `model_load`;
  - the parent (`EngineProcess.start`) raises `EngineStartError` carrying that model, its
    message built from the model's (sanitized) `error` only, and keeps the model's runtime
    versions in its GPU facts. A start that timed out, died or could not be spawned carries no
    model: `run_worker` still builds a diagnostic, with the stage `unknown`, the parent's GPU
    facts and runtime versions, the parent's exception types, no frames and the sanitized
    message (`pipeline/diagnostic.py`).
- **Secrets**: the error and the frames pass a small sanitizer, `engine/sanitize.py`
  `sanitized` (in `engine`, which never imports `pipeline`, so the engine process uses it
  too), also used for the failed status's `error` on this path (today's
  `describe_error` text, "Type: message"): it bounds the text to `DIAGNOSTIC_TEXT_MAX` (2000)
  characters, drops URL query strings, replaces `Authorization`/`Bearer` values and
  `key=`/`secret=`/`token=`-like values with `[redacted]`, and replaces every occurrence of the
  worker's secret values with `[redacted]`. Those values come from one place: `WorkerConfig`
  gains `redacted_values`, filled in `WorkerConfig.from_env` from the R2 credentials it
  already reads and from `RUNPOD_API_KEY`, which `EntryConfig` reads (today `from_env` takes
  only `pod_id` and `max_runtime_s` from it); nothing reads `os.environ` ad hoc. Values shorter
  than `REDACT_MIN_CHARS` (8), the empty one included, are skipped, since replacing them would
  mangle the text; a missing `RUNPOD_API_KEY` (None) is skipped too. `redacted_values` is a
  `tuple[SecretStr, ...]` with `Field(repr=False, exclude=True)` and an empty default, so it
  is in no repr and no dump. The engine process gets the same values through
  `EngineProcess.__init__` and the spawned `serve`'s arguments (pickled over the spawn pipe),
  never in its argv or environment.
- **The report file**: a rendering of the payload, written in collection (`collect._collect`,
  so an `OSError` is retried at the next refresh by `_collected`'s handling), not when a
  release is recorded. For each diagnostic in `released` and in `final_status`, once per pod
  id (after a release, `final_status` is the last release's status, so the same pod appears in
  both: one `gpu_reports` entry, one file, one pointer line), the desktop writes
  `<log dir>/gpu-report-<run_id>-<pod_id>.txt` when it is missing:
  - only when `<pod_id>` fully matches `[A-Za-z0-9]+` (`fullmatch`), whatever its source
    (`RunStatus.pod_id` is only non-empty text); otherwise no file, and the skip is logged;
  - a release is recorded only when its key's `<pod_id>`, `claim.pod_id` and `status.pod_id`
    agree; otherwise it is logged and skipped;
  - rendered deterministically from the payload (no "now"), with control and bidi characters
    stripped from every worker-supplied text first (`runs/gpu_reports.py`);
  - written atomically through a temp file and published never over another file, by the
    helper `worker_logs.py` already uses, moved into a shared function there (`publish_once`)
    rather than copied;
  - its path recorded in the payload's `gpu_reports`, given as `RunProgress.gpu_reports` only
    while the file exists (`is_file()`, as `progress.py` checks `worker_log`).
  The app log gets one pointer line per report, "gpu report: {gpu} {reason}: {path}", with the
  catalog display name as `{gpu}` (the NVML fallback stripped of control and bidi characters
  like the file's text), never the report's content. The button appears once the run is
  collected, as the Worker log button does.
- **The interface** (Q49): a **GPU report** button in the run history's row, next to **Worker
  log**, shown only when the run has a kept report; it opens the file with the system's viewer,
  as Worker log does, where the user can copy or save it. With several reports, it opens the
  first and the others sit next to it in the log folder. The history table has one action
  column with one `setCellWidget` button, shown or hidden by `worker_log` alone
  (`gui/cloud/sections.py`); it becomes a small container widget holding the row's buttons,
  and the column shows when any row has a worker log or a report.
- **A5**: a release is an expected-rare incident and a diagnostic record for development, not
  a tuning signal: it is not fed into A5's pace data, and no per-GPU failure count is kept.
  A5's manual update of `docs/gpus.md` may note a GPU whose self-test failed.

### The app closed

- A queued pod that deploys while the app is closed starts, reads the lease, claims, gets `412`
  and ends itself. It costs its price for the start-up until the claim: the image pull and
  container start (4 min 17 s in the A5000 run, `docs/gpus.md`), the child's start, the lease
  read, the claim and the terminate call; about 5 min. Billing is per second
  (`research/runpod.md` §12).
- Per loser at 5 min, with the prices of `docs/gpus.md` (2026-11-30):
  - RTX A4500 and RTX A4000 ($0.25/h): about $0.021;
  - RTX A5000 ($0.27/h): about $0.023;
  - RTX 4000 Ada ($0.28/h): about $0.023;
  - RTX 3090 ($0.50/h): about $0.042;
  - RTX PRO 4500 ($0.72/h): about $0.060;
  - RTX 4090 ($0.89/h): about $0.074.
- Each queued pod deploys at most once, so a run has at most one loser per checked GPU other
  than the owner's. The worst case, all seven checked and a $0.25/h GPU winning, is six losers
  at $2.91/h together: about $0.24 per run. A slower start-up scales it (10 min doubles it). A
  release adds no pod: the next claimant is one of the queued pods.
- A loser stuck before Python (an image pull failure, a crash loop) never reaches its claim.
  The reaper ends it at the name deadline, as it ends a single pod today (architecture §5.2,
  layer 4); the risk is today's, once per queued pod.
- The owner cancels the other queued pods once it is settled ("The owner cancels the rest"),
  so with the app closed they no longer wait until `expiresAt`. Only a pod that deploys before
  that cancel is a loser. If the pod key may not cancel them, they keep waiting until
  `expiresAt` and block Start meanwhile, each may still deploy and cost a loser's start-up, and
  the app's next refresh stops them (the run is still open by the invariant).
- A dead claimant's stale `status.json` ends its lease's protection on other computers as a
  dead worker's does today (`runs/leases.py`), until the app releases the run. A later claimant
  skips a batch removed meanwhile (§3.9 "Run scope"). Accepted: no billing or double-work risk.

### The cost question

- The 30% confirmation (§7) already covers the checked set: it asks whenever a checked GPU is
  above the line, and in round 2 any checked GPU may win (the first to free up, not the
  cheapest). So A3b adds no question.
- The texts change (English and Hungarian):
  - the confirmation's second sentence, "The machine starts on the first free GPU from the top,
    so a dearer GPU is used only when the ones above it are not free.", becomes "The machine
    starts on the first free GPU from the top; if none is free, it waits for all the checked
    GPUs and takes the first that frees up, which may be a dearer one.";
  - the line below the grid, "if none is free, Runpod waits for the top one.", becomes "if none
    is free, it waits for all the checked GPUs and takes the first that frees up." (A4).
- The overall cost range (§6): its high end is already the largest of the checked GPUs' highs.
  With more than one GPU checked, A3b adds the losers' bound to it: the sum of the checked GPUs'
  prices except the lowest, × `LOSER_STARTUP_S` (5 min). The low end is unchanged (no loser).

### Risks of A3b

- **A Global Volume on several pods at once**: losers mount `transcribe-ui-backups` for their
  minutes. Whether Runpod allows concurrent mounts of a Global Volume is not verified
  (`research/runpod.md` §3, "Items to test" 11). If it refuses, a later deploy fails (its queued
  pod `FAILED` or its pod `ERROR`), which does not harm the owner.
- **The account's queue limit** is not documented; a `409` keeps what was queued (above).
- **A claim that landed while R2 failed**: the claimant may not learn it owns the run and exit
  `EXIT_FAILED` after `CLAIM_BUDGET_S` without a status; with the app open the desktop's
  release hands the run on, with it closed the run waits for the app. Rare: R2 must fail for
  minutes during one pod's claim, and today's single pod fails in the same outage.

## 6. Time, cost and limits

- `MAX_RUNTIME_S` is unchanged. Its pessimistic 0.2 × 2 s per second of audio is more than
  ten times the expected 0.0375 s on the slowest candidate (4000 Ada, 0.03 / 0.80), and its 20
  min start-up allowance covers every candidate (the same image).
- The plan's overall cost range (`plan_launch`) covers every checked candidate (§7):
  - the low end is the least of their lows: price × (5 min + audio × 0.03 / speed);
  - the high end is the largest of their highs: price × (20 min + audio × 0.1 / speed);
  - each price is the catalog's Secure price, else the candidate's fallback constant, with the
    `note`.
- The plan lists the candidates with their figures (`gpu_options`, §7), and its `fingerprint`
  also hashes the checked candidate ids in their order and the checked ids above the cost ratio
  (§7), so a confirmation never starts a launch on another set, order or cost question.
- Cost so far is unchanged: it uses the pod's own `cost` (USD/h), which is the actual GPU's
  price.
- The remaining time before the first result (`runs/remaining.py`) divides every use of
  `EXPECTED_REAL_TIME_FACTOR` by the speed factor of the GPU the pod reports. That means the
  typical pace, the other computers' share (`unknown_s`) and the largest job's time
  (`_largest_job_s`). The remaining time exists only for a `running` run (`runs/remaining.py`
  gives None for every other status, so a launching or queued run has none).
- The GPU is recorded from the pod reads (A2, §7 "What the run records"): the first read that
  carries `gpu.id` fills it, on whichever path made the run `running`.
- The fallback, for a running run whose pod GPU is not recorded yet or is not a candidate, in
  this order:
  1. the GPU of the step that answered `201`, or of the queued step whose pod deployed (from
     `launch_attempts`; the queued pod's GPU is the one it was created for), or of the step
     whose ambiguous answer (none, a 5xx, an unexpected status) ended the sequence (what the
     lookup adopted was made by it): the last step unless it was refused (a 4xx);
  2. the first (cheapest) checked candidate. The launch keeps the order in the run:
     `insert_run` (`runs/starting.py`) writes `gpu_candidates`, the checked ids in the plan's
     order, into the payload before the first send (`launch_attempts` exists only after a
     send);
  3. for a payload without either (a run of an older version), the A5000's 1.0.
- Once a result exists, the measured pace takes over as today. The 7 min start-up stays, since
  the image is the same.
- The account's spending limit still applies; there is no in-app limit (requirements "Runpod
  control").

## 7. Choosing the GPUs, the cost question, and what the run records

The requirement (requirements "Cloud GPU types and Community Cloud"): the GPUs are chosen with
checkboxes, the cheapest at the top and always checked; next to each, what 100 h of audio costs
on average, and the estimated total; a selection more than 30% above the cheapest asks back.

Where the choice is made:

- In the start dialog (`gui/cloud/start_view.py` `StartDialog`), in a "GPUs" section between
  the plan and the wait for a machine. Not on a Settings page: the estimated total is the cost
  of the jobs being started, which only the start dialog's plan knows.
- The dialog remembers the checked GPUs for the next start, as the New job page remembers the
  last folder (`get_recent_folder`, `scan_tree` `remember`):
  - `launch_worker` takes `remember` (the GUI always sets it). Every `LaunchWorkerResponse`
    remembers the choice, whatever its `outcome` (`pod`, `queued`, `unconfirmed` or `ended`,
    `runs/responses.py`): the user started. A `needs_confirmation` or an error does not.
  - The backend stores the checked ids (the cheapest included) in `recent_gpus.json` in the
    data folder (`RECENT_GPUS_FILE_NAME` in `state/constants.py`, the `recent_gpus_file`
    property in `state/paths.py`, as for `recent_folder.json`), written atomically by
    `runs/recent_gpus.py` like `discovery/recent.py`. A failed write is only logged.
  - `get_recent_gpus` answers the stored ids, without those that are no longer candidates; none
    stored answers an empty list. It needs no database and no network: it reads the file and
    the candidate list from the Runpod port, which every request context has
    (`check_runpod_key` and `setup_cloud` use it too). So it is listed in
    `api/local_handlers.py` and works while another process holds the writer lock.
  - Opening the dialog becomes two dependent requests: `get_recent_gpus`, then `plan_launch`
    with its answer as `gpu_types`. If `get_recent_gpus` fails (an unreadable file answers an
    empty list; any other error is logged), the dialog plans with the cheapest only.
  - It is not a field of the settings: request handling never reads the settings
    (`state/settings.py`, plan m5 §1), and the start's choice is not a preference the user edits
    on a Settings page.

The order and the cheapest:

- The backend orders the candidates by their cost per 100 h of audio, cheapest first:
  price × (`EXPECTED_STARTUP_S` + 100 h × `EXPECTED_REAL_TIME_FACTOR` / speed factor). That is
  one start-up per 100 h at the typical pace (remaining time's constants, 7 min and 0.03), not
  the price per GPU hour.
  - With the figures of §2: A4500 $0.25 × (7 + 180 / 0.93 min) ≈ $0.836; A5000 $0.27 × (7 +
    180 min) ≈ $0.842; A4000 ≈ $0.90; 4000 Ada ≈ $1.08; 3090 ≈ $1.60; PRO 4500 ≈ $2.24; 4090
    ≈ $2.72. The measured run gives about $0.86 per 100 h on the A5000 ($0.51 for 59.5 h), so
    the figure is close to what a run costs.
  - So the A4000 ($0.25/h) comes after the A5000 ($0.27/h): cheaper per GPU hour, dearer per
    audio hour. The A4500 leads the A5000 by less than 1%, on a derived factor: a small price
    or speed change swaps them, and with them the GPU the queue waits for (§12).
  - The basis is fixed (100 h), not the run's own audio, so the order does not depend on the
    size of the run. Equal figures keep the list's order.
- That order is the launch order (§5): the first is tried first and gets the queue.
- The first (cheapest) is always checked: the backend adds it to the checked set whether or not
  the request names it, and the dialog shows its box checked and disabled.

The cost question (more than 30% above the cheapest):

- `COST_CONFIRM_RATIO` = `Decimal("1.3")` (`runs/constants.py`, with its comment: the
  architect's 30%).
- The comparison is exact: the backend (`runs/estimate.py`) computes each option's cost per 100
  h in `Decimal` (the price from its decimal string, the constants as decimals) and marks it
  `above_cost_ratio` when `option × 10 > cheapest × 13` (strictly, without a division). The
  response's `cost_ratio` (the option over the cheapest; the cheapest 1.0) is that ratio
  rounded to 4 places, for display only.
- With the figures of §2 the cheapest's (the A4500's) $0.836 sets the line at $1.086: the A5000
  (+1%), A4000 (+8%) and 4000 Ada (+29.6%, just below) are below it; the 3090 (+93%), PRO 4500
  (+169%) and 4090 (+226%) are above it.
- A launch whose checked set holds an option above the ratio needs a second confirmation
  besides `confirm_fingerprint`: `launch_worker` takes `confirm_gpu_cost` (the plan's
  fingerprint). Missing or different, the answer is `needs_confirmation` with a confirmation
  of code `launch_gpu_cost` (`CONFIRMATION_GPU_COST`), field `confirm_gpu_cost`, `set_to` the
  fingerprint. When `confirm_fingerprint` is missing or stale too, both confirmations are
  listed (`launch_plan` first); `NeedsConfirmation` already holds several.
- The fingerprint hashes the ids above the ratio (§6), so a price change that moves a checked
  GPU across the line changes it, and both are asked again. A price change that keeps the
  order and the set above the line is not asked about again.
- Its details: `gpu_names` (the checked options above the ratio, in order), their
  `per_hundred_hours_usd` and `extra_percent` (`ceil((cost_ratio − 1) × 100)`, so an option just above
  the line never shows "+30%"), `cheapest_name`,
  `cheapest_per_hundred_hours_usd` and `ratio_percent` (30).
- Its text (the confirmation's message and the CLI's catalog text in `i18n/code_texts.py`; the
  Hungarian one goes into the i18n catalog with the implementation), with one GPU and with
  several:
  - "The RTX 3090 costs more than 30% above the RTX A4500 per 100 h of audio ($1.60, +93%,
    against $0.84)."
  - "The RTX 3090 and the RTX 4090 cost more than 30% above the RTX A4500 per 100 h of audio
    (RTX 3090 $1.60, +93%; RTX 4090 $2.72, +226%; against $0.84)."
  - Both continue: "The machine starts on the first free GPU from the top, so a dearer GPU is
    used only when the ones above it are not free. Start anyway?" (A3b changes the first
    sentence, §5a "The cost question".)
- Every Start with such a set asks; nothing remembers the answer. Test mode follows the same
  rule (the GPU choice is the same).
- The GUI: Start sends `confirm_fingerprint` as today. A `needs_confirmation` whose only
  confirmation is `launch_gpu_cost` shows a question box with its text ("Start anyway" /
  "Back"); "Start anyway" sends the same request again with `confirm_gpu_cost`, "Back" returns
  to the dialog with nothing started. One that includes `launch_plan` shows today's changed
  notice and the new rows; the next Start may then get the cost question.
- The CLI: as every `needs_confirmation`, a script sends the request again with each listed
  field set to its `set_to`.

The requests (the same for the GUI and the CLI):

- `plan_launch` and `launch_worker` take `gpu_types`: the GPU type ids checked besides the
  cheapest (it may be named too; the order and repeats do not matter: the same set gives the
  same plan and fingerprint). The default is empty: the cheapest only.
- The GUI sends every checked id, the cheapest included. So when a price change makes another
  GPU the cheapest, every GPU the user saw checked stays checked; only the order and the
  required row change, and Start's confirmation says the GPUs changed (below).
- An id that is not a candidate is refused with a new error code, `gpu_type_unknown` (English
  and Hungarian texts); its details list the candidate ids.
- The CLI has no per-action options (every action is a JSON request, `docs/cli.md`), so its
  equivalent of a repeatable `--gpu` is the `gpu_types` field. A request without it means the
  cheapest only, never the remembered set: the same request must give the same response from
  every frontend. A script that wants the remembered set reads `get_recent_gpus` and passes it.

The response (`LaunchPlan`):

- `gpu_options`: every candidate, in the order above. Each has:
  - `gpu_type_id`, `name`, `vram_gb`;
  - `price_per_hour_usd` and `price_source` (`catalog` or `fallback`);
  - `speed_factor` and `speed_source` (`measured`, `article` or `derived`, §2);
  - `per_hundred_hours_usd`, the cost per 100 h of audio above (named without digits: wemake's
    WPS114 refuses `per_100h_usd`; the desktop's `launch step:` log line keeps the key
    `per_100h_usd`), `cost_ratio`, `extra_percent` (`ceil((ratio − 1) × 100)` from the exact
    ratio, not the rounded `cost_ratio`, so the line never shows one percent too many) and
    `above_cost_ratio`;
  - `cost`, the estimated cost range of the jobs being started on that GPU (`cost_estimate`
    with that GPU's price and speed; in test mode its test-mode range);
  - `checked`, and `required` (true for the cheapest only).
- `cost`: the overall range across the checked GPUs. The low end is the least of their lows, the
  high end the largest of their highs (§6). Its `price_per_hour_usd` is the cheapest's. Its
  `price_source` is `fallback`, with the `note`, when any checked GPU's price is the fallback,
  else `catalog` with no note, so `CostEstimate` keeps its rule (`catalog` exactly when `note`
  is None, `runs/estimate.py`). Each option's own `cost` says which price it used.
- `fingerprint`: also hashes the checked ids in their order and the checked ids above the ratio
  (§6).

Prices:

- Every plan reads the catalog (one listing read for all candidates, the `catalog:read` scope
  the key already needs), as today's estimate does for the A5000. A candidate the catalog does
  not list, or a catalog that cannot be read, gives that candidate's fallback constant with the
  note, never an error. Today's notes (`runs/estimate.py` `catalog_price`) say "the GPU"; the
  note now names the GPUs on their fallback price ("The Runpod price list does not list the
  RTX A4500; the estimate uses its usual price.").
- Stale prices: the dialog's figures are as fresh as its last plan, which is read when the
  dialog opens, on every change of the checked set or test mode, and again by `launch_worker`.
  If the order, the cheapest or the set above the ratio changed in between (a price change),
  the fingerprint differs and the launch answers `needs_confirmation` with the new plan, shown
  with today's "The work changed" notice. A price change that keeps them is not asked about
  again (as today); the cost so far uses the pod's own price.
- The texts of a changed plan name the GPUs too (English and Hungarian); today they name only
  the work, the time limit and the test mode:
  - the confirmation (`runs/planning.py` `confirmation()`): "The plan changed since it was
    confirmed (the work, the runtime limit, the test mode, or the GPUs and their order)."; its
    summary adds the checked GPUs ("on RTX A4500, then RTX A5000"), and its details
    `gpu_types` (the checked ids in order) and `gpu_names` (their display names, in the same
    order; an id such as "NVIDIA RTX A5000" is not a display name);
  - the CLI's text of the same code (`i18n/code_texts.py` `_launch_plan`, which reads the flat
    details): the GPUs from `gpu_names`;
  - the dialog's notices (`gui/cloud/start_view.py` "The work changed since you saw it ..." and
    `gui/cloud/start.py` "Your earlier Start started nothing, as the work changed ..."): "the
    work or the GPUs changed".
- The fallback constants are list prices dated in their comments (`runs/constants.py`), and are
  updated when a recorded catalog read (`research/`) shows a change.

The GUI (part A4; display data Qt-free in `gui/cloud/plan_display.py`):

- The section is a grid with one row per option, in the response's order:
  - a checkbox with the GPU's name (its accessible name too);
  - the memory ("24 GB");
  - the price per hour ("$0.27/h");
  - "100 h of audio ≈ $0.84". The figure carries the speed's source, with a line below the
    grid for each mark shown:
    - `measured`: no mark;
    - `article`: "≈ $0.90*", "* Speed from Runpod's measurements, not yet measured by this
      app.";
    - `derived`: "≈ $0.84 (rough)", "(rough) Speed estimated from similar GPUs, a rough
      estimate; it decides this GPU's place in the order." The word, not a symbol, as these
      three (A4500, 4000 Ada, PRO 4500) decide the order and the cost question the most
      uncertainly, consistent with `docs/gpus.md`'s "derived, rough estimate";
  - "These jobs: $0.30 to $1.10", the row's `cost`.
- The cheapest's box is checked and disabled, with the tooltip "The cheapest GPU is always
  used."
- Below the grid, two lines: "Ordered by the cost of 100 h of audio; the cheapest is always
  used." and "The machine starts on the first free GPU from the top; if none is free, Runpod
  waits for the top one." (A4 shows A3b's text instead, §5a "The cost question".)
- The plan section's cost line ("Estimated cost: {low} to {high} ({price} per hour)") becomes
  the overall range, "Estimated cost with the checked GPUs: {low} to {high}"; the price per
  hour moves to the rows. The fallback note stays once, as today.
- The boxes are disabled while the phase is `launching`, as the test-mode box is
  (`start_view.py` `show_form`).
- Checking or unchecking a box plans again (`plan_launch` with the new `gpu_types`), as test
  mode does today (`plan_again`). Start sends `launch_worker` with the dialog's `gpu_types`, the
  plan's fingerprint and `remember`, and answers the cost question as above.

What the run records:

- From the pod reads, the run records `gpu_type_id`, `cuda_version`, `data_center_id` and
  `pod_price_per_hour_usd` (the pod's `cost`) in its payload (A2, §8).
  - Which reads carry them: `GET /v2/pods/{id}` does [V, `research/runpod.md` §1, §12]. The
    list items of `GET /v2/pods` are not verified [?]. A create's `201` answer is a
    `PROVISIONING` pod and may lack them, and a queued pod has no pod id until it deploys.
  - So each field is filled by the first read that has it and stays missing until then: every
    later pod read fills the fields still missing (`runs/following.py` `_sighting`, the same
    backfill as `pod_created_at` and `first_running_at`). When the `RUNNING` listed pod of a
    `running` run lacks `gpu.id`, `cudaVersion` or `dataCenterId` and the run has not recorded
    it, `_follow_pod` reads the pod by id (`GET /v2/pods/{id}`), at most `POD_FACT_READS_MAX`
    (3) times per run (each read counts, failed or not), not on every refresh. A run that
    follows another pod drops the old pod's facts.
  - The first approved run after A2 records in `research/runpod.md` whether the list items
    carry the fields.
- The new payload fields are optional, so a run stored by an older version still loads.
- `RunProgress.gpu_name` gives the GPU's display name (the candidate's name from the default
  candidate list, `GPU_CANDIDATES`, not the port's injected one: `list_runs` reads only the
  database; else the id), None until a pod was read. The run panel on the Cloud page and the CLI show which machine the run
  got, next to the price they show today.

## 8. The pricing log

What each run logs so the prices, the speed factors and the start-up figure can be refined
(requirements: "collect information in the log"). It reuses the phase times (W1, architecture
§5.3) and the GPU lines (A1), and adds one greppable `pricing summary:` line per run on each
side. Neither side logs a secret.

The worker (part A1; its JSON-lines log, uploaded to `runs/<run_id>/worker.log` and kept by the
desktop as `<log dir>/worker-<run_id>.log` when the run is collected, architecture §3.7):

- At the engine's start, the GPU lines: the GPU name, total memory and compute capability; the
  CUDA version torch was built for; the driver's version and the CUDA version it supports
  (NVML); the pod id (`RUNPOD_POD_ID`) and, when set, `RUNPOD_DC_ID` [I, Runpod's documented
  pod variable; the desktop's `data_center_id` is the reliable one].
- The GPU self-test's line (§4): its result and time.
- Each job: the existing `engine phases:` and `other phases:` lines, with the job's audio
  duration, its mode (normal or careful) and the engine step's GPU memory peak.
- The timeline, each point logged with its time as it happens: the entry's start (the
  container's start), the engine ready (models loaded), the first job's start, the last job's
  end, and the worker's end.
- At the end, after the existing sums, one line, `pricing summary:` with `key=value` fields:
  `run_id`, `pod_id`, `gpu`, `driver`, `driver_cuda`, `torch_cuda`, `dc`; per mode (normal and
  careful, which differ about threefold): `normal_jobs`, `normal_audio_s`, `normal_busy_s` (the
  jobs' phase times added up), `normal_pace` (audio over busy time, times real time) and the
  same with `careful_`; `gpu_share` (asr + align over the total, §9); the timeline as seconds
  from the entry's start (`engine_ready_s`, `first_job_s`, `last_job_end_s`, `end_s`); and
  `gpu_mem_peak_mib_normal` and `gpu_mem_peak_mib_careful` (MiB). The built line also has a few
  more fields (architecture §5.3 "GPU and pricing log"). The worker knows no price; the
  desktop line has it.
- If anything is missing (no NVML, a run that failed before its first job), the fields say
  `unknown`, and nothing fails.

The desktop (part A2; its human-readable log, architecture §3.8, and the run payload):

- At launch, one line per step: the GPU id, the price the plan used and its source (`catalog`
  or `fallback`), the speed factor and its `speed_source`, the cost per 100 h, and the HTTP
  status. The payload's `launch_attempts` keeps the same per step (GPU, price, source, speed
  factor and source, status), written with the step's outcome (pod id, queued-pod id or end) in
  one write; a step not sent (a cancel before it) is neither kept nor logged.
- From the pod reads (§7 "What the run records"): `gpu_type_id`, `cuda_version`,
  `data_center_id` and Runpod's own price, the pod's `cost` (USD/h; v1 called it
  `costPerHr`), as `pod_price_per_hour_usd`. The pod parser reads `gpu.id`, `cudaVersion`,
  `dataCenterId` and `cost`.
- The run's timeline is in the payload already: the pod's `created_at`, `first_running_at`,
  `ended_at`.
- When the run is collected (after its worker log was kept, if it wrote one), one line,
  `pricing summary:` with `key=value` fields: `run_id`, `gpu`, `dc`, `cuda`, `plan_price` and
  `price_source`, `pod_price`, `startup_approx_s` (`pod_created_at` → `first_running_at`, the
  first refresh that saw `RUNNING`, so approximate; the worker line's `engine_ready_s` gives
  the exact part after the container started, the image pull before it is only in Runpod's
  system log), `refresh_gap_s` (how approximate: the time from the refresh before that one, or
  the creation if later), `pod_s` (created → ended), `cost_usd` (`pod_s` × the pod's price, 4
  decimals), `jobs` and `audio_s` (the run's jobs with an `ok` or `no_speech` result that this
  database knows), `unknown_batches` (covered batches of another computer), `wall_pace` (audio
  over the time from first running to the end, so including start-up and gaps; `unknown` when
  `unknown_batches` is above 0; the worker line's per-mode pace is the engine's),
  `speed_factor` (the one the plan used) and `worker_log` (the kept file, `unknown` without
  one).
- It is logged once per run that had a pod (`pricing_logged`), also when its worker wrote no log
  (a run killed early, failed or stopped at the deadline); neither a retried collection nor a
  straggler's later log (`worker-<run_id>-2.log`) logs a second summary. A run without a pod
  (launch failed) logs none. It is best effort: a failure is logged and never fails the
  collection.
- Both lines carry the `run_id`, so `grep "pricing summary"` over the log folder joins a run's
  two sides. The measured pace against the A5000's gives a GPU's speed factor (A5).

## 9. What to measure

The next approved run (on whichever GPU it lands; the A4500 and A5000 lead the order):

- The W1 phase sums (aligner, load, asr, align, wait, build, upload; architecture §5.3) give the
  GPU-bound share `s` = (asr + align) / the total. Only that share changes with the GPU.
  - If a factor `f` from the article is GPU-bound only, the run's pace is about
    `1 / (s / f + 1 − s)` of the A5000's; for example, `s` = 0.7 and the A4000's 0.86 give
    about 0.90. A whole-run measurement (A5) replaces both.
- The A1 lines: the GPU name, the driver's CUDA version and the memory peak.
- The `wait` phase: above zero means the CPU side (ffmpeg decode, Silero VAD) or the prefetch
  holds the GPU back. The candidates' hosts guarantee from 8 vCPU per GPU (A4500, 4090) to 28
  (3090; `minVcpuCount`), so a CPU-bound run does not follow the GPU ratio.

The first run on each GPU gives its measured pace (normal mode, times real time), which replaces
its estimate (A5).

## 10. Parts

- **A1 Worker GPU and pricing log** (built) (worker only; before the next approved run)
  - Everything GPU-related is read in the engine process (`engine/host.py`, the spawned
    child, which already holds the only CUDA context) or through NVML. The parent never calls
    `torch.cuda`: a second CUDA context would add its own memory to the device-wide figure.
  - At the engine's start, the GPU lines of §8: the GPU name, total memory and compute
    capability; `torch.version.cuda`, in the child; the driver's version and the CUDA version it
    supports, from NVML (`libnvidia-ml.so.1`, which the NVIDIA container runtime mounts [I, the
    first run shows it], read through `ctypes`, so no new dependency; torch has no driver
    version).
  - In the engine process, a sampler thread reads NVML's device-wide memory in use every 0.5 s
    while a job's engine step runs. Device-wide means it includes CTranslate2's allocations,
    which torch's counters do not see. A sample taken only after the step would miss the
    in-batch peak.
  - The step's peak travels back to the parent with the engine's phase times. Each job's
    `engine phases:` line shows it, with the audio duration and the mode.
  - The GPU self-test at the engine's start (§4).
  - The timeline points and the worker's `pricing summary:` line, per mode (§8).
  - If NVML is missing, the lines say so, and nothing fails.
  - `apps/worker/pyproject.toml`: `ctranslate2>=4.9.1,<5` (§4); `uv.lock` refreshed (its
    `requires-dist`), and the worker image republished by the usual release workflow.
  - Docs: architecture §5.3 "Phase times" (the GPU lines, the self-test, the timeline, the
    summary line).
  - Tests:
    - the fake engine and a fake sampler report fixed figures, and a flow test checks the
      lines, the timeline and the per-mode summary;
    - a self-test that raises (fake engine) makes the engine start fail: the run stops with
      `EngineStartError` before its first job, with the self-test's log line, and records no
      result; the summary of that run says `unknown` for the job fields.
  - Concurrency (the sampler thread): **high effort**. Size: S.
- **A2 Desktop pricing log** (desktop backend; before A3) **(built)**
  - The pod parser reads `gpu.id`, `cudaVersion`, `dataCenterId` and `cost`.
  - The payload: `gpu_type_id`, `cuda_version`, `data_center_id`, `pod_price_per_hour_usd`,
    all optional, each filled by the first pod read that carries it and backfilled on every
    later read (`runs/following.py` `_sighting`), with up to three `GET /v2/pods/{id}` while the
    `RUNNING` list item lacks one of the host's facts (§7 "What the run records").
  - The per-step lines and `launch_attempts` of §8 (one step until A3).
  - The `pricing summary:` line at collection, once per run (§8).
  - `RunProgress.gpu_name` (the display name of the recorded type; the A5000's until A3 adds
    the others), shown by the CLI.
  - Docs: architecture §3.7 (the progress fields, collection), `docs/cli.md` (`gpu_name`).
  - Tests:
    - a `201` answer without the fields, then a list item without them: one `GET` fills them;
      a later read does not repeat it;
    - a list item with them fills them without a `GET`;
    - each path that makes a run `running` (a create that returned a pod, a pod adopted by its
      name, a queued pod's deployed pod) ends with the fields recorded;
    - a stored payload without them still loads;
    - the summary line's fields for a finished run; none for a run without a pod; none again
      when a straggler's second worker log is collected.
  - Size: S.
- **A3 The seven candidates, the launch sequence and the cost question** (desktop backend and
  CLI) **(built)**
  - As built: the request and response models are in `apps/desktop` (`runs/classes.py`,
    `runs/responses.py`), where `plan_launch` and `launch_worker` already were, not in
    `packages/contracts` (which holds the desktop-worker contract only); the figure is
    `per_hundred_hours_usd` (and `HUNDRED_HOURS_AUDIO_S`, `HUNDRED_HOURS_DECIMALS`); the GPU
    options and prices are in `runs/gpu_options.py`, the steps and budget in
    `runs/launch_walk.py`, the confirmations in `runs/confirming.py`; `gpu_name` takes the
    default candidate list (§7).
  - Code changes:
    - `runs/constants.py`: the seven candidates (§2, factors from `docs/gpus.md`) replace
      `GPU_TYPE_ID` and `FALLBACK_PRICE_PER_HOUR`. The new `HUNDRED_HOURS_AUDIO_S` (360 000) is the
      basis of the cost per 100 h of audio. Its comment says why that figure uses
      `EXPECTED_STARTUP_S` (the typical start-up, 7 min) and `EXPECTED_REAL_TIME_FACTOR`, while
      the cost range uses `COST_STARTUP_LOW_S`/`COST_STARTUP_HIGH_S` and its two factors: the
      figure is an average for comparing GPUs, the range bounds one run's cost. The new
      `COST_CONFIRM_RATIO`, `LAUNCH_SEQUENCE_BUDGET_S`, `IMMEDIATE_STEPS_BUDGET_S` and
      `CREATE_BOUND_S` (the latter computed from `runpod/constants.py`). The list is injected
      through the Runpod port (§2).
    - `pod_body.py`: a body per step.
    - `creating.py`, `starting.py`: the sequence, its budget and immediate share (started just
      before `write_lease`; spent before step 1 gives `launch_too_slow`) and the outcome rules
      of §5; the per-step log lines and `launch_attempts` fields of §8.
    - `runs/leases.py`: the lease window becomes `LAUNCH_SETTLE_S + LAUNCH_SEQUENCE_BUDGET_S +
      CREATE_BOUND_S + HEARTBEAT_MARGIN_S` (§5). This also closes today's smaller gap: a
      single create slowed by 429s already eats into the 900 s.
    - `activity.py`: its docstring's lease window is corrected (§5).
    - The error code `launch_too_slow`, with its English and Hungarian texts.
    - `estimate.py`: per candidate its cost per 100 h of audio, `cost_ratio`,
      `above_cost_ratio` and its `cost_estimate` (with its speed factor); the order by that
      figure; the cheapest always checked; the overall range across the checked GPUs; the
      fingerprint over the checked ids in order and the checked ids above the ratio (§6, §7).
    - The catalog: one listing read gives every candidate's Secure price (replacing
      `secure_price` per type), with each missing one on its fallback.
    - The requests: `gpu_types` on `plan_launch` and `launch_worker`; `remember` and
      `confirm_gpu_cost` on `launch_worker`; the comment of `confirm_fingerprint`
      (`runs/classes.py`: "`plan_launch` with the same `test_mode`" becomes "with the same
      `test_mode` and `gpu_types`"); the new `get_recent_gpus` (a local handler),
      `runs/recent_gpus.py`, `RECENT_GPUS_FILE_NAME` and `recent_gpus_file` (§7).
    - The confirmation `launch_gpu_cost` (`CONFIRMATION_GPU_COST`), its message, details and
      CLI catalog text in English and Hungarian (§7).
    - The changed plan confirmation's text, summary and details, and the CLI's code text, in
      English and Hungarian (§7).
    - The error code `gpu_type_unknown`, with its English and Hungarian texts.
    - `LaunchPlan.gpu_options` (§7).
    - The payload: `gpu_candidates` (written by `insert_run`) and `launch_attempts`, optional.
    - `remaining.py`: the speed factor, as in §6.
  - Docs:
    - architecture §3.7: the "Pod name" bullet ("Every launch sends `queue`"), the
      `POST /v2/pods` bullet, "Plan and estimate", "Launch" step 5 (one POST becomes the
      sequence) and its key-code sentence (only the last step's `401`/`403` gives the key
      code), the client's create-retry sentence ("A create retries only a 429 ..."; per create,
      unchanged, plus the sequence budget), and the cost question;
    - architecture §3.7 "Run activity" (the lease clause: the new window);
    - architecture §3.9 "Run scope" ("single `POST /v2/pods`" after the lease write, and the
      lease window);
    - `plans/m5.md` §1 "Create calls are never re-sent" (still true per create; the sequence
      stops at an ambiguous one);
    - `docs/cli.md` (`gpu_types`, `remember`, `confirm_gpu_cost`, `launch_gpu_cost`,
      `get_recent_gpus`, `gpu_options`, the overall `cost`, `gpu_type_unknown`), with
      `get_recent_gpus` in its request reference and among the requests that need no database;
    - architecture: the list of requests that need no database (§3.8, next to the writer
      lock) and the "Plan and estimate" bullet in §3.7 (`get_recent_gpus`);
    - the README's three RTX A5000 mentions (the seven GPUs; the README's link to
      `docs/gpus.md` comes with that page).
  - Tests (flow, fake Runpod transport; the default seven candidates unless a test passes its
    own list):
    - A4500 `201`;
    - A4500 `400` → A5000 `201`;
    - all seven checked, every immediate step `400` → queued A4500 `202`: eight bodies in the
      plan's order;
    - `403` on step 1 goes on;
    - `403` on every step gives the key code;
    - the immediate share spent after step 2 (injected clock): steps 3 to 7 are skipped and the
      queued step is sent;
    - the whole budget spent after a `403` on step 1: no further step, the key code (the last
      answer mapped as the last step's);
    - budget spent before step 1 (a slow lease listing, injected clock): nothing sent,
      `launch_failed` with `posted` false, `launch_too_slow`;
    - the flow test of the lease window (§5): all steps answer `429` with the largest
      `Retry-After` until their retries run out, each step starting as late as the budget
      allows (injected clock); the last send is at most the window − `LAUNCH_SETTLE_S` −
      `HEARTBEAT_MARGIN_S` after the budget started;
    - `402` stops after step 1;
    - `429` on step 2 is retried there;
    - a `429` still there after the retries on step 2 skips steps 3 to 7 and sends the queued
      step; a final `429` on the queued step gives today's mapping;
    - one slow immediate step (429 waits) that ends after 240 s: the queued step is not sent,
      the run ends `launch_failed` with the last answer's mapping;
    - an ambiguous create on step 2 sends nothing more and adopts by name;
    - a cancel between steps;
    - a crash between steps (the run stays `launching` and settles from the last
      `sending_at`);
    - `400` on every step gives `launch_refused`;
    - an attempt of the last step goes without `queue` when less than 60 s of the wait is left;
    - the cheapest's immediate step answered `403`: the queued step waits for the next one;
    - a crash right after a `201` on step 2: the run is resolved by name and adopts that pod;
    - the bodies differ only in `gpu.id` and the last step's `queue`;
    - only the checked candidates are tried, in the plan's order; an unchecked one never is;
    - only the cheapest checked (the default `gpu_types`) sends a single queued body, today's
      body with the cheapest's `gpu.id`;
    - the order is by cost per 100 h, not by price per hour: the A4000 at $0.25/h comes after
      the A5000 at $0.27/h, and the 3090 at $0.50/h before the PRO 4500 at $0.72/h;
    - catalog prices that make the A5000 the cheapest put it first, make it `required`, and
      queue it on the last step;
    - the cheapest is checked when `gpu_types` does not name it;
    - an unknown id in `gpu_types` gives `gpu_type_unknown`, and nothing is launched;
    - each option's `cost`, `per_hundred_hours_usd`, `cost_ratio` and `above_cost_ratio` (the A5000,
      A4000 and 4000 Ada below the line, the 3090, PRO 4500 and 4090 above it; `extra_percent`
      rounds up), and the overall range across the checked GPUs (also in test mode);
    - the line exactly: a test list of two GPUs with the speed factor 1.0 (so each cost per
      100 h is the price × 187 min, exact in `Decimal`) at $0.20/h and $0.26/h is exactly 1.3
      and not above; at $0.27/h it is above;
    - the cost question: with the first four checked no `launch_gpu_cost` is asked; with the
      3090 checked, `confirm_fingerprint` alone answers `needs_confirmation` with
      only `launch_gpu_cost`; both fields missing list both confirmations; both set launch;
      a `confirm_gpu_cost` of another plan is asked again; its details, and its English (one
      GPU and several) and Hungarian texts;
    - catalog prices that move a checked GPU across the line without changing the order change
      the fingerprint;
    - mixed price sources: the cheapest from the catalog, another not listed. With both
      checked the overall `cost` is `fallback` with the note; with the cheapest alone it is
      `catalog` without one;
    - `gpu_types` in another order, with repeats, or naming the cheapest gives the same plan
      and fingerprint;
    - a CLI flow: `plan_launch` and `launch_worker` with the same `gpu_types` launch on that
      plan's fingerprint; a different `gpu_types` answers `needs_confirmation`;
    - the changed confirmation names the GPUs in its text, summary and details;
    - `gpu_candidates` is in the payload from the run's creation; a running run whose pod GPU
      is not recorded yet gets, in its remaining time, the factor of the step that answered
      `201` (or of the queued step), else the first candidate's, else 1.0 (§6);
    - a catalog that cannot be read gives every candidate its fallback price, with the note;
    - a changed checked set or order changes the fingerprint; a launch whose plan's order
      changed (prices) answers `needs_confirmation`;
    - `remember` stores the checked ids after every `LaunchWorkerResponse` (`pod`, `queued`,
      `unconfirmed`, `ended`), not after `needs_confirmation` or an error; a failed write is
      logged and the launch still answers; `get_recent_gpus` drops ids that are not
      candidates, and runs while another process holds the writer lock;
    - the remaining time on an A4500 pod (typical pace, `unknown_s`, largest job);
    - a stored payload without the new fields still loads.
    The parity goldens, the Request and Response schema snapshots
    (`tests/snapshots/Request.schema.json`, `Response.schema.json`) and the golden listing
    the actions (`tests/golden/invalid_request_unknown_action.json`) are updated.
  - After A2. **High effort** (launch failure handling, CLAUDE.md "Effort"). Size: M.
- **A3b Queue on every checked GPU, first start claims the run** (worker, desktop backend and
  CLI; §5a) **(built)**
  - Two PRs, the worker's first: its image, under the new `schema-<major>-claim` tag, must be
    published before the desktop whose template pins that tag (§5a "Only a claiming image").
  - Worker **(built)**:
    - `RunClaim` in `packages/contracts` (schema 1.3, `claims.py`; `pod_id` non-empty
      `[A-Za-z0-9]+`), its key `runs/<run_id>/claim.json` and the `released-<pod_id>` keys in
      `claim_layout.py`; `RunStatus.engine_ready` (default false);
    - a new `pipeline/claim.py`: the lease read first (missing: the run is over, nothing
      written), the conditional put with `config.pod_id`, the read-back on `412` and on an
      ambiguous error, a missing claim back to the lease read, the retry until
      `CLAIM_BUDGET_S`, an unreadable claim counted as lost; the release of §5a (the released
      report and log, `status.json` deleted, the own claim deleted last; each step idempotent),
      only with `TRANSCRIBE_HANDOFF=true` (read by `pipeline/config.py`), after the heartbeat
      thread stopped with its upload, skipped when that does not end in time, and never
      calling `StatusReporter.finish`;
    - `pipeline/storage.py`: `delete` on the worker's `ObjectStore` and its fake;
    - `run_worker` claims before `start_status`; a lost claim or an ended run writes nothing in
      R2 or the backup folder and returns `EXIT_CLAIM_LOST`; an engine start or self-test
      failure releases; `engine_ready` is set in the status once the engine is ready;
    - the entry (`entry/supervisor.py`) terminates the pod at once on exactly
      `EXIT_CLAIM_LOST`, also with `KEEP_POD_ALIVE`;
    - a new `pipeline/competitors.py` (A39 (d), (e)): the own pod read for the run's pod name,
      checked with `parse_pod_name` against `config.run_id`; the paged queued-pod list; the
      cancel of only the `QUEUED` queued pods with exactly that name and another `podId`; in a
      background thread started once the heartbeat with `engine_ready` was uploaded, only with
      `TRANSCRIBE_HANDOFF=true`, within `COMPETITOR_CANCEL_BUDGET_S`; the Runpod calls through
      the imported `entry/pod_api.ApiSession`; the `worker.log` line per attempt and the
      summary line; a refusal logged once;
    - `RunRelease` in `packages/contracts` (`claim`, `reason`, `status`) and the optional
      `RunStatus.diagnostic` with its validator (only with `state` `failed`; §5a "The released
      GPUs and the GPU report"); the release writes it; the claimant lists the
      `released-` reports after its claim and logs one line each;
    - `engine/classes.py`, `engine/host.py`, `engine/startup.py` (the child's start, moved
      out of `host.py`), `engine/failure.py`, `engine/whisperx_engine.py`: the `StartFailure`
      model on the pipe (stage, sanitized error, bounded child frames, runtime read before the
      model load by the never-raising `runtime_versions` reader), the self-test's two steps,
      `EngineStartError` carrying the model;
    - `pipeline/work.py` (the run's work, moved out of `runner.py`), `pipeline/ending.py`,
      `pipeline/diagnostic.py` (new), `pipeline/status.py`: the diagnostic built on a model
      load or self-test failure, in a handoff and a single-pod run alike; `finish` gains the
      diagnostic (today it takes only the error) and `stop_for_release` stops the heartbeat
      and waits for its upload; the run's end publishes the final status or, on the release
      path, releases without it;
    - `pipeline/config.py`: `WorkerConfig.redacted_values` from the R2 credentials and the
      entry's `RUNPOD_API_KEY`, values under `REDACT_MIN_CHARS` skipped;
    - `engine/sanitize.py` (new): `sanitized` (`DIAGNOSTIC_TEXT_MAX`, URL queries dropped,
      key-like values and the worker's secret values redacted), used in the engine process,
      for the diagnostic and for the failed status's `error` on this path;
    - constants `COMPETITOR_CANCEL_BUDGET_S`, `CLAIM_BUDGET_S` and `EXIT_CLAIM_LOST` (87)
      (`pipeline/constants.py`; the entry's copy of the exit code in `entry/constants.py`, as
      the entry imports no app module);
    - `release-worker.yml`: the `schema-<major>-claim` tag in the tag loops and the digest
      count check (four digests);
    - `scripts/smoke_worker_image.py`: asserts that the run wrote `claim.json` with the local
      pod id.
  - Desktop **(built)**:
    - `runpod/constants.py`: `TEMPLATE_NAME` `transcribe-ui-worker-schema-<major>-claim` and
      `WORKER_IMAGE` `schema-<major>-claim`;
    - `creating.py`, `starting.py`, `pod_body.py`: round 2 and its outcome rules (a `201` keeps
      the queued pods made before it recorded); `TRANSCRIBE_HANDOFF=true` in every round-2
      body of a multi-queue run, and `handoff` written with the first round-2 `sending_at`;
    - the payload: `queued_pods`, `handoff`, `claimed_pod_id`, `claimed_gpu`, `claimed_at`,
      `released`, optional;
    - `settling.py`, the launch lookup: adopt every queued pod under the run's name;
    - `refreshing.py`: the claim step between `follow_run` and the gone check; `past_deadline`
      after it;
    - `worker.py`: the claim read, the released reports;
    - `following.py`, `ending.py`, `pricing.py` (`switched_pod`), `settling.py`
      (`other_pod_changes`): following only a verified claimant, the switch resetting every
      per-pod field, the "no claim" rule and the return to `queued`, the name deadline until
      the claim is recorded, the desktop's release;
    - `halting.py`: `cancel_losing_queue` (never re-points the run); `stopping.py`,
      `cancel.py`, `straggler_stops.py`: stopping the rest once the claimant is settled and on
      every end, and the user's stops of one entry;
    - `leases.py`, `heartbeats.py`: no code change expected (a release deletes `status.json`),
      but their behaviour after a release is tested;
    - `reconcile.py`, `entries.py`: losers of an open run are its entries (`current`);
    - `lingering.py`: `straggler_listed` also excludes every recorded queued pod;
    - `collect.py`, `worker_logs.py`: the `released-` listing before the delete loop;
      `claim.json` deleted last; the released logs kept on `keep_log`'s numbering after the
      run's `worker.log`; the report files written in `_collect`; `worker_logs.py`'s temp-file
      and never-over-another publishing moved into a shared `publish_once`; reports deduped
      by pod id; a release recorded only when its key, `claim.pod_id` and `status.pod_id`
      agree;
    - `progress.py`: `RunProgress.queued_gpu_names`, `handoffs` (with their three states,
      §5a "The released GPUs and the GPU report") and `gpu_reports` (the kept report paths),
      with their English and Hungarian texts; the run list needs no new field (its rows are
      `RunProgress`);
    - `worker.py`, `collect.py`: the `released-` listing into the payload's `released` list
      when a claim or a release is recorded, and at collection; the last release by
      `claim.claimed_at`; a queued pod's `podId` recorded on its `queued_pods` entry when read;
    - `runs/gpu_reports.py` (new): the GPU type id of a released pod (from `queued_pods` or
      `launch_attempts`), the deterministic text rendering of a diagnostic from the payload
      with control and bidi characters stripped, the file name only for a pod id matching
      `[A-Za-z0-9]+`, and the app log's one-line pointer;
    - `estimate.py`: the losers' bound in the overall range's high end (`LOSER_STARTUP_S`);
    - `pricing.py`, `pricing_summary.py`: the `launch step:` lines of round 2, the `loser pod:`
      lines and the summary's `queued_gpus`, `losers`, `loser_cost_usd`, `released`;
    - the confirmation `launch_gpu_cost`'s changed sentence and the CLI catalog text, in
      English and Hungarian.
  - Docs:
    - architecture §3.7: "Pod name" and "Single worker at a time" (one run, possibly several
      queued pods, one worker by the claim), the cloud setup (the `-claim` template and tag),
      "Launch" step 5, "Resolving a `launching` run", "Cancel", "Reconcile and stragglers",
      "Monitoring" steps 1, 2 and 4, "Pricing log";
    - architecture §4 (the R2 layout: `claim.json`, `released-<pod_id>.json` and `.log`), §5.1
      (the `schema-<major>-claim` tag), §5.2 (`EXIT_CLAIM_LOST` ends the pod also in test
      mode), §5.3 (the lease read and the claim before Discover, the release, `engine_ready`);
    - architecture §5.2 (the pod-scoped key now also reads its pod and lists and cancels the
      run's queued pods) and §3.7 "Cancel" (the owner's cancel before the desktop's backstop);
      the places that say the pod-scoped key only deletes its own pod (two in §3.6, §5.2's
      closing paragraph, §7's first approved run, §10's M4 item) are updated;
    - `docs/cli.md` (`queued_pods`, `queued_gpu_names`, `handoffs`, `gpu_reports`);
    - `research/runpod.md` "Items to test" 11 and 12, once checked.
  - Tests:
    - worker (fake store and fake pod API):
      - a claim put succeeds and the run goes on; a local run claims with the id `local`; a
        malformed pod id fails the claim;
      - a `412` with another pod's claim exits `EXIT_CLAIM_LOST`, with nothing written to R2
        or the backup folder, and the entry terminates the pod, also with `KEEP_POD_ALIVE`;
        another failure code with `KEEP_POD_ALIVE` still keeps the pod;
      - a `412` with this pod's claim goes on (a botocore retry, a restarted container);
      - an ambiguous error then this pod's claim goes on; then no claim goes back to the lease
        read and puts again;
      - a `412` then a missing claim with the lease gone writes nothing and exits
        `EXIT_CLAIM_LOST`; with the lease there, it claims;
      - a missing lease at the start writes nothing and exits `EXIT_CLAIM_LOST`;
      - R2 unreachable until `CLAIM_BUDGET_S` exits `EXIT_FAILED` with nothing written;
      - an unreadable claim is lost;
      - with `TRANSCRIBE_HANDOFF=true`, an engine start or self-test failure releases in
        order (the released `failed` report with its error and the log, `status.json` deleted,
        the own claim deleted last) without calling `StatusReporter.finish`; a heartbeat
        upload that does not end in time skips the release and leaves a non-final
        `status.json`; a release cut short after each step continues at the next step when
        run again, and an existing `released-<pod_id>.*` is not overwritten;
      - without it (a single pod), the same failure writes today's final `failed` status with
        its error and keeps the claim; a failed backup restore or an unreadable lease keeps the
        claim; a failure after `engine_ready` keeps the claim; `engine_ready` is in the status;
      - the owner's cancel (fake Runpod API): it starts only after the heartbeat with
        `engine_ready` was uploaded, runs in the background while the first job starts, and
        only the `QUEUED` queued pods named exactly as the run's pod are cancelled, over
        several list pages, never the queued pod whose `podId` is this pod; an own pod name
        that does not parse, or parses to another run's id, cancels nothing; a queued pod and a
        pod of another run under a different name (also one whose name differs only in its
        deadline) are never touched, nor a deployed loser; each attempt and its outcome is a
        `worker.log` line; a `401` or `403` is logged once and the run goes on; a slow API ends
        the cancel at `COMPETITOR_CANCEL_BUDGET_S` and the run goes on; without
        `TRANSCRIBE_HANDOFF` no Runpod call is made; nothing is cancelled before
        `engine_ready`;
    - one test with the real `S3ObjectStore` over moto and two claimants of one run: one owns
      it, the other gets `412` through `IfNoneMatch` and loses;
    - `RunClaim` and `RunRelease` contract tests: the schema snapshots, an invalid object and
      another major are unreadable, `pod_id` rejects empty and non-alphanumeric ids;
    - desktop launch (fake Runpod transport): all seven checked, round 1 all `400` → seven
      queued creates in the plan's order, `outcome` `queued` with seven queued pods; a `201` on
      round 2's third create after two `202`s → `outcome` `pod`, the two queued pods kept
      recorded and not cancelled; a `409` after two `202`s → `queued` on two; a `409` on the
      first queued create → A3's mapping; the budget cutting round 2 after one `202`; an
      ambiguous create in round 2 adopts every queued pod under the name; only the cheapest
      checked sends today's single queued body, without the flag; the body flag and the
      payload's `handoff` agree for flagged pods that end up alone: a `201` on the first
      round-2 create, a `409` or the budget after one `202`, and an ambiguous create (the
      payload already says `handoff` when the send's answer is lost), and each such lone pod's
      engine failure (a worker release) ends the run `failed` with the worker's error text
      from its released report; the A3b template is `missing` until the setup,
      and an A3 template on the same account is left alone;
    - desktop refresh, the claim step:
      - the order: the claim is read after the pod reads and before the gone check, the report
        read and the deadline;
      - gone before the claim: the followed pod `TERMINATED`, another queued pod waiting, no
        claim yet → the run is not ended and follows or waits for the other;
      - sleep and wake: A and B deployed, A `TERMINATED`, the claim names B → the run switches
        to B, is not ended, and its lease stays; every per-pod field is reset and refilled from
        B (`first_running_at`, `pod_created_at`, the price, the facts), so the deadline and the
        summary's `pod_s` and `cost_usd` are B's;
      - a claim naming a pod not yet listed: followed only once it is a recorded queued pod's
        `podId`, listed under the name, or read by id with the run's name; an id whose pod has
        another name is treated as unreadable and never followed;
      - a claimant that finished and left the pod list: read by id, 404 after the settle time
        → gone, the run ends;
      - a claim that cannot be read → no end decision in that refresh;
      - until the claim is recorded, the deadline is the name deadline;
      - the refresh that switches to the claimant makes no gone, end or release decision; the
        next one does;
      - a `status.json` of another pod showing `engine_ready` does not settle the claimant;
    - a single-pod run (a round-1 `201`, or one queued create) whose engine start fails ends
      `failed` with the worker's report and its error text, as today, on the A3b desktop and
      on an A3 desktop alike;
    - desktop release and hand-off:
      - a worker release (no `status.json`, no claim, `released-<pod_id>.json` present, a
        queued pod waiting) → the run goes back to `queued` with the per-pod fields cleared,
        and nothing is cancelled;
      - a final `failed` `status.json` without a claim and without `engine_ready`, queued pods
        waiting → the others are not cancelled (no fallback; the run waits for a claimant);
      - a dead claimant (gone, `status.json` non-final without `engine_ready`, a queued pod
        waiting) → the desktop releases in order (copy, `status.json` deleted, claim deleted
        last); a claimant gone with a final `failed` → the run ends after the rest is stopped;
      - after a release, `refuse_if_leased` still refuses the batches and `heartbeat_sources`
        reports no stale final status (`runs/leases.py`, `runs/heartbeats.py`);
      - a release with nothing left, or whose queued pods then expire → the run ends `failed`
        (`worker_failed`, not `queue_ended`) with the released report; with two releases, the
        one with the latest `claim.claimed_at`;
      - a dead claimant that never wrote `status.json` → the desktop's released report is
        built with "the machine stopped before it was ready";
    - desktop stops: a queued run stays `queued` while one of several is `QUEUED` and, without a
      release, ends `queue_ended` only when all ended; nothing is stopped before the claimant is
      settled; once `engine_ready` (or a final `finished`), every waiting queued pod is
      cancelled and every other live pod terminated, verified; a queued pod that deploys during
      that cancel does not re-point the run; `cancel_worker` and the deadline stop stop
      everything and leave the run open while one stop is unverified; `cancel_queued_pod` on one
      queued pod keeps the run open while another waits; `terminate_pod` on an unsettled
      claimant leads to the desktop's release; the activity check refuses Start while any queued
      pod waits; `reconcile_cloud` lists losers as `current` entries of the open run;
    - collection: `straggler_listed` ignores the recorded queued pods and still waits for
      another live pod under the name; `claim.json` is deleted last; released logs and reports
      are kept, and a `released-` key with a malformed pod id is skipped; released logs keep
      `keep_log`'s numbering after the run's `worker.log`; without a `worker.log`, the last
      release's log takes the plain name and the rest follow in claim order; a retried
      collection keeps nothing twice;
    - the rest: `queued_gpu_names`; the overall range's high end with the losers' bound; the
      pricing summary's loser fields and `released`; the released GPUs: a released
      claimant's GPU, reason and error are recorded in `released` and shown in `handoffs`; a
      hand-off after a self-test failure shows both pods' GPUs ("... failed its GPU self-test;
      the run moved to ..."); a release while the app was closed is recorded from the
      `released-` listing; the three hand-off states: "moved to" the claimant's GPU,
      "waiting for another GPU" while a queued pod waits (never "no other GPU took over"
      then), and "no other GPU took over" once the run is final, ending `failed` with that
      error; the released GPU's type id comes from `queued_pods` or `launch_attempts` after the
      claimant switch, with the NVML name or "an unknown GPU" as the fallbacks, and both halves
      use catalog names; the last release is chosen by
      `claimed_at`, a desktop-built report takes the desktop's now as `updated_at`; the next
      claimant's `worker.log` has one line per earlier release; the GPU report: a self-test
      failure's diagnostic (stage, versions, error, traceback summary) is recorded in the
      payload in a handoff run and in a single-pod run, and survives collection (the payload
      and the report file remain after `runs/<run_id>/` is deleted); the file is written in
      collection, once, deterministically (a second collection writes nothing); a file write
      that fails once is written at the next refresh; a diagnostic whose pod id does not match
      `[A-Za-z0-9]+` gets no file and a logged skip; control and bidi characters are stripped
      from the file; the app log has only the pointer line; its path is in `gpu_reports`;
      the worker fills the diagnostic from fake GPU facts with a bounded traceback and error;
    - secrets, with the real child config (`WorkerConfig.from_env` over a test environment):
      an error that contains a fake `R2_*` secret and a fake `RUNPOD_API_KEY` value, a URL
      with a query string and an `Authorization: Bearer` text leaves none of them in the
      diagnostic, the status's `error`, the report file or the app log; an empty or short
      secret value leaves the text unchanged;
    - the engine's start failure: a model load failure and each self-test step's failure
      arrive in the parent as `StartFailure` with the right stage, the child's frames
      (bounded) and the runtime versions, also on the first start;
    - the release path skips `finish` and waits for the stopped heartbeat;
    - one report per pod id when `final_status` repeats the last release; a release whose
      key, `claim.pod_id` and `status.pod_id` disagree is skipped; an over-long field in a
      status from R2 is refused by the contract; the pointer line uses the catalog name;
    - contracts: `RunStatus.diagnostic` is refused unless `state` is `failed`; a new desktop
      reading an old worker's final status (no diagnostic) shows no report and does not fail;
      a stored payload without the new fields loads.
    The parity goldens and the schema snapshots are updated.
  - Deviations in the build (desktop):
    - `cancel_losing_queue` and `stop_rest` live in `runs/losing.py` (module limits), not
      `halting.py`;
    - the claim step is split into `runs/handoff.py`, `claimant.py` and `unclaimed.py`
      (`refreshing._refresh_run` dispatches a multi-queue run there);
    - each `queued_pods` entry also keeps its last status, `ended`, `pod_seen` and its
      cancel's acknowledgement;
    - a recorded queued pod Runpod no longer knows (404) ends by the settle rule
      (`vanish_verdict`, two empty reads) from the earliest of its queue's `expiresAt`, its
      cancel's acknowledgement and its first 404 (it deploys nothing after that; another actor,
      the claimant's own cancel say, may have removed it), each kept on its entry and cleared by
      a read that shows it again;
    - a cancel of the launch after a `202` answers `queued` on the queued pods made (the
      cancelled request can send nothing more, so it cannot cancel them; they exist and wait)
      rather than raising the cancel; before any `202` it ends `launch_failed` as in A3;
    - a run no pod of which may still live ends; a pod that released the run but still lives
      (test mode, or its terminate failed) keeps it open, though it is never followed;
    - every refresh of a multi-queue run adopts the queued pods listed under its name, not only
      `resolve_launching`;
    - the settle-time backstop's unverified stops are only logged (the end keeps
      `stop_unverified`);
    - `loser pod:` lines are logged when the desktop first sees a loser ended, with `pod_s_max`
      (an upper bound);
    - `RunInfo.queued_pods` and `LaunchAttempt.pod_id` / `queued_pod_id` were added;
    - the release lines and the "queued on N GPU types" text are in `i18n/handoff_texts.py`,
      ready for A4; the GUI (the GPU report button, the run panel lines) stays in A4;
    - the Alembic revision `secure_gpus_payload` adds the run payload keys of A2, A3 and A3b
      to stored runs (architecture §3.8: an older app then refuses the database);
    - a claim whose pod cannot be verified (not recorded, not listed, 404 by id) is treated as
      unreadable, so such a run waits for its deadline (rare: the app closed and Runpod forgot
      the queued pod).
  - After A3. **High effort** (desktop and worker concurrency and failure handling, CLAUDE.md
    "Effort"). Size: L (worker M, desktop L).
- **A4 GUI** (after A3b)
  - Scope:
    - the start dialog's "GPUs" section (§7): the rows in the response's order, the
      cheapest's box checked and disabled, the speed-source marks, the lines below the grid,
      the boxes disabled while launching, a re-plan on every change of the checked set, the
      pre-fill from `get_recent_gpus` (the cheapest only if it fails), and Start with
      `gpu_types` and `remember`;
    - the cost question box (§7);
    - the dialog's changed notices naming the GPUs (§7);
    - the plan section's cost line as the overall range;
    - the run panel's GPU, its "queued on N GPU types" line, and one line per release
      in its state (moved, waiting, ended; A3b, §5a "The released GPUs and the GPU report"),
      also in the run history; the run history's **GPU report** row button beside **Worker
      log** (Q49), opening the kept report with the system's viewer, with the action cell as a
      container of the row's buttons and the column's visibility keyed on either
      (`gui/cloud/sections.py`);
    - A3b's line below the grid (§5a "The cost question");
    - the Hungarian texts, and the screenshots of those pages.
  - Docs: architecture §3.1 "Cloud" (the start dialog, the cost question, the run panel).
  - Tests (GUI, fake backend):
    - the rows follow the response's order, the `required` row is checked and disabled;
    - a `measured` row has no mark, an `article` row the "*" and a `derived` row "(rough)",
      each with its line below the grid, shown only when such a row is present;
    - checking a box plans again with the new `gpu_types`, and Start sends them with
      `remember` and the shown fingerprint;
    - the dialog opens with the remembered set checked;
    - a `needs_confirmation` with only `launch_gpu_cost` shows the question; "Start anyway"
      sends `confirm_gpu_cost`, "Back" sends nothing and keeps the dialog;
    - a `needs_confirmation` with a reordered plan shows the new rows and the changed notice
      that names the GPUs;
    - the boxes are disabled while launching;
    - a failed `get_recent_gpus` plans with the cheapest only;
    - the run panel's GPU text, and the release lines from `handoffs` in each of the three
      states;
    - the **GPU report** button shows only on a run with a kept report and opens it with the
      system's viewer (the open call recorded, as the Worker log button's test does); a row
      with both buttons shows both in its action cell; the action column shows for a run with
      a report but no worker log.
  - Size: M.
- **A5 Measured pace per GPU** (after the first run on each GPU; repeats)
  - Scope: the GPU's speed factor from the run's pace (the pricing summaries, §8) against the
    A5000's, in `docs/gpus.md` and the constant, with `speed_source` `measured` (the mark
    goes); a `research/runpod-run-*.md` note. For the PRO 4500, the first run also confirms the
    image (§4).
  - Size: XS each.

Order: A1 and A2 in parallel first (they share no file; the pricing log is useful before any
new GPU is tried); A3 after A2 (the pod parser and payload); A3b after A3 (its worker PR
first); A4 after A3b; A5 after each GPU's first run. So: A3 → A3b → A4 →
A5. Parallel machines (A29) come after this GPU chooser (requirements "Runpod control",
A29, 2026-11-30). `docs/human/requirements.md` "Deployed app (worker)" ("Pod: RTX A5000") is the
earlier human input; the A35 answer in "Cloud GPU types and Community Cloud" supersedes it.

## 11. Follow-up: every GPU from the catalog (planned, not part of A1-A5)

The architect's later follow-up: fetch every GPU from the API and list them dynamically, with
their availability. A separate plan before it is built; the points it starts from:

- The source: `GET /v2/catalog/gpus?include=AVAILABILITY&product=POD` (Secure), already read
  for the prices; it gives every type's id, name, memory, Secure price, `maxCount`, host CUDA
  versions and an availability level (`HIGH`/`MEDIUM`/`LOW`/`NONE`) per type and data center.
- The filter: NVIDIA types on Secure Cloud with at least 16 GB, a host CUDA of 12.8 or newer,
  and an architecture the image supports (§4; anything newer than sm_120 needs an image
  check).
- The speed factor of a type without a measured or article figure (`docs/gpus.md`) is unknown:
  such a row cannot be ordered by cost per 100 h. Options for that plan: show it below the
  known ones without the per-100 h figure, or derive a rough factor from its memory bandwidth.
- The availability is a sample that reserves nothing (§5): shown as information, never used
  for the order or the queue.
- The cost question (§7) and the launch sequence (§5) apply unchanged; more checked rows mean
  more immediate steps, still within the budget.

## 12. Risks

- **The speed estimates are off** (only the A5000 is measured; the A4500, 4000 Ada and PRO
  4500 factors are derived, the least certain; CPU-bound hosts). The order and the per-100 h
  figures may then be wrong. The dialog marks the estimates; `MAX_RUNTIME_S` has a more than
  tenfold margin; the measured pace corrects the remaining time after the first result; A5
  fixes each constant and `docs/gpus.md`.
- **A near tie at the top**: the A4500 leads the A5000 by under 1%, on a derived factor. The
  first and the queued GPU can swap with a small catalog price change (a plan read shows it,
  and a changed order asks again, §7). The A4500 is also the scarcer (`maxCount` 4 against 10),
  so the default queue now waits for it. The user can check the A5000 too, which then gets an
  immediate try; A5's first A4500 measurement settles the order.
- **The RTX 4000 Ada just below the cost line**: at +29.6%, on a derived factor (about 0.80),
  it is not asked about, but a small price or speed change puts it above the line (the
  fingerprint then changes and the question appears, §7).
- **The PRO 4500 on today's image** (§4): expected to work, not run yet. If it does not, the
  GPU self-test (A1) stops its runs before the first job; they cost the start-up, and the user
  unchecks it.
- **Out of GPU memory on a smaller GPU**: unlikely at about 4 GB against 16 GB. If it happens,
  every job may fail, the pod ends, the user pays the start-up and the time used, and re-runs
  on another GPU.
- **Scarcity**: the candidates were mostly `NONE` or `LOW` in the reads. More types make an
  immediate start likelier, but until A3b the queue waits for the cheapest only. A3b (§5a)
  queues every checked GPU and lets the first pod to start claim the run.
- **The CUDA 12.8 image on 13.x hosts**: mostly 13.x hosts were free. If the image fails there,
  every candidate fails the same way; the fix is in the image, not here.
- **The `400` ambiguity**: a request error is sent once per step. Nothing is created, and the
  answer is the last step's, as today.
- **An ambiguous create stops the sequence**: a run may end `launch_failed` (after the settle
  rule) although a later step might have placed a pod. This is rare, and the user starts again.
  With up to seven immediate creates it is likelier than with today's single one, and an
  ambiguous immediate step also means no queued step is sent, so nothing waits for a machine.
  By design: a create after an ambiguous one could make a second pod.
- **The budget runs on the wall clock** (the injected `Clock`, so the tests drive it like every
  other time rule): a clock change during the sequence (seconds, normally) moves it. A monotonic
  clock was not added: it would be a second injected clock for one rule, and the lease window
  this bound feeds is measured against R2's wall-clock write time anyway.
- **More creates per launch, longer lock**: up to eight POSTs. The client's 429 handling covers
  rate limits; the immediate share keeps the queued step. The runs lock is held at most 680 s
  after the lease write, by the budget and the create bound (§5). A sequence cut short by the
  budget ends `launch_failed`, and the user starts again.
- **A late create and list lag** (§5):
  - The last create can be sent up to 680 s after the lease write, whatever the number of
    steps, and Runpod may list its pod only up to `LAUNCH_SETTLE_S` later. With today's 900 s
    lease window, another computer could drop the lease meanwhile and start a second worker.
  - The plan widens the window to 1580 s, which covers the latest send, the lag and the clock
    difference. A unit test keeps that inequality true.
  - The cost: a dead launch's lease blocks other computers' starts about 11 min longer.
