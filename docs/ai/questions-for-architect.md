# Questions for the architect

Answer each with "default" to accept the proposed default, or with a different decision.
Answered questions are removed from this file; the answer goes to
`docs/human/requirements.md` and its consequences to the affected docs. IDs are never reused
(next: A39).
Background for most items: `docs/ai/architecture.md` and `docs/ai/research/`.

## Open

- **A29 (deferred, later).** Parallel Runpod machines: the architect's idea is that the system
  starts one machine at a time and one batch belongs to exactly one machine, so a newly
  assembled batch could start a new machine (`docs/human/requirements.md` "Runpod control").
  Today only one run is active at a time (A21 lease and `check_activity`).
  - Proposed default: keep one run at a time until the architect picks this up.
- **A30 (M9, S3 compatibility).** Names once storage is not only R2
  (`plans/s3-compat.md` §1 "Names").
  - Options: (a) only the texts change; (b) the texts and the public API (credential names in
    requests, responses and CLI files, error codes, the desktop's environment variables)
    become `storage_*`, old request names and `R2_*` variables still accepted as input,
    while hidden names (keyring entries, Runpod secrets, the worker's variables) stay; (c)
    everything renamed, with keyring, Runpod secret and template migrations.
  - Proposed default: (b). Users and CLI files see one neutral vocabulary; (c) would make two
    app versions on one Runpod account rewrite the shared template in turn.
- **A31 (M9).** Credential model (`plans/s3-compat.md` §1 "Credential model"); each part can
  be answered on its own.
  - (a) A new optional `storage_region`, derived from the endpoint when empty (R2 and GCS
    `auto`; AWS, B2, Wasabi, Hetzner, Scaleway, OVH and DigitalOcean from their host
    patterns; anything else `us-east-1`), shown with "(from the endpoint)"; a wrong region gets
    its own error naming the expected region when the provider says it.
  - (b) No addressing-style setting: botocore already uses path-style with a custom endpoint,
    which the researched providers accept (DigitalOcean's is unverified).
  - (c) The endpoint stays https-only (the pod must reach it over the internet).
  - (d) The bucket rule widens from R2's to the general S3 rule (dots allowed).
  - Proposed default: all four.
- **A32 (M9).** Versioned buckets (Backblaze B2 keeps every version by default, so an S3
  delete only hides the file and it stays billed; also AWS and others when versioning is on).
  - Options: (a) the app deletes every version of the job data it deletes (cleanup,
    exclusion, sweep, withdrawal), hiding the key first so an interruption never brings an old
    version back, when its key may delete versions (otherwise it deletes as today); (b) the
    app deletes as today and the README and the Test's warning ask for a lifecycle rule that
    removes old versions.
  - Proposed default: (a), plus the lifecycle rule for what the app leaves: the small old
    versions of the run's heartbeat and log (a few hundred MB per long run at most), which are
    not worth hundreds of deletes during a status refresh. Cleanup then really frees the job's
    storage on every provider.
- **A33 (M9).** Providers without the conditional write (B2 answers `If-None-Match: *` with
  501; others may ignore it), used only for the worker's result JSON.
  - Proposed default: the worker probes once per run and, when the header is refused or
    ignored, writes the result JSON with a plain PUT after its existing "result already
    there?" read; a failed probe keeps today's conditional PUT and never fails the run. Two
    runs on one batch are kept out by A21 and the launch checks (`plans/s3-compat.md` §1
    "Runtime fallbacks"); what remains is a straggler pod that no list shows any more, which
    could then replace a finished result (even an `ok` one already placed) with its own, where
    today the first result wins. Accepted as rare and visible. The alternative, refusing such
    providers, would exclude B2.
- **A34 (M9).** Testing against real providers and what the README calls tested.
  - Proposed default: every PR keeps moto, with provider profiles that imitate R2, B2 (501,
    versioned bucket) and the other gaps; no self-hosted S3 server in CI (MinIO's images are
    gone from Docker Hub and its repository is archived; the alternatives resemble the real
    providers less than the profiles do). A manually started, `main`-only workflow runs the
    Test probe and a small upload, results and cleanup flow against dedicated test buckets on
    R2 and B2 (free tiers), with test-only keys the architect stores as GitHub secrets; AWS S3
    too if the architect provides an account. The README calls R2 and B2 (and AWS if run)
    tested, the rest "should work: run Test".
- **A35.** Several GPU types on Secure Cloud: which GPUs, and how the launch picks. A pod create
  takes one GPU type, and `queue` takes only one.
  - Background: `plans/secure-gpus.md` §2 "The candidate list", §5 "How the launch picks".
  - Proposed default: the candidates are RTX A5000, then RTX A4500, on Secure Cloud only. A
    launch tries the A5000 and then the A4500 immediately, one after the other, without a
    queue, and only then queues the A5000 for the wait the user set. There is never more than
    one queued pod. RTX 4000 Ada, RTX A4000 and RTX 3090 stay out: dearer, slower, or both.
  - Alternatives:
    - queue the A4500 instead;
    - while the A5000 waits in the queue, the desktop retries the A4500 (only while the app is
      open, and the two-pod race must be handled).
- **A36.** GPU choice in the UI.
  - Background: `plans/secure-gpus.md` §7.
  - Proposed default: automatic, no setting. The start dialog shows one cost range covering the
    enabled GPUs ("RTX A5000, or RTX A4500 if none is free"). The Cloud page and the CLI show
    the GPU the run got, with its price.
  - Alternative: a Settings choice ("Automatic" / "RTX A5000 only"), which may become a product
    question.
- **A37.** When the A4500 is enabled.
  - Background: `plans/secure-gpus.md` §3 (the memory gate), §9 A4.
  - Proposed default: part A2 ships with the A4500 entry disabled (one constant). Part A4
    enables it, with an estimated speed of 0.85 times the A5000, once an approved run has
    logged the peak GPU memory (part A1; with at least one careful job) at or below 16 GB. The
    first run that lands on an A4500 replaces the speed estimate (A5).
  - Alternatives:
    - enable it with A2 without the memory figure (a run out of GPU memory would fail its jobs
      and cost its start-up);
    - wait for an approved test run on an A4500 itself.
- **A38.** Community Cloud support.
  - Background: `plans/community-cloud.md`.
  - Proposed default: plan it as written, but do not build it yet. Building it needs:
    - first, a pod that holds no long-lived bucket-wide R2 key (presigned URLs or temporary
      credentials); today a third-party host would see a read-write key to the whole bucket;
    - the backup off on Community pods (the Global Volume is assumed unavailable there,
      unconfirmed);
    - Community candidates as immediate tries after the Secure ones, since the deploy-when-
      available wait is Secure only;
    - an opt-in setting, off by default.
    The saving is about $0.20 per 60 h of audio. Build it once the key prerequisite exists and
    the Secure GPU candidates still leave long waits.
