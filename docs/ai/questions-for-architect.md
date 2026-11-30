# Questions for the architect

Answer each with "default" to accept the proposed default, or with a different decision.
Answered questions are removed from this file; the answer goes to
`docs/human/requirements.md` and its consequences to the affected docs. IDs are never reused
(next: A40).
Background for most items: `docs/ai/architecture.md` and `docs/ai/research/`.

## Open

- **A29 (deferred, later).** Parallel Runpod machines: the architect's idea is that the system
  starts one machine at a time and one batch belongs to exactly one machine, so a newly
  assembled batch could start a new machine (`docs/human/requirements.md` "Runpod control").
  Today only one run is active at a time (A21 lease and `check_activity`).
  - Proposed default: keep one run at a time until the architect picks this up. The architect
    placed it after the GPU chooser (`plans/secure-gpus.md` A1 to A5, A3b included).
- **A39 (before A3b).** Queue on every checked GPU, the first pod to start claims the run
  (`plans/secure-gpus.md` §5a; its "Pending decisions" lists what each other answer changes).
  Each part can be answered on its own.
  - (a) Round 1 (an immediate create per checked GPU) stays before the queued creates.
    Proposed default: yes. A GPU free now then gives the cheapest free one with no queue entry
    and no loser, and a refused create costs nothing. Without it, the cheapest could be queued
    while a later create places a dearer GPU at once.
  - (b) A cap on the queued creates. Proposed default: none besides the checked set (at most
    seven); the account's queue limit (`409`) keeps what was queued, and the losers'
    start-ups cost at most about $0.24 per run. The alternative: the three cheapest checked.
  - (c) The queue expiry: every queued create uses the launch's one `expiresAt` (the user's
    wait), so one name deadline covers all. Proposed default: yes. Shorter expiries for the
    dearer GPUs save nothing per loser (its cost does not depend on when it deploys) and only
    narrow the wait.
  - (d) The owner pod cancels the other queued pods itself. Proposed default: no, not in A3b:
    whether the pod-scoped key may read and cancel queued pods is unverified, and the app's
    next refresh and the reaper cover them at a bounded cost.
  - (e) When the rest is stopped. Proposed default: once the claimant is settled (its engine
    ready, or a final status), so a claimant failing on its GPU releases the run to another
    queued GPU, app open or not; a loser start-up now and then is the price. The alternative:
    at the first deploy, which drops the hand-off.
- **A30 (deferred, not now; M9, S3 compatibility).** Names once storage is not only R2
  (`plans/s3-compat.md` §1 "Names").
  - Options: (a) only the texts change; (b) the texts and the public API (credential names in
    requests, responses and CLI files, error codes, the desktop's environment variables)
    become `storage_*`, old request names and `R2_*` variables still accepted as input,
    while hidden names (keyring entries, Runpod secrets, the worker's variables) stay; (c)
    everything renamed, with keyring, Runpod secret and template migrations.
  - Proposed default: (b). Users and CLI files see one neutral vocabulary; (c) would make two
    app versions on one Runpod account rewrite the shared template in turn.
- **A31 (deferred, not now; M9).** Credential model (`plans/s3-compat.md` §1 "Credential
  model"); each part can be answered on its own.
  - (a) A new optional `storage_region`, derived from the endpoint when empty (R2 and GCS
    `auto`; AWS, B2, Wasabi, Hetzner, Scaleway, OVH and DigitalOcean from their host
    patterns; anything else `us-east-1`), shown with "(from the endpoint)"; a wrong region gets
    its own error naming the expected region when the provider says it.
  - (b) No addressing-style setting: botocore already uses path-style with a custom endpoint,
    which the researched providers accept (DigitalOcean's is unverified).
  - (c) The endpoint stays https-only (the pod must reach it over the internet).
  - (d) The bucket rule widens from R2's to the general S3 rule (dots allowed).
  - Proposed default: all four.
- **A32 (deferred, not now; M9).** Versioned buckets (Backblaze B2 keeps every version by
  default, so an S3 delete only hides the file and it stays billed; also AWS and others when
  versioning is on).
  - Options: (a) the app deletes every version of the job data it deletes (cleanup,
    exclusion, sweep, withdrawal), hiding the key first so an interruption never brings an old
    version back, when its key may delete versions (otherwise it deletes as today); (b) the
    app deletes as today and the README and the Test's warning ask for a lifecycle rule that
    removes old versions.
  - Proposed default: (a), plus the lifecycle rule for what the app leaves: the small old
    versions of the run's heartbeat and log (a few hundred MB per long run at most), which are
    not worth hundreds of deletes during a status refresh. Cleanup then really frees the job's
    storage on every provider.
- **A33 (deferred, not now; M9).** Providers without the conditional write (B2 answers
  `If-None-Match: *` with 501; others may ignore it), used only for the worker's result JSON.
  - Proposed default: the worker probes once per run and, when the header is refused or
    ignored, writes the result JSON with a plain PUT after its existing "result already
    there?" read; a failed probe keeps today's conditional PUT and never fails the run. Two
    runs on one batch are kept out by A21 and the launch checks (`plans/s3-compat.md` §1
    "Runtime fallbacks"); what remains is a straggler pod that no list shows any more, which
    could then replace a finished result (even an `ok` one already placed) with its own, where
    today the first result wins. Accepted as rare and visible. The alternative, refusing such
    providers, would exclude B2.
- **A34 (deferred, not now; M9).** Testing against real providers and what the README calls
  tested.
  - Proposed default: every PR keeps moto, with provider profiles that imitate R2, B2 (501,
    versioned bucket) and the other gaps; no self-hosted S3 server in CI (MinIO's images are
    gone from Docker Hub and its repository is archived; the alternatives resemble the real
    providers less than the profiles do). A manually started, `main`-only workflow runs the
    Test probe and a small upload, results and cleanup flow against dedicated test buckets on
    R2 and B2 (free tiers), with test-only keys the architect stores as GitHub secrets; AWS S3
    too if the architect provides an account. The README calls R2 and B2 (and AWS if run)
    tested, the rest "should work: run Test".
