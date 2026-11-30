# Questions for the architect

Answer each with "default" to accept the proposed default, or with a different decision.
Answered questions are removed from this file; the answer goes to
`docs/human/requirements.md` and its consequences to the affected docs. IDs are never reused
(next: A30).
Background for most items: `docs/ai/architecture.md` and `docs/ai/research/`.

## Open

- **A29 (deferred, later).** Parallel Runpod machines: the architect's idea is that the system
  starts one machine at a time and one batch belongs to exactly one machine, so a newly
  assembled batch could start a new machine (`docs/human/requirements.md` "Runpod control").
  Today only one run is active at a time (A21 lease and `check_activity`).
  - Proposed default: keep one run at a time until the architect picks this up.
