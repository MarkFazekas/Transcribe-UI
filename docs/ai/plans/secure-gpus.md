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
pass its GPU self-test claims the run (part A3b, §5a).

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
  the single-worker rule. Part A3b (§5a) takes it up with a claim: the first pod to pass its
  self-test owns the run, and the others end themselves before any work.
- Retrying the other GPUs from the desktop while the cheapest waits in the queue: a queued pod
  that deploys during that create gives two pods. It needs a "stop the other" path and works
  only while the app is open. It could come later if waits stay long (§12).
- Queuing another type instead, or whichever type the catalog shows more of: the catalog is a
  sample and reserves nothing.
- Ordering by the catalog's availability: the catalog is a sample and reserves nothing. The
  order follows the cost per 100 h only (§7).

## 5a. Queue on every checked GPU; the first pod that passes its self-test claims the run (part A3b)

The architect's question (requirements "Cloud GPU types and Community Cloud", 2026-11-30): when
no checked GPU can start at once, queue all of them (deploy when available), and let the first
machine that starts claim the job atomically. A39 answered the details: all checked GPUs
queue; the winner cancels only this run's other queued pods, after its self-test; a pod that
failed its self-test is recorded. The architect then simplified it ("on the A39 design"): a pod
claims the run only **after a successful GPU self-test**, not at its start, so a pod on a faulty
GPU never takes the run and there is nothing to hand back. Two pods may still deploy, but only
the claimant works; the others end themselves before any work. With only the cheapest checked
(the default), nothing changes: one queued create, as in A3.

The guarantees: never two workers (the claim), no pod billing unseen (every pod and queued pod
carries the run's name, and the run stays open while any of them may still run or wait), a pod
on a GPU that fails its self-test never takes the run, and its failure is recorded for the
GPU report.

### Rounds

- **Round 1** is A3's immediate steps, unchanged: each checked candidate in the plan's order,
  without `queue`; a `201` ends the sequence (§5). It is skipped with only the cheapest checked,
  as in A3.
- **Round 2**, when round 1 placed nothing: one create with `queue: {expiresAt}` per checked
  candidate, in the plan's order (cheapest first), instead of only the cheapest. Every create
  carries the run's pod name and the launch's `expiresAt`, so all share one name deadline. The
  bodies differ only in `gpu.id`; A3's rule that an attempt with less than 60 s of the wait left
  goes without `queue` applies to each create's attempts. A candidate whose round-1 create was
  answered `403` (no access to its pool) is left out of round 2, as A3's queued step skips it
  (§5); with every one answered so, round 2 is the cheapest alone (its `403` then gives the key
  code).
- A queued create tries to deploy first (`research/runpod.md` §2), so a round-2 create may
  answer `201`. That ends the sequence (`outcome` `pod`). The queued pods round 2 made before it
  stay recorded and are handled by the refresh like any other: kept until a pod claims the run,
  then stopped. So one rule covers both rounds.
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
- The scheme: the worker's release workflow also pushes the tag `schema-<major>-claim` on every
  release, moved like `schema-<major>` (the claim is in every image from A3b on). A3b's desktop
  uses its own template, `transcribe-ui-worker-schema-<major>-claim`, pinning that tag. So no
  host can hold a non-claiming image under it, the tag never goes stale, an A3 and an A3b
  desktop on one account keep their own templates, and the first A3b start finds its template
  `missing` and asks for the cloud setup, as a new major does today.
- A host may still hold an earlier claiming image under the tag (one that claimed at its start).
  It is safe with this design: it claims before its self-test, so a GPU failure ends the run
  `failed` with the diagnostic in its final status (as a single pod's failure does) instead of
  leaving the run to the next queued pod; the desktop shows that diagnostic as a GPU report too.

### The worker

`run_worker` (`pipeline/runner.py`, `pipeline/starting.py`):

1. **Before the claim the worker writes nothing to the run's shared objects** (no
   `status.json`, no `worker.log`, no result, no backup restore, no claim). It reads the lease
   and plans (`pipeline/plan.py`, reads only; an invalid backup is only noted, and removed
   once the pod owns the run). A missing lease means the run is over: the pod logs "run
   {run_id} is over: this pod ends itself" and exits `EXIT_CLAIM_LOST` (87) with nothing
   written. An unreadable lease or an R2 failure while planning is kept: the pod goes on, and
   once it claims, the run fails with it (every other pod would fail the same way).
2. It starts the prefetch (downloads overlap the model load) and the engine: the models load,
   then the GPU self-test runs (§4). A run with only backups to restore starts the engine too
   (about 15 s, accepted for one code path).
3. **The engine cannot start** (a model load, a self-test step, a start that timed out or
   died): the pod writes only its own objects, with conditional puts (`If-None-Match: *`), so a
   restarted container never overwrites them:
   - `runs/<run_id>/failed-<pod_id>.log`: its local log so far, ending with "pod {pod_id}
     could not start its engine ({reason}): it leaves run {run_id} to the run's other pods";
   - then `runs/<run_id>/failed-<pod_id>.json`: `PodFailure` (contracts `claims.py`;
     `schema_version`, `run_id`, `pod_id`, `reason` `self_test` or `engine_start` (an open
     set), `diagnostic`: the sanitized `GpuDiagnostic` below; its `pod_id` must be the
     report's).
   It then exits `EXIT_FAILED`, and the entry ends the pod as for any failed run (test mode,
   `KEEP_POD_ALIVE`, keeps it until the deadline, as today). A write that fails is only logged.
   The run's other queued pods keep waiting. This is the same in a single-pod and a
   multi-queue run.
4. **The claim** (`pipeline/claim.py`): the lease is read again (missing: the run ended during
   the engine start; `EXIT_CLAIM_LOST`, nothing written), then `runs/<run_id>/claim.json` is
   put with `write_new` (`If-None-Match: *`): `RunClaim` (`run_id`, `pod_id` (`config.pod_id`,
   `RUNPOD_POD_ID` or `local`; letters and digits only, checked at the worker's start, so a
   malformed id exits `EXIT_FAILED` with nothing written), `gpu` (the NVML name read in the
   worker's process; `unknown` without NVML, which readers treat as a missing name) and
   `claimed_at`).
   - `True`: this pod owns the run ("claimed run {run_id} on {gpu}").
   - `False` (`412`) or an ambiguous error: the claim is read back. Its own `pod_id` means it
     owns the run (a put whose answer was lost, a restarted container); another pod's id or an
     unreadable claim means it lost; a missing claim (an ambiguous put that did not land, or
     the run collected) goes back to the lease read.
   - R2 failures retry with a capped backoff until `CLAIM_BUDGET_S` (300 s), then "could not
     claim run {run_id}: R2 is unreachable" and `EXIT_FAILED`.
   - A lost claim logs "run {run_id} is claimed by pod {pod_id} ({gpu}) since {claimed_at};
     this pod ({gpu}) ends itself" and exits `EXIT_CLAIM_LOST`; the entry terminates the pod
     at once on exactly that code, also with `KEEP_POD_ALIVE` (`entry/supervisor.py`).
5. **Claim won**: the first `status.json` (with `engine_ready`, so every status of a claimant
   says it; `started_at` is the worker's start), then the owner's cancel in the background
   (below), then the run as before: invalid backups removed, complete batches finished,
   backups restored, the jobs transcribed, the end.
6. **After the claim** every failure ends the run with its final `failed` status: run-wide
   failures (the plan's, a failed restore, R2) and an engine that cannot start again after a
   crash or a timeout, which adds the diagnostic and sanitizes the error.

Every pod claims, a round-1 pod and a run's single queued pod too: one code path. Its cost: two
lease reads, one conditional put and at most a few reads per pod.

**The owner cancels the rest** (A39 (d), (e); `pipeline/competitors.py`). Every claimant tries
once, best effort, to cancel the run's other queued pods, after its first status (with
`engine_ready`) is in R2, so the desktop sees the claimant too.

- Strictly this run: it reads its own pod (`GET /v2/pods/{RUNPOD_POD_ID}`) for the run's pod
  name and goes on only when that name parses (`transcribe_contracts.pods.parse_pod_name`) and
  its run id equals `config.run_id`. It lists `GET /v2/queued-pods` (following
  `pagination.nextCursor` within the budget, at most `MAX_PAGES`) and cancels
  (`DELETE /v2/queued-pods/{id}`) only those whose name equals its own pod's name exactly,
  whose status is `QUEUED`, and whose `podId` is not its own. Pods and queued pods of another
  run carry another name and are never touched; deployed losers end themselves at their claim.
- It runs in a background thread; the run's end (`pipeline/ending.py` `close_run`) waits for
  it at most until `COMPETITOR_CANCEL_BUDGET_S` (60 s) ends. Nothing it does fails the run.
  Without the pod key, or outside Runpod, it makes no call.
- Every attempt is a `worker.log` line, "cancelling queued pod {id} of run {run_id}:
  {outcome}", plus one line with the counts; a `401` or `403` is logged once ("the pod key may
  not cancel queued pods; the desktop does it"). Whether the pod-scoped key may do this is not
  verified (`research/runpod.md` "Items to test" 12); the desktop and the reaper cancel what it
  leaves.
- It imports the entry's `entry/pod_api.ApiSession` (the key only to `api.runpod.io`, no
  redirects, no request or response data in errors); the import goes from the app to the
  entry, so the entry stays stdlib-only.

### The GPU report (the diagnostic)

`GpuDiagnostic` (contracts `diagnostic.py`) is the GPU report Q49 shows. It is built in the
worker's main process (`pipeline/diagnostic.py`) from the engine's `StartFailure` and the GPU
facts the engine sent first. It lives in a failed pod's `PodFailure` (before the claim) and in
a claimant's failed `RunStatus.diagnostic` (an engine that cannot start again; allowed only in a
`failed` status).

- An allow-list of fields, each `None` when unknown, and nothing else (never `os.environ`,
  never request or response data): the pod id and the time; `stage` (an open set:
  `model_load`, `self_test_decode`, `self_test_torch`, or `unknown` for a start that timed out,
  died or could not be spawned); the GPU name (NVML), compute capability, driver and the CUDA
  version it supports; the torch, CUDA build, cuDNN and CTranslate2 versions; the contracts
  schema version and the base image's `CUDA_VERSION`; the error and a traceback summary
  (exception types, at most `DIAGNOSTIC_FRAMES_MAX` (10) frames: file, line, function). Every
  field is bounded in the contract.
- Where the engine's part comes from: the engine process (`engine/startup.py`) sends a
  `StartFailure` (`engine/classes.py`, built in `engine/failure.py`): the stage, the sanitized
  error, the child's own bounded frames, and the runtime versions read before the models load
  by a never-raising reader. `EngineProcess.start` raises `EngineStartError` carrying it and
  keeps the versions in its GPU facts. A start without a report gets the stage `unknown`, the
  parent's facts and exception types and no frames. Should the diagnostic itself fail to
  build, a failed pod's report still carries one with the stage `unknown` and the sanitized
  error.
- Secrets: the error and the frames pass `engine/sanitize.py` `sanitized` (in `engine`, so the
  engine process uses it too): bounded to `DIAGNOSTIC_TEXT_MAX` (2000) characters, URL query
  strings dropped, URL user information, `Authorization`/`Bearer` values and
  `key=`/`secret=`/`token=`-like values redacted, and every occurrence of the worker's secret
  values (`WorkerConfig.redacted_values`: the R2 credentials and `RUNPOD_API_KEY`, values
  under `REDACT_MIN_CHARS` (8) skipped; in no repr or dump) replaced with `[redacted]`. The
  engine process gets those values through its spawn arguments, never its argv or environment.
- A5: a failed pod is an expected-rare incident and a diagnostic record for development, not
  a tuning signal: it is not fed into A5's pace data. A5's manual update of `docs/gpus.md` may
  note a GPU whose self-test failed.

### The desktop

- **Records** `queued_pods` in the payload (queued-pod id and GPU type id, in the plan's
  order), written with each `202` in the same write as its `launch_attempts` entry; the paths
  that follow, stop and settle a queued pod take the list instead of the single
  `queued_pod_id`, which stays the first one's for the run list. A queued pod's deployed
  `podId` is recorded on its entry when a read shows it, so a pod's GPU type is known.
- **Follows the claimant's status when a claim exists.** The refresh reads the pods and queued
  pods, then `claim.json` (one `GET`), then makes the gone, report and deadline decisions. A
  claim is used only when it names a recorded queued pod's `podId`, a pod listed under the
  run's name, or a pod that `GET /v2/pods/{id}` returns with the run's name; an unreadable claim
  makes no end decision in that refresh. Switching to the claimant resets the per-pod fields
  (the facts, `first_running_at`, the creation and deployment times, the status, the price), so
  the deadline and the pricing summary are the claimant's. Until a claim is recorded the run
  uses the name deadline.
- **Without a claim** the run follows any deployed pod of it, but a pod seen gone does not end
  the run while a recorded queued pod still waits or another live pod carries its name.
- **Failed pods** are listed (`runs/<run_id>/failed-`, one `LIST`, keys parsed with
  `claim_layout.parse_failed_pod_key`, reports read with `reading.read_pod_failure`) when a pod
  of the run is seen gone without a claim naming it, and once more at collection. Each is
  recorded once per pod id and shown as a GPU report (Q49: the **GPU report** button; the text
  file rendered from the payload in collection, with control and bidi characters stripped, a
  file only for a pod id of letters and digits), with the GPU's catalog name ("RTX PRO 4500
  failed its GPU self-test" or "could not start the transcription engine"). A claimant's final
  status with a diagnostic is a GPU report the same way.
- **The end**: the run ends `failed` (`worker_failed`) when nothing of it may still run or wait
  (no recorded queued pod waiting, no live pod under its name) and no claimant finished it;
  with failed pods and no claim, its error is the last failed pod's. Otherwise the run ends as
  today, from its claimant's final status.
- **Stopping the rest**: once a claim exists, the claimant cancels the other queued pods; the
  desktop is the backstop with the existing straggler logic (each recorded queued pod still
  waiting cancelled, each other live pod under the name terminated, verified), and the reaper
  past the name deadline. `end_run`, the deadline stop and `cancel_worker` stop the rest first;
  an unverified stop keeps the run open (`stop_unverified`).
- **Unchanged**, because every pod and queued pod carries the run's name: the activity check
  (Start stays refused while any of them waits), `may_still_run` and the lease window, the
  reaper, `reconcile_cloud` (losers of an open run are its `current` entries), resolving a
  `launching` run (every queued pod under the name is adopted).
- **Collection** deletes the run's objects, `failed-*` included, and `claim.json` last, so a
  pod that starts meanwhile finds no lease and writes nothing; `straggler_listed` leaves out the
  recorded queued pods that can no longer deploy (read ended, or deployed), so a queued pod the
  end's best-effort stop missed holds the collection back until it ends; one that deployed counts
  by its pod (`queue_records.pod_may_live`), so a pod the list does not show yet holds it back
  until its deploy settled.
- **The Cloud page and the CLI**: `RunProgress.queued_gpu_names` ("Waiting for a machine:
  queued on 3 GPU types (RTX A4500, RTX A5000, RTX A4000)"; with one, today's text) and the
  GPU reports (`gpu_reports`).
- **The pricing log** (§8): each queued create is an attempt (`launch step:` with `202`); each
  loser the desktop stops or sees end logs a `loser pod:` line; the `pricing summary:` adds
  `queued_gpus`, `losers`, `loser_cost_usd` and the failed pods' GPUs; `pod_s` and `cost_usd`
  are the claimant's.

### The app closed

- A queued pod that deploys while the app is closed starts, loads the models, runs its
  self-test, reads the lease, claims, gets `412` and ends itself. It costs its price for the
  start-up until the claim: the image pull and container start (4 min 17 s in the A5000 run,
  `docs/gpus.md`), the child's start, the model load and the self-test, the claim and the
  terminate call; about 5 to 6 min. Billing is per second (`research/runpod.md` §12).
- Per loser at 5 min, with the prices of `docs/gpus.md` (2026-11-30):
  - RTX A4500 and RTX A4000 ($0.25/h): about $0.021;
  - RTX A5000 ($0.27/h): about $0.023;
  - RTX 4000 Ada ($0.28/h): about $0.023;
  - RTX 3090 ($0.50/h): about $0.042;
  - RTX PRO 4500 ($0.72/h): about $0.060;
  - RTX 4090 ($0.89/h): about $0.074.
- Each queued pod deploys at most once, so a run has at most one loser per checked GPU other
  than the owner's. The worst case, all seven checked and a $0.25/h GPU winning, is six losers
  at $2.91/h together: about $0.24 per run. A slower start-up scales it (10 min doubles it).
  A pod whose self-test fails costs the same start-up and leaves the run to the others.
- A loser stuck before Python (an image pull failure, a crash loop) never reaches its claim.
  The reaper ends it at the name deadline, as it ends a single pod today (architecture §5.2,
  layer 4); the risk is today's, once per queued pod.
- The owner cancels the other queued pods once it claimed, so with the app closed they no
  longer wait until `expiresAt`. If the pod key may not cancel them, they keep waiting until
  `expiresAt` and block Start meanwhile, each may still deploy and cost a loser's start-up, and
  the app's next refresh stops them (the run is still open by the invariant).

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
  minutes (they only read it). Whether Runpod allows concurrent mounts of a Global Volume is not
  verified (`research/runpod.md` §3, "Items to test" 11). If it refuses, a later deploy fails
  (its queued pod `FAILED` or its pod `ERROR`), which does not harm the owner.
- **The account's queue limit** is not documented; a `409` keeps what was queued (above).
- **A claim that landed while R2 failed**: the claimant may not learn it owns the run and exit
  `EXIT_FAILED` after `CLAIM_BUDGET_S` without a status; the other pods then lose their claim,
  and the desktop ends the run `failed` once its claimant is gone. Rare: R2 must fail for
  minutes during one pod's claim, and a single pod fails in the same outage.
- **Every pod on a faulty GPU type**: each fails its self-test and leaves its report; the run
  ends `failed` with the GPU reports once nothing of it waits.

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
- **A3b Queue on every checked GPU, the first pod that passes its self-test claims the run**
  (worker, desktop backend and CLI; §5a) **(built)**
  - Two PRs, the worker's first: its image, under the `schema-<major>-claim` tag, must be
    published before the desktop whose template pins that tag (§5a "Only a claiming image").
  - Worker **(built)**:
    - contracts (schema 1.3, `claims.py`, `claim_layout.py`, `diagnostic.py`): `RunClaim`
      (`runs/<run_id>/claim.json`), `PodFailure` (`runs/<run_id>/failed-<pod_id>.json`, with
      its log `failed-<pod_id>.log`), `RunStatus.engine_ready` and the optional
      `RunStatus.diagnostic` (`GpuDiagnostic`, only in a failed status); the readers
      `read_run_claim` and `read_pod_failure`, the key parser `parse_failed_pod_key`;
    - `pipeline/runner.py`, `pipeline/starting.py`: the order of §5a "The worker" (plan, the
      prefetch and the engine with its self-test, the claim, then the status and the work);
      `pipeline/plan.py` only reads (`RunOverError` for a missing lease; invalid backups
      removed after the claim); `pipeline/pod_failure.py`: the failed pod's log and report;
    - `pipeline/claim.py`: the lease read, the conditional put, the read-back on `412` and on an
      ambiguous error, the retry until `CLAIM_BUDGET_S`, a lost claim exiting `EXIT_CLAIM_LOST`
      (87), on which the entry (`entry/supervisor.py`) ends the pod at once, also with
      `KEEP_POD_ALIVE`;
    - `pipeline/competitors.py`: the owner's cancel of the run's other `QUEUED` queued pods
      (A39 (d), (e)) by every claimant, after its first status is in R2, within
      `COMPETITOR_CANCEL_BUDGET_S`, through the entry's `ApiSession`;
    - `engine/classes.py`, `engine/host.py`, `engine/startup.py`, `engine/failure.py`,
      `engine/whisperx_engine.py`: the `StartFailure` on the pipe and the self-test's two
      steps; `pipeline/diagnostic.py` and `engine/sanitize.py`: the diagnostic and its
      sanitizer, `WorkerConfig.redacted_values`;
    - `release-worker.yml`: the `schema-<major>-claim` tag; `scripts/smoke_worker_image.py`
      asserts that the run's claim names the local pod.
  - Desktop **(built)**:
    - `runpod/constants.py`: `TEMPLATE_NAME` `transcribe-ui-worker-schema-<major>-claim` and
      `WORKER_IMAGE` `schema-<major>-claim`;
    - `creating.py`, `launch_walk.py`, `starting.py`, `pod_body.py`, `queue_records.py`: round 2
      and its outcome rules (a `201` keeps the queued pods made before it recorded; a cancel
      after a `202` answers `queued`); the payload's `queued_pods` and `multi_queue`;
      `RunInfo.queued_pods`; `LaunchAttempt.pod_id` and `queued_pod_id`;
    - `settling.py`, the launch lookup: adopt every queued pod under the run's name;
    - `refreshing.py` dispatches a multi-queue run to `multi_queue.py`,
      `multi_queue_base.py` and `multi_queue_unclaimed.py`: the queued pods read (a vanished
      one ends by the settle rule, from the earliest of its expiry, its cancel's
      acknowledgement and its first 404), the failed pods listed, the claim read after the pod
      reads, following only a claimant of the run (followed before, a recorded queued pod's,
      or listed under the run's exact name) with the per-pod fields reset, the "no claim"
      rule, the name deadline until a claim is recorded (`ending.py`), the end when nothing of
      the run may still run or wait;
    - `failed_reports.py`: the `failed-` listing (`failed_pods_prefix`,
      `parse_failed_pod_key`, `read_pod_failure`), the payload's `failed_pods` per pod id;
      `gpu_reports.py`: the GPU reports from them and from the claimant's failed status,
      written in collection, and their pointer lines; `worker_logs.py`: the failed pods' logs
      kept after `worker.log`;
    - `losing.py`, `halting.py`, `cancel.py`, `straggler_stops.py`, `stop_records.py`:
      `cancel_worker` and the deadline stop the whole run (the queued pods listed under its
      name recorded first), a best-effort stop of what is left when the run ends after its
      claimant, the user's stops of one entry never re-point it; `lingering.py`:
      `straggler_listed` leaves out the recorded queued pods that can no longer deploy; `collect.py`: `claim.json`
      and the failed pods' objects deleted with the rest;
    - `progress.py`, `queued_progress.py`: `RunProgress.queued_gpu_names`, `failed_gpus` and
      `gpu_reports`, with their English and Hungarian texts (`i18n/queued_texts.py`);
    - `estimate.py`: the losers' bound in the overall range's high end (`LOSER_STARTUP_S`);
    - `pricing.py`, `pricing_summary.py`: the round-2 `launch step:` lines (with
      `queued_pod_id`) and the summary's `queued_gpus` and `failed_gpus`;
    - the confirmation `launch_gpu_cost`'s changed sentence and the CLI catalog text;
    - the Alembic revisions `secure_gpus_payload` (the run payload keys of A2 and A3) and
      `multi_queue_payload` (those of A3b).
  - Deviations in the build (desktop):
    - the GUI (the GPU report button, the run panel's lines) stays in A4; its texts are ready
      in `i18n/queued_texts.py`;
    - a claim is verified without a read by id: a claimant neither recorded nor listed under
      the run's name is ignored until it is, so such a run waits for its deadline (rare: the
      app closed and Runpod forgot the queued pod);
    - the run follows a pod of it while no pod has claimed (the run shows `starting`), so its
      sightings are recorded; a failed pod is never followed, but while it may live the run
      stays open;
    - what the end's best-effort stop cannot stop stays a straggler (collection waits for it;
      the reaper and `reconcile_cloud` show it); the run is not kept open for it;
    - a cancel of the launch after a `202` answers `queued` (the cancelled request can send
      nothing more, so it cannot cancel the queued pods made); before any it ends
      `launch_failed`;
    - the A2 and A3 payload keys, which shipped without a revision, get `secure_gpus_payload`
      (architecture §3.8); A3b's get their own, `multi_queue_payload`.
  - Docs: architecture §3.7 (pod name, single worker, the cloud setup, launch, resolving,
    cancel, reconcile, monitoring, pricing log), §4 (`claim.json`, `failed-<pod_id>.json` and
    `.log`), §5.1 (the `-claim` tag), §5.2 (`EXIT_CLAIM_LOST`, the pod key's new use), §5.3
    (the order of the worker, the failed pod's report, the owner's cancel); `docs/cli.md`;
    `research/runpod.md` "Items to test" 11 and 12, once checked.
  - Tests:
    - worker (moto, the fake engine, a fake Runpod API): the claim's answers (won, `412`
      with another pod's or this pod's claim, an ambiguous answer, a missing claim back to the
      lease, R2 unreachable until the budget, an unreadable claim, a malformed pod id, a
      missing lease), each losing case writing nothing in R2 or the backup folder; the claim
      as the run's first write; an engine start or self-test failure writing only the failed
      pod's log and report (not overwritten by a restarted container; a refused write only
      logged), and another pod then claiming the run; a restored-only run claiming only after
      its self-test; run-wide failures and an engine that cannot start again after the claim
      ending the run with its failed status; no secret in a report or a status; the owner's
      cancel touching only this run's waiting queued pods, a refusal logged once, a slow API
      ended at the budget, no call without the pod key or outside Runpod; two claimants over
      the real `S3ObjectStore`;
    - contracts: the schema snapshots of `RunClaim` and `PodFailure`, their validators and
      keys, a diagnostic only in a failed status;
    - desktop: round 2's outcomes (all `400`, a `201` after `202`s, a `409`, the budget, an
      ambiguous create); the claim step (order, switch with the per-pod fields reset, a claim
      naming an unverified pod, a claimant that left the pod list, an unreadable claim, the
      name deadline); a pod gone without a claim while another queued pod waits keeps the run
      open; failed pods recorded once per pod id and shown as GPU reports, also from a
      collection after the app was closed; the end when nothing may run or wait, `failed` with
      the last failed pod's error; the backstop stops once a claim exists and on every end,
      each verified; collection (`claim.json` last, the recorded queued pods excluded from
      `straggler_listed`); the losers' cost bound and the pricing lines.
  - After A3. **High effort** (desktop and worker concurrency and failure handling, CLAUDE.md
    "Effort"). Size: L (worker M, desktop L).
- **A4 GUI** (after A3b) **(built)**
  - Scope:
    - the start dialog's "GPUs" section (§7): the rows in the response's order, the
      cheapest's box checked and disabled, the speed-source marks, the lines below the grid,
      the boxes disabled while launching, a re-plan on every change of the checked set, the
      pre-fill from `get_recent_gpus` (the cheapest only if it fails), and Start with
      `gpu_types` and `remember`;
    - the cost question box (§7);
    - the dialog's changed notices naming the GPUs (§7);
    - the plan section's cost line as the overall range;
    - the run panel's GPU, its "queued on N GPU types" line, and one line per failed pod
      ("RTX PRO 4500 failed its GPU self-test"; A3b, §5a "The desktop"), also in the run
      history; the run history's **GPU report** row button beside **Worker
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
    - the run panel's GPU text, and the failed pods' lines;
    - the **GPU report** button shows only on a run with a kept report and opens it with the
      system's viewer (the open call recorded, as the Worker log button's test does); a row
      with both buttons shows both in its action cell; the action column shows for a run with
      a report but no worker log.
  - Size: M.
  - Deviations in the build:
    - the amounts are written as the rest of the app writes them ("0.27 USD/h", "100 h of
      audio ≈ 0.84 USD (rough)", "These jobs: 0.30 USD to 1.10 USD"), not with "$";
    - the GPUs' display data is in `gui/cloud/gpu_display.py` (`plan_display.py` holds the plan's
      rows and uses it); the dialog's model is split into `start_planning.py` (opening, the
      recent GPUs, the plan) and `start.py` (the launch and its answers), its widgets into
      `plan_section.py`, `start_options.py` (the GPUs, the wait, test mode, the cost question)
      and `start_view.py`;
    - while waiting on several GPU types, the run panel's Status row reads the "queued on N GPU
      types" text instead of the stage's; the failed GPUs are a row of the panel ("Failed
      GPUs"), and in the history they follow the outcome in its cell;
    - a run with several GPU reports has one **GPU report** button that opens each of them;
    - with the architect's feedback of 2026-11-30 (requirements "Runpod control"), the wait for
      a machine is a spin box in whole hours (1 to 24, the default 1 h) instead of the list.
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
  queues every checked GPU and lets the first pod to pass its self-test claim the run.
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
