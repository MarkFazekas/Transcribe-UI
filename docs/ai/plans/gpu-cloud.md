# GPU fallback and Community Cloud plan

The architect asked for two written plans (`docs/human/requirements.md` "Cloud GPU types and
Community Cloud", 2026-11-30): RTX A4500 support (part A) and the possibility of Community Cloud
support (part B). The trigger: the app requests exactly one GPU type, `NVIDIA RTX A5000`
(`runs/constants.py` `GPU_TYPE_ID`), on Secure Cloud (`POD_CLOUD`), and the catalog of
2026-11-30 morning showed no free A5000 there.

The design it builds on: `architecture.md` §3.7 (launch, plan and estimate, resolving and
cancelling runs, monitoring and the remaining time), §5 (worker image, pipeline, backup, phase
log), `research/runpod.md` §1, §2, §3, §12 (one GPU type per create, catalog, cloud tiers) and
`research/runpod-run-2026-11-30.md` (the measured pace on the A5000).

Open questions: A35–A38 (`questions-for-architect.md`). Nothing in this plan starts anything
on Runpod; the measurements below come from the architect's approved runs.

## 1. Facts the plan rests on

- A pod create takes one GPU type; v2 has no list and no fallback ("This endpoint places one
  specific GPU type ... it does not fall back to a different GPU"). Pools are serverless only.
  Runpod's own pattern is one create per candidate in preference order (`research/runpod.md`
  §12).
- `queue` (deploy when available) belongs to one create, so to one GPU type, and to Secure Cloud
  only.
- Candidates (Secure / Community USD per GPU hour, VRAM): RTX A5000 $0.27 / $0.16, 24 GB; RTX
  A4500 $0.25 / $0.19, 20 GB; RTX 4000 Ada $0.28 / $0.20, 20 GB; RTX A4000 $0.25 / $0.17,
  16 GB; RTX 3090 $0.50 / $0.22, 24 GB.
- Measured on the A5000 (normal mode): about 33.8 times real time; a 59.5 h run took about
  113 min of pod time (start-up about 4.3 min, transcription 108.6 min), so about $0.51 at
  $0.27/h.
- The A4500's GPU-bound speed is estimated at about 0.85 of the A5000's (data sheet ratios,
  `research/runpod.md` §12) — an estimate, not measured.

## 2. Part A: RTX A4500 as a fallback

### Which GPUs

- Ordered candidates, Secure Cloud only: RTX A5000, then RTX A4500 (A35). The order is by
  expected cost per audio hour: A5000 $0.27 / 1.0 = $0.27; A4500 $0.25 / 0.85 ≈ $0.29 (about
  9% dearer per audio hour, [I]), so the A5000 stays first.
- Not proposed:
  - RTX 4000 Ada is dearer than the A4500 and has about half the A5000's memory bandwidth
    (Whisper's decoder is memory-bound).
  - RTX A4000 costs the same as the A4500 and is slower (about 0.7x).
  - RTX 3090 Secure costs $0.50.
  - A list entry is one constant, so adding one later after a measurement is a small change.
- Pool against type: a pod cannot request a pool (`AMPERE_16`), and the A4500's pool also holds
  slower cards, so the app lists types.

### VRAM and batch size

- WhisperX's faster-whisper backend needs under 8 GB for `large-v2` with beam 5 (its README);
  `large-v3` fp16 at batch 16 is the same size class, and the wav2vec2-large alignment model
  adds about 1.3 GB of weights. The expected peak is far below the A4500's 20 GB, so the batch
  size stays 16 on every candidate (`engine/constants.py` `BATCH_SIZE`); no per-GPU setting.
- The worker logs no GPU memory today. Part A1 adds it, so the next approved run (on the A5000)
  measures the peak before an A4500 ever runs. A peak above 16 GB (80% of 20 GB) would make
  part A2 wait for a per-GPU batch size.

### CUDA

- The same `minCudaVersion: "12.8"` for every candidate (the image is CUDA 12.8). The A4500
  hosts report 12.4, 12.8, 13.0 and 13.2; the A5000 hosts 12.4, 12.8, 13.0, 13.1 and 13.2.
- In the second catalog read only 13.x hosts of either type had capacity, so whether the
  CUDA 12.8 image runs on a 13.x driver (`research/runpod.md` "Items to test" 4) matters for
  both. The pod's `cudaVersion` is recorded (A2) and the worker logs the driver's version
  (A1), so the next run answers it.

### How the launch picks

One launch makes up to three creates, all with the run's pod name, in order:

1. RTX A5000 without `queue` (immediate).
2. RTX A4500 without `queue` (immediate).
3. RTX A5000 with `queue: {expiresAt: now + wait}` (today's request): it again tries to deploy
   first and queues only on a capacity failure.

Each outcome is handled as follows:

- A `201` ends the sequence (`outcome` `pod`). A `202` on step 3 is today's `queued`.
- A `400` (rule or capacity: indistinguishable, `research/runpod.md` §12) or a `403` (no
  access to that GPU's pool) goes on to the next step. A request error fails every step the
  same way, so the last step's `400` is answered as today (`launch_refused` with the HTTP
  status).
- Every other answer stops the sequence as today: `401` and a failed connection give the key
  and reachability codes; `402`, `409`, `413`, `422` and a `429` after the retries give
  `launch_refused`.
- An ambiguous create (`AmbiguousCreateError`) on any step stops the sequence: nothing more is
  sent, and the run is resolved by its name as today (adopt, `unconfirmed`, settle rule). A
  second create after an ambiguous one could make two pods.
- A cancel between steps is a cancel before sending: `launch_failed`, as today.
- `sending_at` is written before every attempt and `posted_at` after it, so the settle rule
  measures from the last create.
- The payload keeps the candidates and each step's GPU and HTTP status (`launch_attempts`), for
  the log and support.
- The name deadline does not change: every step uses the queue's `expiresAt`, so a pod that
  starts at step 1 or 2 gets the same, later-than-needed deadline as today's immediate deploy.

Rejected alternatives:

- One queued pod per GPU type: two may deploy (two workers, double bill), against the
  single-worker rule and the plan's queue limit.
- Retrying the A4500 from the desktop while the A5000 waits in the queue: a queued pod that
  deploys during that create gives two pods. It needs a "stop the other" path, and it works
  only while the app is open. It could come later if waits stay long (§4).
- Queuing the A4500 instead of the A5000, or whichever type the catalog shows more of: the
  catalog is a sample and reserves nothing; A35 offers it as an alternative.
- No catalog read is needed to order the steps (the order is fixed). The plan still reads it
  for the prices.

### Time, cost and limits

- `MAX_RUNTIME_S` is unchanged: its pessimistic 0.2 × 2 s per second of audio is more than ten
  times the expected 0.035 s on an A4500, and its 20 min start-up allowance covers either GPU.
- The plan's cost range (`plan_launch`) covers every candidate:
  - The low end is the least of the candidates' lows: price × (5 min + audio × 0.03 / speed).
  - The high end is the largest of their highs: price × (20 min + audio × 0.1 / speed).
  - Each price is the catalog's Secure price, else the candidate's fallback constant (A5000
    0.27, A4500 0.25), with the `note`.
  - The plan lists the candidates (`gpu_options`: id, display name, price, speed factor).
  - The plan's `fingerprint` also hashes the candidate ids, so a confirmation never starts a
    launch on another list.
- Cost so far is unchanged: it uses the pod's own `cost` (USD/h), which is the actual GPU's
  price.
- Remaining time before the first result: `EXPECTED_REAL_TIME_FACTOR` (0.03) divided by the
  speed factor of the GPU the pod reports (`gpu.id` from the pod read; the first candidate's
  factor until a pod was read). Once a result exists, the measured pace takes over as today. The
  7 min start-up stays (the image is the same).
- Speed factors (`runs/constants.py`, one entry per candidate: id, display name, speed factor,
  fallback price): A5000 1.0 (measured), A4500 0.85 (estimate, A37) until the first A4500 run
  measures it.
- The account's spending limit still applies; there is no in-app limit (requirements "Runpod
  control").

### What the run shows and records

- From the pod read (`refresh_status`, `resolve_launching`), the run records `gpu_type_id`,
  `cuda_version` and `data_center_id` in its payload.
- `RunProgress` shows the GPU's display name (`gpu_name`, None until a pod was read), so the
  Cloud page and the CLI show which machine the run got, next to the price they show today.
- UI (A36): no setting; the choice is automatic. The start dialog shows the cost range covering
  both GPUs with one line ("RTX A5000, or RTX A4500 if none is free"), and the run panel shows
  the GPU the run got.

### What to measure before and after

The next approved run (the architect's go; it is on the A5000 unless the A5000 is busy and A2
is already out):

- The W1 phase sums (aligner, load, asr, align, wait, build, upload; architecture §5.3): the
  GPU-bound share `s` = (asr + align) / the total. Only that share slows down on a slower GPU.
  The A4500's effective pace is about `1 / (s / 0.85 + 1 − s)`; for example `s` = 0.7 gives
  about 0.89 of the A5000's pace.
- Part A1's GPU lines: the peak device memory used (decides the batch size question above), the
  GPU name, and the driver's CUDA version.
- The `wait` phase: above zero means the CPU side (ffmpeg decode, Silero VAD) or the prefetch
  holds the GPU back. The A4500 hosts guarantee 8 vCPU per GPU against the A5000's 9
  (`minVcpuCount`), so a CPU-bound run would not slow down by the GPU ratio.

The first run that lands on an A4500 gives its measured pace (normal mode, times real time).
A small follow-up PR replaces the 0.85 estimate with it.

### Parts

- **A1 Worker GPU log** (worker only; may go before the next approved run)
  - Scope: at start, the GPU name, total memory and the driver's CUDA version
    (`torch.cuda.get_device_name`, `torch.cuda.mem_get_info`, `torch.version.cuda` and the
    driver's version). After each job's engine step, the device-wide memory in use (total −
    free: it includes CTranslate2's allocations, which torch's own counters do not see) in
    the `engine phases:` line. The run's highest value goes in the end summary.
  - Docs: architecture §5.3 "Phase times".
  - Tests: the fake engine reports fixed memory figures; a flow test checks the lines and the
    summary.
  - Size: S. Normal effort.
- **A2 Ordered GPU candidates in the launch** (desktop backend and CLI)
  - Scope: `runs/constants.py` candidates (replacing `GPU_TYPE_ID` and
    `FALLBACK_PRICE_PER_HOUR`); `pod_body.py` builds a body per step (queue only on the last);
    `creating.py`/`starting.py` run the sequence with the outcome rules above;
    `estimate.py` covers the candidates; `fingerprint`; the payload's `launch_attempts`,
    `gpu_type_id`, `cuda_version` and `data_center_id`; the pod parser reads `gpu.id`,
    `cudaVersion` and `dataCenterId`; `remaining.py` divides by the run's speed factor;
    `RunProgress.gpu_name`; the CLI shows it.
  - Docs: architecture §3.7 ("Plan and estimate", "Launch" step 5, progress fields).
  - Tests (flow, fake Runpod transport):
    - A5000 `201`;
    - A5000 `400` → A4500 `201`;
    - both `400` → A5000 queued `202`;
    - `403` skips;
    - `402` stops after the first step;
    - an ambiguous create on step 2 sends nothing more and adopts by name;
    - a cancel between steps;
    - every step `400` gives `launch_refused`;
    - the cost range over both;
    - the remaining time on an A4500 pod.
    The parity goldens are updated.
  - Depends on: A35, A37 (A36 for the CLI text). **High effort** (launch failure handling,
    CLAUDE.md "Effort"). Size: M.
- **A3 GUI** (after A2)
  - Scope: the start dialog's GPU line, the run panel's GPU, Hungarian texts and the
    screenshots of those pages.
  - Docs: architecture §3.1 "Cloud".
  - Tests: GUI tests of the two texts.
  - Size: S.
- **A4 Measured A4500 pace** (after the first A4500 run): the speed factor from the run's
  pace; `research/runpod-run-*.md` notes. Size: XS.

Order: A1 any time (best before the next approved run). A2 after A35 and A37, in parallel
with A1. A3 after A2. A4 after an A4500 run.

## 3. Part B: Community Cloud

### What breaks

- **The backup volume.** Network volumes are Secure only (documented). For Global Volumes no
  page names a tier; Runpod says they mount "in any Runpod data center", and Community hosts
  are peer providers, not Runpod data centers. The architect's observation (Global Volume not
  available there) is taken as fact; a write test or Runpod support would confirm it
  (`research/runpod.md` §12, item 10). A Community create therefore sends no
  `mounts.global`.
- **Deploy when available.** `queue` is Secure only, so a Community machine is an immediate
  create or nothing. Waiting for one means the desktop retries, which works only while the app
  is open, unlike today's queue.
- **Global Networking** (the private pod-to-pod network) is not used by the app; it does not
  matter here.
- SSH, secrets and the pod-scoped key: [I] the same mechanisms; the app uses only the proxied
  SSH, which every pod has.
- Reliability: Runpod rates it "Variable". A host that goes away ends the pod mid-run.
  Runpod is no longer accepting new Community hosts, so the supply may shrink.
- Image pull: no figures. Small providers' uplinks are likely slower than the 80 MB/s measured
  on Secure, and no layer is cached on a new host. The 20 min start-up allowance of
  `MAX_RUNTIME_S` should still hold.

### What would replace the backup

- The backup protects one case: a result transcribed whose R2 upload fails, after which the
  next run uploads it from the volume instead of transcribing again. R2 stays the primary copy.
- Without a volume, the worker runs with the backup off: a new value (for example
  `TRANSCRIBE_BACKUP_DIR=off`), so it writes no copies to the throw-away container disk and
  restores nothing. Today an empty value means the default path, so this is a worker change.
- A result whose upload failed after the retries is then lost and transcribed again at the
  next run. The worker already ends such a run as failed, so the loss is visible. The cost is
  that file's GPU time.
- No other storage fits:
  - a network volume is Secure only;
  - R2 is the store whose failure the backup covers;
  - the container disk dies with the pod.

### Security

- The host's operator controls the machine. The audio, the transcripts and the pod's
  environment are readable by a third party. The environment holds the bucket-scoped
  read-write R2 token that the desktop shares (A18) and the pod-scoped Runpod key.
- A leaked R2 token gives read, overwrite and delete over the whole bucket: every user's audio
  and subtitles, not only this run's. Runpod's own guidance puts "sensitive data" on Secure
  Cloud.
- So Community Cloud is acceptable only after the pod no longer holds a long-lived,
  bucket-wide key. Options:
  - per-run presigned URLs (architecture §9 "Presigned R2 URLs");
  - [I, not researched] Cloudflare R2's temporary credentials scoped to a prefix and a time,
    which would need a Cloudflare API token on the desktop.
- Even then, the audio itself still sits on a third-party machine. That is a product decision,
  not a technical one.

### Cost benefit

- On the measured run (about 1.9 h of pod time for 59.5 h of audio):
  - A5000 Secure about $0.51;
  - A5000 Community about $0.30 (−41%);
  - A4500 Secure about $0.55;
  - A4500 Community about $0.42 (estimated pace).
- So about $0.20 saved per 60 h of audio. Global Volume storage is negligible either way.

### Recommendation

- Do not build Community Cloud now (A38). The saving is small in absolute terms. It costs the
  backup and the unattended wait, and it would put a read-write key to the whole bucket on
  third-party hosts.
- Revisit when both hold:
  - the A4500 fallback still leaves long waits (seen in the runs' `launch_attempts` and wait
    times);
  - the pod no longer holds a long-lived bucket-wide key.

### Parts, if it is ever chosen

- B1 worker: backup off by an explicit value. Small; contracts unchanged.
- B2 desktop: Community candidates as immediate steps after the Secure ones and before the
  Secure queue (for example A5000 S → A4500 S → A5000 C → A4500 C → queued A5000 S), without
  `mounts.global`. The estimate uses the Community prices.
- B3 an opt-in setting, default off, that explains the trade-off (third-party hosts, no
  backup). This is a product question when it comes.
- Prerequisite: the key change above, planned on its own.

## 4. Risks

- **The A4500 is slower than estimated** (CPU-bound hosts, fewer vCPUs). Only the estimate is
  off: `MAX_RUNTIME_S` has more than a tenfold margin, and the measured pace corrects the
  remaining time after the first result. A4 fixes the constant.
- **The A4500 is scarce too** (`maxCount` 4, `LOW` at best in both reads). The fallback then
  rarely helps, and the queue still waits for an A5000. The later option is a desktop retry of
  the A4500 while queued, with the two-pod race handled by the existing verified stops.
- **CUDA 12.8 image on 13.x hosts**: only 13.x hosts were free in the second read. If the
  image fails there, both GPUs fail the same way; the fix is in the image, not here.
- **The `400` ambiguity**: a request error is sent up to three times. Nothing is created, and
  the answer is the last step's, as today.
- **An ambiguous create stops the sequence**: a run may end `launch_failed` (after the settle
  rule) although a later step might have placed a pod. This is rare, and the user starts again.
- **More creates per launch**: up to three POSTs. The client's 429 handling covers rate
  limits.
- **Community**, if it is ever built: data exposure (above), host loss mid-run, slow pulls, no
  unattended wait.
