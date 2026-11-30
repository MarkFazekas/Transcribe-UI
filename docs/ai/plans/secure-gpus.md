# Plan: several GPU types on Secure Cloud

One of the architect's three plans (`docs/human/requirements.md` "Cloud GPU types and Community
Cloud"; the others are general S3 compatibility and `plans/community-cloud.md`). Today the app
requests exactly one GPU type, `NVIDIA RTX A5000` (`runs/constants.py` `GPU_TYPE_ID`), on Secure
Cloud (`POD_CLOUD`), and the catalog of 2026-11-30 morning showed no free A5000 there. This plan
replaces the single type with an ordered list of candidate GPU types on Secure Cloud. The RTX
A4500 is the first addition.

The design it builds on: `architecture.md` §3.7 (launch, plan and estimate, resolving and
cancelling runs, monitoring and the remaining time), §5 (worker image, pipeline, phase log),
`research/runpod.md` §1, §2, §12 (one GPU type per create, catalog, cloud tiers) and
`research/runpod-run-2026-11-30.md` (the measured pace on the A5000).

Open questions: A35 and A37 (`questions-for-architect.md`). The GPU choice is made in the
start dialog (§7). Nothing in this plan starts anything on
Runpod; the measurements below come from the architect's approved runs.

## 1. Facts the plan rests on

- A pod create takes one GPU type. v2 has no list and no fallback ("This endpoint places one
  specific GPU type ... it does not fall back to a different GPU"). Pools are for serverless
  only. Runpod's own pattern is one create per candidate, in order of preference
  (`research/runpod.md` §12).
- `queue` (deploy when available) belongs to one create, so to one GPU type, and to Secure
  Cloud only.
- Secure prices per GPU hour and VRAM:
  - RTX A5000: $0.27, 24 GB;
  - RTX A4500: $0.25, 20 GB;
  - RTX 4000 Ada: $0.28, 20 GB;
  - RTX A4000: $0.25, 16 GB;
  - RTX 3090: $0.50, 24 GB.
- Measured on the A5000 (normal mode): about 33.8 times real time. A 59.5 h run took about 113
  min of pod time (start-up about 4.3 min, transcription 108.6 min), so about $0.51 at $0.27/h.
- The A4500's GPU-bound speed is estimated at about 0.85 of the A5000's (data sheet ratios,
  `research/runpod.md` §12). This is an estimate, not a measurement.
- The source of the speed factors: `docs/gpus.md` (Runpod's Whisper article, derived estimates
  for the GPUs it does not measure, and our measured runs, with the cost per 100 h of audio).

## 2. The candidate list

- A list of candidates. Each entry has the GPU type id, a display name, its memory (GB), a
  speed factor (relative to the A5000) and whether that factor is measured, a fallback price,
  and an `enabled` flag. All candidates are Secure Cloud.
- The default list lives in `runs/constants.py`. The launch, the plan and the remaining time get
  it injected through the backend's Runpod port (`api/ports.py`), so tests pass a list with the
  A4500 enabled instead of patching a module constant.
- The first list (A35): RTX A5000 and RTX A4500.
  - The list's order is not the launch order. Each plan orders the offered candidates by their
    cost per 100 h of audio, cheapest first (§7), and the launch follows that order (§5).
  - With the prices of 2026-11-30 the A5000 comes first: about $0.84 per 100 h against the
    A4500's $0.91. The A4500 is cheaper per GPU hour ($0.25 against $0.27) but slower (0.85),
    so dearer per audio hour ($0.25 / 0.85 ≈ $0.29 against $0.27, about 9%) [I].
  - The A4500 entry ships disabled until the memory gate below has passed (A37). A disabled
    candidate is not offered: the plan does not list it, the start dialog does not show it, and
    a request that names it is refused (§7).
- Not proposed now:
  - RTX 4000 Ada is dearer than the A4500 and has about half the A5000's memory bandwidth
    (Whisper's decoder is memory-bound).
  - RTX A4000 costs the same as the A4500 and is slower (about 0.7x).
  - RTX 3090 costs $0.50 on Secure Cloud.
  - Adding one later is one list entry plus a measurement.
- Pool against type: a pod cannot request a pool (`AMPERE_16`), and the A4500's pool also holds
  slower cards, so the list names types.

## 3. VRAM, batch size and the memory gate

- The worker runs `large-v3` fp16 at batch 16 (`engine/constants.py` `BATCH_SIZE`) with one
  wav2vec2-large alignment model (about 1.3 GB of fp32 weights). WhisperX's README gives
  "<8GB" only for `large-v2` with beam 5 at its default batch. [I] Our peak is likely well
  below 20 GB, but it has not been measured, and the worker logs no GPU memory yet.
- The gate: part A1 adds a GPU memory log. The A4500 entry is enabled (one constant, part A4)
  only after an approved run has logged the peak device memory and it stays at or below 16 GB
  (80% of the A4500's 20 GB). A higher peak means a per-GPU batch size before the A4500 is
  enabled.
- Careful mode (batch 1, beam 5, sequential; architecture §5.3) has its own peak. [I] It is
  probably below batched normal mode's, but that is not measured. So the gate run includes at
  least one careful job, and the gate is the higher of the two peaks. Without a careful job in
  that run, the gate is not passed.
- Batch size: 16 on every enabled candidate; no per-GPU setting unless the gate asks for one.
- If a run still runs out of GPU memory on a candidate: each job's engine error fails only that
  job (architecture §5.3), so every job of the run may fail one by one. The pod then ends as
  usual, the user pays the start-up and the time used, and Retry runs the jobs again (possibly
  on the same GPU type).

## 4. CUDA

- The same `minCudaVersion: "12.8"` for every candidate (the image is CUDA 12.8). The A4500's
  hosts report CUDA 12.4, 12.8, 13.0 and 13.2; the A5000's report 12.4, 12.8, 13.0, 13.1 and
  13.2.
- In the second catalog read, only 13.x hosts of either type had capacity. So whether the CUDA
  12.8 image runs on a 13.x driver (`research/runpod.md` "Items to test" 4) matters for both.
  Part A2 records the pod's `cudaVersion`, and A1 logs the driver's version, so the next run
  answers it.

## 5. How the launch picks

The lease (`runs/<run_id>/launch.json`) is written once, before the sequence, as today. Then
the launch makes one create per checked candidate (§7), all with the run's pod name, in the
plan's order (cheapest first):

1. Each checked candidate in order, without `queue` (an immediate try). With only one checked
   candidate (the cheapest) this step is skipped: the queued create below tries it first
   anyway.
2. Last, the first (cheapest) candidate again with `queue: {expiresAt}`, today's request. It
   again tries to deploy first, and queues only on a capacity failure.

With both GPUs checked and today's prices that is A5000, A4500, queued A5000. With only the
cheapest checked (the default, and the only choice while the A4500 is disabled), the sequence is
just today's single queued create. An unchecked candidate is never tried.

The queue's `expiresAt`:

- It is the launch's, computed once at the start as today. The pod name's deadline rests on it,
  so it is never moved later.
- The earlier steps shorten the wait the user chose. Normally that is by seconds, but slow
  creates can use up to the sequence budget below (4 min).
- If less than 60 s of it is left when the last step is sent, the last step goes without
  `queue` (an immediate try only). So it is never sent in the past.
- With the shortest wait (5 min, `WAIT_MIN_S`), a sequence that used most of its budget
  therefore nearly always sends its last step without `queue`. With a normal, seconds-long
  sequence the queue is sent as today.

The sequence budget and the lease window:

- The invariant: the last create is sent early enough that its pod (or queued pod) is listed by
  Runpod before the run's lease lapses on other computers.
  - The lease is written once, before the sequence. Another computer drops a lease older than
    its window, measured from R2's write time, when no live Runpod entry names the run
    (`runs/leases.py` `LAUNCH_SETTLE`).
  - Until a create succeeds and the lists show its result, no entry names the run. The list
    lag after a create is real: architecture §3.7 waits `LAUNCH_SETTLE_S` (600 s) before an
    empty lookup counts.
- The budget starts on this computer's clock just before `write_lease`. No step starts more
  than `LAUNCH_SEQUENCE_BUDGET_S` (240 s) after that.
- One create's bound, derived from the Runpod client's constants (`runpod/constants.py`) and
  kept as `CREATE_BOUND_S`:
  `MAX_ATTEMPTS × (CONNECT_TIMEOUT_S + READ_TIMEOUT_S) + (MAX_ATTEMPTS − 1) × RETRY_AFTER_MAX_S`
  = 5 × (10 + 30) + 4 × 60 = 440 s. (The backoff, at most `RETRY_MAX_DELAY_S` 30 s, is below
  `RETRY_AFTER_MAX_S`. A sent request that timed out is ambiguous and ends the sequence.)
- So the last create is sent at most `LAUNCH_SEQUENCE_BUDGET_S` + `CREATE_BOUND_S` = 680 s
  after the budget started.
- Its result needs up to `LAUNCH_SETTLE_S` of list lag. On top of that, `HEARTBEAT_MARGIN_S`
  (300 s) covers the clock difference between this computer and R2's write time.
- The window today is `LAUNCH_SETTLE_S` + `HEARTBEAT_MARGIN_S` = 900 s, which would leave only
  220 s for the lag after a late create. The plan takes the safe option: A2 derives the window
  in `runs/leases.py` as
  `LAUNCH_SETTLE_S + LAUNCH_SEQUENCE_BUDGET_S + CREATE_BOUND_S + HEARTBEAT_MARGIN_S`
  = 600 + 240 + 440 + 300 = 1580 s (about 26 min).
  - The cost: the lease of a launch that died before creating anything blocks other computers'
    starts about 11 min longer than today (26 instead of 15 min). That is rare, and the block
    names the run.
  - The alternative, keeping 900 s and accepting the shrunken lag allowance, risks a second
    worker on another computer; it is not taken.
- A unit test asserts the inequality: the lease window ≥ `LAUNCH_SEQUENCE_BUDGET_S` +
  `CREATE_BOUND_S` + `LAUNCH_SETTLE_S` + `HEARTBEAT_MARGIN_S`, with `CREATE_BOUND_S` computed
  from the Runpod constants, so a later change to the timeouts or attempts cannot silently
  break it.
- `runs/activity.py`'s docstring says `LAUNCH_SETTLE_S` alone for the lease window; A2 corrects
  it.
- A step that the budget no longer allows is not sent. The last answer received is then mapped
  as the last step's: a `400` gives `launch_refused`, a `403` the key code. In normal operation
  the whole sequence takes seconds.
- The budget can already be spent before step 1, after a slow lease write or a slow
  `concurrent_leases` listing (`runs/starting.py`). Then nothing is sent: the run ends
  `launch_failed` with `posted` false, and the answer is a new code, `launch_too_slow` ("the
  start took too long; nothing was created; start again").

Outcomes per step:

- A `201` ends the sequence (`outcome` `pod`). A `202` on the last step is today's `queued`.
- A `400` (a rule or no capacity: indistinguishable, `research/runpod.md` §12) or a `403` (no
  access to that GPU's pool) on a step before the last goes on to the next step.
- The last step's answer is mapped exactly as today (`runs/errors.py` `launch_refusal`):
  - `401`, `403` and a failed connection give the key and reachability codes (`403`:
    `runpod_key_missing_scope`);
  - any other `4xx` gives `launch_refused` with the HTTP status.
  So a key without pod write access, which gets `403` on every step, still ends with the key
  code. So does a plan without deploy-when-available, which gets `403` on the queued step.
- On a step before the last, any other answer stops the sequence and is mapped as today. That
  includes `401`, a failed connection, `402` (no balance), `409` (account limits or a full
  queue), `413`, `422`, a `429` that is still there after the retries, and every other `4xx`.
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
- The payload keeps the candidates and each step's GPU and HTTP status (`launch_attempts`), for
  the log and support.
- The runs lock is held for the whole sequence, as today: at most `LAUNCH_SEQUENCE_BUDGET_S` +
  `CREATE_BOUND_S` (680 s, about 11 min) after the lease write, normally seconds. Requests
  that need the lock wait meanwhile.
- The pod name's deadline does not change: every step uses the launch's `expiresAt`, so a pod
  that starts at an immediate step gets the same, later-than-needed deadline as today's
  immediate deploy.
- The bodies of all steps are identical except `gpu.id` and, on the last step only, `queue`.

Rejected alternatives:

- One queued pod per GPU type: two may deploy (two workers, double bill), against the
  single-worker rule and the plan's queue limit.
- Retrying the A4500 from the desktop while the A5000 waits in the queue: a queued pod that
  deploys during that create gives two pods. It needs a "stop the other" path and works only
  while the app is open. It could come later if waits stay long (§10).
- Queuing the A4500 instead, or whichever type the catalog shows more of: the catalog is a
  sample and reserves nothing. A35 offers it as an alternative.
- Ordering by the catalog's availability: the catalog is a sample and reserves nothing. The
  order follows the catalog's prices only (§7).

## 6. Time, cost and limits

- `MAX_RUNTIME_S` is unchanged. Its pessimistic 0.2 × 2 s per second of audio is more than ten
  times the expected 0.035 s on an A4500, and its 20 min start-up allowance covers either GPU.
- The plan's overall cost range (`plan_launch`) covers every checked candidate (§7):
  - the low end is the least of their lows: price × (5 min + audio × 0.03 / speed);
  - the high end is the largest of their highs: price × (20 min + audio × 0.1 / speed);
  - each price is the catalog's Secure price, else the candidate's fallback constant (A5000
    0.27, A4500 0.25), with the `note`.
- The plan lists the offered candidates with their figures (`gpu_options`, §7), and its
  `fingerprint` also hashes the checked candidate ids in their order, so a confirmation never
  starts a launch on another set or order.
- Cost so far is unchanged: it uses the pod's own `cost` (USD/h), which is the actual GPU's
  price.
- The remaining time before the first result (`runs/remaining.py`) divides every use of
  `EXPECTED_REAL_TIME_FACTOR` by the speed factor of the GPU the pod reports. That means the
  typical pace, the other computers' share (`unknown_s`) and the largest job's time
  (`_largest_job_s`). The remaining time exists only for a `running` run (`runs/remaining.py`
  gives None for every other status, so a launching or queued run has none).
- The GPU is recorded on every path that makes a run `running`, from the pod it holds: a create
  that returned a pod (`runs/creating.py`), a pod adopted by its name and a queued pod's
  deployed pod (`runs/refreshing.py`) all have the listed or returned `Pod`, whose parser
  reads `gpu.id` (§7). So the fallback below is rare.
- The fallback, for a running run whose pod GPU is not recorded yet (a pod answer without
  `gpu.id`): the factor of the first (cheapest) checked candidate. The launch keeps the order
  in the run: `insert_run` (`runs/starting.py`) writes `gpu_candidates`, the checked ids in
  the plan's order, into the payload before the first send (`launch_attempts` exists only
  after a send). A payload without it (a run of an older version) uses the A5000's 1.0.
- Once a result exists, the measured pace takes over as today. The 7 min start-up stays, since
  the image is the same.
- Speed factors: A5000 1.0 (measured); A4500 0.85 (estimate) until the first A4500 run measures
  it.
- The account's spending limit still applies; there is no in-app limit (requirements "Runpod
  control").

## 7. Choosing the GPUs, and what the run records

The requirement (requirements "Cloud GPU types and Community Cloud"): the GPUs are
chosen with checkboxes, the cheapest at the top and always checked; next to each, what 100 h of
audio costs on average, and the estimated total.

Where the choice is made:

- In the start dialog (`gui/cloud/start_view.py` `StartDialog`), in a "GPUs" section between
  the plan and the wait for a machine. Not on a Settings page: the estimated total is the cost
  of the jobs being started, which only the start dialog's plan knows.
- The dialog remembers the checked GPUs for the next start, as the New job page remembers the
  last folder (`get_recent_folder`, `scan_tree` `remember`):
  - `launch_worker` takes `remember` (the GUI sets it while the GPUs section is shown, below).
    Every `LaunchWorkerResponse` remembers the choice, whatever its `outcome` (`pod`, `queued`,
    `unconfirmed` or `ended`, `runs/responses.py`): the user started. A `needs_confirmation` or
    an error does not.
  - The backend stores the checked ids (the cheapest included) in `recent_gpus.json` in the
    data folder (`RECENT_GPUS_FILE_NAME` in `state/constants.py`, the `recent_gpus_file`
    property in `state/paths.py`, as for `recent_folder.json`), written atomically by
    `runs/recent_gpus.py` like `discovery/recent.py`. A failed write is only logged.
  - `get_recent_gpus` answers the stored ids, without those that are no longer offered (an
    unknown or disabled id); none stored answers an empty list. It needs no database and no
    network: it reads the file and the candidate list from the Runpod port, which every request
    context has (`check_runpod_key` and `setup_cloud` use it too). So it is listed in
    `api/local_handlers.py` and works while another process holds the writer lock.
  - Opening the dialog becomes two dependent requests: `get_recent_gpus`, then `plan_launch`
    with its answer as `gpu_types`. If `get_recent_gpus` fails (an unreadable file answers an
    empty list; any other error is logged), the dialog plans with no extra GPUs: the cheapest
    only.
  - It is not a field of the settings: request handling never reads the settings
    (`state/settings.py`, plan m5 §1), and the start's choice is not a preference the user edits
    on a Settings page.

The order and the cheapest:

- The backend orders the offered candidates by their cost per 100 h of audio, cheapest first:
  price × (`EXPECTED_STARTUP_S` + 100 h × `EXPECTED_REAL_TIME_FACTOR` / speed factor). That is
  one start-up per 100 h at the typical pace (remaining time's constants, 7 min and 0.03), not
  the price per GPU hour.
  - With the prices of 2026-11-30: A5000 $0.27 × (7 min + 180 min) ≈ $0.84; A4500 $0.25 ×
    (7 min + 180 min / 0.85) ≈ $0.91. The measured run gives about $0.86 per 100 h on the
    A5000 ($0.51 for 59.5 h), so the figure is close to what a run costs.
  - So the A4500 ($0.25/h) comes after the A5000 ($0.27/h): cheaper per GPU hour, dearer per
    audio hour.
  - The basis is fixed (100 h), not the run's own audio, so the order does not depend on the
    size of the run. Equal figures keep the list's order.
- That order is the launch order (§5): the first is tried first and gets the queue.
- The first (cheapest) is always checked: the backend adds it to the checked set whether or not
  the request names it, and the dialog shows its box checked and disabled.

The requests (the same for the GUI and the CLI):

- `plan_launch` and `launch_worker` take `gpu_types`: the GPU type ids checked besides the
  cheapest (it may be named too; the order and repeats do not matter: the same set gives the
  same plan and fingerprint). The default is empty: the cheapest only.
- The GUI sends every checked id, the cheapest included. So when a price change makes another
  GPU the cheapest, every GPU the user saw checked stays checked; only the order and the
  required row change, and Start's confirmation says the GPUs changed (below).
- An id that is not offered (unknown or disabled) is refused with a new error code,
  `gpu_type_unknown` (English and Hungarian texts); its details list the offered ids.
- The CLI has no per-action options (every action is a JSON request, `docs/cli.md`), so its
  equivalent of a repeatable `--gpu` is the `gpu_types` field. A request without it means the
  cheapest only, never the remembered set: the same request must give the same response from
  every frontend. A script that wants the remembered set reads `get_recent_gpus` and passes it.

The response (`LaunchPlan`):

- `gpu_options`: every offered candidate, in the order above. Each has:
  - `gpu_type_id`, `name`, `vram_gb`;
  - `price_per_hour_usd` and `price_source` (`catalog` or `fallback`);
  - `speed_factor` and `speed_measured`;
  - `per_100h_usd`, the cost per 100 h of audio above;
  - `cost`, the estimated cost range of the jobs being started on that GPU (`cost_estimate`
    with that GPU's price and speed; in test mode its test-mode range);
  - `checked`, and `required` (true for the cheapest only).
- `cost`: the overall range across the checked GPUs. The low end is the least of their lows, the
  high end the largest of their highs (§6). Its `price_per_hour_usd` is the cheapest's. Its
  `price_source` is `fallback`, with the `note`, when any checked GPU's price is the fallback,
  else `catalog` with no note, so `CostEstimate` keeps its rule (`catalog` exactly when `note`
  is None, `runs/estimate.py`). Each option's own `cost` says which price it used.
- `fingerprint`: also hashes the checked ids in their order (§6).

Prices:

- Every plan reads the catalog (one listing read for all candidates, the `catalog:read` scope
  the key already needs), as today's estimate does for the A5000. A candidate the catalog does
  not list, or a catalog that cannot be read, gives that candidate's fallback constant with the
  note, never an error. Today's notes (`runs/estimate.py` `catalog_price`) say "the GPU"; the
  note now names the GPUs on their fallback price ("The Runpod price list does not list the
  RTX A4500; the estimate uses its usual price.").
- Stale prices: the dialog's figures are as fresh as its last plan, which is read when the
  dialog opens, on every change of the checked set or test mode, and again by `launch_worker`.
  If the order or the cheapest changed in between (a price change), the fingerprint differs
  and the launch answers `needs_confirmation` with the new plan, shown with today's "The work
  changed" notice. A price change that keeps the order is not asked about again (as today);
  the cost so far uses the pod's own price.
- The texts of a changed plan name the GPUs too (English and Hungarian); today they name only
  the work, the time limit and the test mode:
  - the confirmation (`runs/planning.py` `confirmation()`): "The plan changed since it was
    confirmed (the work, the runtime limit, the test mode, or the GPUs and their order)."; its
    summary adds the checked GPUs ("on RTX A5000, then RTX A4500"), and its details
    `gpu_types` (the checked ids in order) and `gpu_names` (their display names, in the same
    order; an id such as "NVIDIA RTX A5000" is not a display name);
  - the CLI's text of the same code (`i18n/code_texts.py` `_launch_plan`, which reads the flat
    details): the GPUs from `gpu_names`;
  - the dialog's notices (`gui/cloud/start_view.py` "The work changed since you saw it ..." and
    `gui/cloud/start.py` "Your earlier Start started nothing, as the work changed ..."): "the
    work or the GPUs changed".
- The fallback constants are list prices dated in their comments (`runs/constants.py`), and are
  updated when a recorded catalog read (`research/`) shows a change.

The A37 gate: a candidate that is not enabled is not offered, so the A4500 row is hidden until
part A4 enables it. A row that could not be checked in this version, with a reason about a GPU
memory measurement, would only raise questions.

With only one GPU offered (until A4) there is nothing to choose, so the whole GPUs section is
hidden: no lone disabled checkbox. The plan section's cost line then stays as today, with the
price per hour, and the GUI sends no `remember`, so a non-choice is never stored. A3 can thus
ship before A4.

The GUI (part A3; display data Qt-free in `gui/cloud/plan_display.py`):

- The section is shown when `gpu_options` has more than one entry. It is a grid with one row
  per entry, in the response's order:
  - a checkbox with the GPU's name (its accessible name too);
  - the memory ("24 GB");
  - the price per hour ("$0.27/h");
  - "100 h of audio ≈ $0.84". Where `speed_measured` is false the figure is marked as an
    estimate ("≈ $0.91*", and a line below the grid: "* Speed estimated, not yet measured.");
  - "These jobs: $0.30 to $1.10", the row's `cost`.
- The cheapest's box is checked and disabled, with the tooltip "The cheapest GPU is always
  used."
- Below the grid, two lines: "Ordered by the cost of 100 h of audio; the cheapest is always
  used." and "The machine starts on the first free GPU from the top; if none is free, Runpod
  waits for the top one."
- The plan section's cost line ("Estimated cost: {low} to {high} ({price} per hour)") becomes
  the overall range, "Estimated cost with the checked GPUs: {low} to {high}"; the price per
  hour moves to the rows. The fallback note stays once, as today.
- The boxes are disabled while the phase is `launching`, as the test-mode box is
  (`start_view.py` `show_form`).
- Checking or unchecking a box plans again (`plan_launch` with the new `gpu_types`), as test
  mode does today (`plan_again`). Start sends `launch_worker` with the dialog's `gpu_types`, the
  plan's fingerprint and `remember`.

What the run records:

- From the pod read (`refresh_status`, `resolve_launching`), the run records `gpu_type_id`,
  `cuda_version` and `data_center_id` in its payload.
- The new payload fields are optional, so a run stored by an older version still loads.
- `RunProgress.gpu_name` gives the GPU's display name, None until a pod was read. The run panel
  on the Cloud page and the CLI show which machine the run got, next to the price they show
  today.

## 8. What to measure

The next approved run (on the A5000, the only enabled type until the gate):

- The W1 phase sums (aligner, load, asr, align, wait, build, upload; architecture §5.3) give the
  GPU-bound share `s` = (asr + align) / the total. Only that share slows down on a slower GPU.
  - The A4500's effective pace is about `1 / (s / 0.85 + 1 − s)`; for example, `s` = 0.7 gives
    about 0.89 of the A5000's pace.
- Part A1's GPU lines: the peak device memory (the gate in §3), the GPU name and the driver's
  CUDA version.
- The `wait` phase: above zero means the CPU side (ffmpeg decode, Silero VAD) or the prefetch
  holds the GPU back. The A4500 hosts guarantee 8 vCPU per GPU against the A5000's 9
  (`minVcpuCount`), so a CPU-bound run would not slow down by the GPU ratio.

The first run on an A4500 gives its measured pace (normal mode, times real time), which replaces
the 0.85 estimate.

## 9. Parts

- **A1 Worker GPU log** (worker only; best before the next approved run)
  - Everything GPU-related is read in the engine process (`engine/host.py`, the spawned
    child, which already holds the only CUDA context) or through NVML. The parent never calls
    `torch.cuda`: a second CUDA context would add its own memory to the device-wide figure.
  - At the engine's start, the log gets:
    - the GPU name and total memory;
    - the CUDA version torch was built for (`torch.version.cuda`, in the child);
    - the driver's version and the CUDA version it supports, from NVML (`libnvidia-ml.so.1`,
      which the NVIDIA container runtime mounts [I, the first run shows it], read through
      `ctypes`, so no new dependency; torch has no driver version).
  - In the engine process, a sampler thread reads NVML's device-wide memory in use every 0.5 s
    while a job's engine step runs. Device-wide means it includes CTranslate2's allocations,
    which torch's counters do not see. A sample taken only after the step would miss the
    in-batch peak.
  - The step's peak travels back to the parent with the engine's phase times. Each job's
    `engine phases:` line shows it, and the run's summary shows the highest (log only, never
    in a result, as the phase times; architecture §5.3).
  - If NVML is missing, the lines say so, and nothing fails.
  - Docs: architecture §5.3 "Phase times".
  - Tests: the fake engine and a fake sampler report fixed figures, and a flow test checks the
    lines and the summary.
  - Size: S. Normal effort.
- **A2 Ordered GPU candidates in the launch** (desktop backend and CLI; the A4500 entry
  disabled)
  - Code changes:
    - `runs/constants.py`: the default candidates replace `GPU_TYPE_ID` and
      `FALLBACK_PRICE_PER_HOUR`. The new `PER_100H_AUDIO_S` (360 000) is the basis of the
      cost per 100 h of audio. Its comment says why that figure uses `EXPECTED_STARTUP_S` (the
      typical start-up, 7 min) and `EXPECTED_REAL_TIME_FACTOR`, while the cost range uses
      `COST_STARTUP_LOW_S`/`COST_STARTUP_HIGH_S` and its two factors: the figure is an
      average for comparing GPUs, the range bounds one run's cost. The new
      `LAUNCH_SEQUENCE_BUDGET_S` and `CREATE_BOUND_S` are added (the latter computed from
      `runpod/constants.py`). The list is injected through the Runpod port (§2).
    - `pod_body.py`: a body per step.
    - `creating.py`, `starting.py`: the sequence, its budget (started just before
      `write_lease`; spent before step 1 gives `launch_too_slow`) and the outcome rules of §5.
    - `runs/leases.py`: the lease window becomes `LAUNCH_SETTLE_S + LAUNCH_SEQUENCE_BUDGET_S +
      CREATE_BOUND_S + HEARTBEAT_MARGIN_S` (§5). This also closes today's smaller gap: a
      single create slowed by 429s already eats into the 900 s.
    - `activity.py`: its docstring's lease window is corrected (§5).
    - The error code `launch_too_slow`, with its English and Hungarian texts.
    - `estimate.py`: per candidate its cost per 100 h of audio and its `cost_estimate` (with
      its speed factor); the order by that figure; the cheapest always checked; the overall
      range across the checked GPUs; the fingerprint over the checked ids in order (§6, §7).
    - The catalog: one listing read gives every candidate's Secure price (replacing
      `secure_price` per type), with each missing one on its fallback.
    - The requests: `gpu_types` on `plan_launch` and `launch_worker`; `remember` on
      `launch_worker`; the comment of `confirm_fingerprint` (`runs/classes.py`: "`plan_launch`
      with the same `test_mode`" becomes "with the same `test_mode` and `gpu_types`"); the new
      `get_recent_gpus` (a local handler), `runs/recent_gpus.py`, `RECENT_GPUS_FILE_NAME` and
      `recent_gpus_file` (§7).
    - The confirmation's changed text, summary and details, and the CLI's code text, in
      English and Hungarian (§7).
    - The error code `gpu_type_unknown`, with its English and Hungarian texts.
    - `LaunchPlan.gpu_options` (§7).
    - The payload: `gpu_candidates` (written by `insert_run`), `launch_attempts`,
      `gpu_type_id`, `cuda_version`, `data_center_id`, all optional.
    - The pod parser reads `gpu.id`, `cudaVersion` and `dataCenterId`.
    - `remaining.py`: the speed factor, as in §6.
    - `RunProgress.gpu_name`, shown by the CLI.
  - Docs:
    - architecture §3.7: the "Pod name" bullet ("Every launch sends `queue`"), the
      `POST /v2/pods` bullet, "Plan and estimate", "Launch" step 5 (one POST becomes the
      sequence) and its key-code sentence (only the last step's `401`/`403` gives the key
      code), the client's create-retry sentence ("A create retries only a 429 ..."; per create,
      unchanged, plus the sequence budget), and the progress fields;
    - architecture §3.7 "Run activity" (the lease clause: the new window);
    - architecture §3.9 "Run scope" ("single `POST /v2/pods`" after the lease write, and the
      lease window);
    - `plans/m5.md` §1 "Create calls are never re-sent" (still true per create; the sequence
      stops at an ambiguous one);
    - `docs/cli.md` (`gpu_types`, `remember`, `get_recent_gpus`, `gpu_options`, the overall
      `cost`, `gpu_type_unknown`, `gpu_name`), with `get_recent_gpus` in its request reference
      and among the requests that need no database;
    - architecture: the list of requests that need no database (§3.8, next to the writer
      lock) and the "Plan and estimate" bullet in §3.7 (`get_recent_gpus`);
    - the README's three RTX A5000 mentions, once A35 is answered.
  - Tests (flow, fake Runpod transport; the A4500 entry enabled in the test settings):
    - A5000 `201`;
    - A5000 `400` → A4500 `201`;
    - both `400` → queued A5000 `202`;
    - `403` on step 1 goes on;
    - `403` on all three steps gives the key code;
    - budget spent after a `403` on step 1: no further step, the key code (the last answer
      mapped as the last step's);
    - budget spent before step 1 (a slow lease listing, injected clock): nothing sent,
      `launch_failed` with `posted` false, `launch_too_slow`;
    - the unit test of the lease-window inequality (§5);
    - `402` stops after step 1;
    - `429` on step 2 is retried there;
    - an ambiguous create on step 2 sends nothing more and adopts by name;
    - a cancel between steps;
    - a crash between steps (the run stays `launching` and settles from the last
      `sending_at`);
    - `400` on every step gives `launch_refused`;
    - the last step goes without `queue` when less than 60 s of the wait is left;
    - once the sequence budget is spent after step 1 (injected clock), no further step is sent
      and the last answer gives `launch_refused`;
    - a crash right after a `201` on step 2: the run is resolved by name and adopts that pod;
    - with the A4500 disabled (the default list), the launch sends a single queued body
      identical to today's;
    - the bodies differ only in `gpu.id` and the last step's `queue`;
    - only the checked candidates are tried, in the plan's order; an unchecked one never is;
    - only the cheapest checked (the default `gpu_types`) sends a single queued body;
    - the order is by cost per 100 h, not by price per hour: the A4500 at $0.25/h comes after
      the A5000 at $0.27/h;
    - catalog prices that make the A4500 the cheapest put it first, make it `required`, and
      queue it on the last step;
    - the cheapest is checked when `gpu_types` does not name it;
    - an unknown or disabled id in `gpu_types` gives `gpu_type_unknown`, and nothing is
      launched; a disabled candidate is not in `gpu_options`;
    - each option's `cost` and `per_100h_usd`, and the overall range across the checked GPUs
      (also in test mode);
    - mixed price sources: the A5000 from the catalog, the A4500 not listed. With both checked
      the overall `cost` is `fallback` with the note; with the A5000 alone it is `catalog`
      without one;
    - `gpu_types` in another order, with repeats, or naming the cheapest gives the same plan
      and fingerprint;
    - a CLI flow: `plan_launch` and `launch_worker` with the same `gpu_types` launch on that
      plan's fingerprint; a different `gpu_types` answers `needs_confirmation`;
    - the changed confirmation names the GPUs in its text, summary and details;
    - `gpu_candidates` is in the payload from the run's creation; a running run whose pod GPU
      is not recorded yet gets the first candidate's factor in its remaining time;
    - each path that makes a run `running` (a create that returned a pod, a pod adopted by its
      name, a queued pod's deployed pod) records `gpu_type_id` from that pod;
    - a catalog that cannot be read gives every candidate its fallback price, with the note;
    - a changed checked set or order changes the fingerprint; a launch whose plan's order
      changed (prices) answers `needs_confirmation`;
    - `remember` stores the checked ids after every `LaunchWorkerResponse` (`pod`, `queued`,
      `unconfirmed`, `ended`), not after `needs_confirmation` or an error; a failed write is
      logged and the launch still answers; `get_recent_gpus` drops ids that are not offered,
      and runs while another process holds the writer lock;
    - the remaining time on an A4500 pod (typical pace, `unknown_s`, largest job);
    - a stored payload without the new fields still loads.
    The parity goldens, the Request and Response schema snapshots
    (`tests/snapshots/Request.schema.json`, `Response.schema.json`) and the golden listing
    the actions (`tests/golden/invalid_request_unknown_action.json`) are updated.
  - Depends on A35. **High effort** (launch failure handling, CLAUDE.md
    "Effort"). Size: M.
- **A3 GUI** (after A2)
  - Scope:
    - the start dialog's "GPUs" section (§7), shown only with more than one GPU offered: the
      rows in the response's order, the cheapest's box checked and disabled, the estimate
      mark, the two lines below the grid, the boxes disabled while launching, a re-plan on
      every change of the checked set, the pre-fill from `get_recent_gpus` (the cheapest only
      if it fails), and Start with `gpu_types` and `remember`;
    - the dialog's changed notices naming the GPUs (§7);
    - with more than one GPU offered, the plan section's cost line as the overall range;
    - the run panel's GPU;
    - the Hungarian texts, and the screenshots of those pages.
  - Docs: architecture §3.1 "Cloud" (the start dialog, the run panel).
  - Tests (GUI, fake backend):
    - the rows follow the response's order, the `required` row is checked and disabled;
    - a row with `speed_measured` false shows the estimate mark and the line below the grid;
    - checking a box plans again with the new `gpu_types`, and Start sends them with
      `remember` and the shown fingerprint;
    - the dialog opens with the remembered set checked;
    - a `needs_confirmation` with a reordered plan shows the new rows and the changed notice
      that names the GPUs;
    - with one offered GPU the section is hidden, the cost line is today's, and Start sends no
      `remember`;
    - the boxes are disabled while launching;
    - a failed `get_recent_gpus` plans with the cheapest only;
    - the run panel's GPU text.
  - Size: M.
- **A4 Enable the A4500** (after A1's figure from an approved run passes the gate, A37)
  - Scope: the `enabled` flag (the start dialog's GPUs section then appears); the README.
  - Size: XS.
- **A5 Measured A4500 pace** (after the first A4500 run)
  - Scope: the speed factor from the run's pace and `speed_measured` (the estimate mark goes);
    a `research/runpod-run-*.md` note.
  - Size: XS.

Order: A1 and A2 in parallel (they share no file); A3 after A2; A4 after A1 and an approved
run; A5 after an A4500 run. `docs/human/requirements.md` "Deployed app (worker)" ("Pod: RTX
A5000") is human input: it changes only by the architect's answer to A35, recorded there.

## 10. Risks

- **The A4500 is slower than estimated** (CPU-bound hosts, fewer vCPUs). Only the estimate is
  off: `MAX_RUNTIME_S` has more than a tenfold margin, and the measured pace corrects the
  remaining time after the first result. A5 fixes the constant.
- **Out of GPU memory on a smaller GPU**: every job may fail, the pod ends, the user pays the
  start-up and the time used, and has to re-run. The gate (§3) keeps the A4500 off until the
  peak is measured.
- **The A4500 is scarce too** (`maxCount` 4; `LOW` at best in both reads). The fallback then
  rarely helps, and the queue still waits for the cheapest (the A5000). The later option is a
  desktop retry of the A4500 while the A5000 is queued, with the two-pod race handled by the
  existing verified stops.
- **The CUDA 12.8 image on 13.x hosts**: only 13.x hosts were free in the second read. If the
  image fails there, every candidate fails the same way; the fix is in the image, not here.
- **The `400` ambiguity**: a request error is sent once per step. Nothing is created, and the
  answer is the last step's, as today.
- **An ambiguous create stops the sequence**: a run may end `launch_failed` (after the settle
  rule) although a later step might have placed a pod. This is rare, and the user starts again.
- **More creates per launch, longer lock**: up to three POSTs. The client's 429 handling covers
  rate limits. The runs lock is held longer: at most 680 s after the lease write, by the budget
  and the create bound (§5). A sequence cut short by the budget ends `launch_failed`, and the
  user starts again.
- **A late create and list lag** (§5):
  - The last create can be sent up to 680 s after the lease write, and Runpod may list its pod
    only up to `LAUNCH_SETTLE_S` later. With today's 900 s lease window, another computer could
    drop the lease meanwhile and start a second worker.
  - The plan widens the window to 1580 s, which covers the latest send, the lag and the clock
    difference. A unit test keeps that inequality true.
  - The cost: a dead launch's lease blocks other computers' starts about 11 min longer.
