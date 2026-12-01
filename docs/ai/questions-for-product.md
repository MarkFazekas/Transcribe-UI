# Questions for product

Answer each with "default" to accept the proposed default, or with a different decision.
Answered questions are removed from this file; the answer goes to
`docs/human/requirements.md` and its consequences to the affected docs. IDs are never reused
(next: Q52).

Terms used below: a **job** is one run of transcriptions that the user starts; the **cloud
machine** is the rented graphics-card computer that does the transcription.

## Open

- **Q50.** The default wait for a free cloud machine. The start dialog's hours box starts at
  1 hour (A19). The last real run waited about 1 h 25 min in Runpod's queue before it got a
  machine (`research/runpod-run-2026-11-30b.md`).
  - Proposed default (Claude's proposal): 4 hours, in the start dialog and on the command
    line; the range stays 5 min to 24 h.
- **Q51.** F52, the cloud cleanup as step 6 (`docs/human/requirements.md` "Navigation and the
  job's steps"). Today a job leaves the left sidebar once it is downloaded (Q37 b).
  - Proposed default: a sixth step, "6. Felhő takarítása", carries "Minden törlése a
    felhőből"; a downloaded job stays in the sidebar until it is cleaned or hidden (details:
    `status.md` "Next").
