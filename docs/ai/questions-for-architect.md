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
