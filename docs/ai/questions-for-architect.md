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

- **A35.** GPU fallback: which GPUs and how the launch picks (`plans/gpu-cloud.md` §2 "Which
  GPUs", "How the launch picks"). A pod create takes one GPU type, and `queue` only one.
  - Proposed default: the candidates are RTX A5000, then RTX A4500, on Secure Cloud only. A
    launch tries the A5000 and then the A4500 at once (no queue), and only then queues the A5000
    for the wait the user set. There is never more than one queued pod. RTX 4000 Ada, RTX A4000
    and RTX 3090 stay out: dearer, slower, or both.
  - Alternatives: queue the A4500 instead; or, while the A5000 waits in the queue, let the
    desktop retry the A4500 (only while the app is open, and the two-pod race must be handled).
- **A36.** GPU choice in the UI.
  - Proposed default: automatic, no setting. The start dialog shows one cost range covering both
    GPUs ("RTX A5000, or RTX A4500 if none is free"). The Cloud page and the CLI show the GPU
    the run got, with its price.
  - Alternative: a Settings choice ("Automatic" / "RTX A5000 only"), which may become a product
    question.
- **A37.** Enabling the A4500 before it was measured.
  - Proposed default: enable it with part A2, with an estimated speed of 0.85 times the A5000.
    The memory margin is wide: about 8–10 GB expected against 20 GB, and part A1 measures the
    peak on the next A5000 run first. The first run that lands on an A4500 replaces the
    estimate (part A4).
  - Alternative: keep it off until an approved test run on an A4500.
- **A38.** Community Cloud (`plans/gpu-cloud.md` §3).
  - Proposed default: do not build it now. It would cost:
    - the backup volume (Global and network volumes are not available there);
    - the unattended "deploy when available" wait (Secure only);
    - the bucket-wide read-write R2 key and the audio, which would sit on third-party hosts;
    - all to save about $0.20 per 60 h of audio.
  - Revisit only once the pod holds no long-lived bucket-wide key (presigned URLs or
    temporary credentials) and the A4500 fallback still leaves long waits. It would then be an
    opt-in setting, default off.
