# Questions for product

Answer each with "default" to accept the proposed default, or with a different decision.
Answered questions are removed from this file; the answer goes to
`docs/human/requirements.md` and its consequences to the affected docs. IDs are never reused
(next: Q52).

Terms used below: a **job** is one run of transcriptions that the user starts; the **cloud
machine** is the rented graphics-card computer that does the transcription.

## Open

- **Q50.** The default wait for a free cloud machine. The start dialog's hours box starts at
  1 hour (A19; `runs/constants.py` `WAIT_DEFAULT_S`); a 4-hour default was also suggested. The
  last real run waited about 1 h 25 min in Runpod's queue before it got a machine
  (`research/runpod-run-2026-11-30b.md`), so with the 1-hour default it would have given up.
  Waiting in the queue costs nothing.
  - Proposed default: 4 hours, in the start dialog and as the command line's default; the
    range stays 5 min to 24 h.
- **Q51.** F52, the cloud cleanup as step 6 (`docs/human/requirements.md` "Navigation and the
  job's steps"). Today a job leaves the left sidebar once it is downloaded (Q37 b), so a step
  after the download could only be reached through the jobs list.
  - Proposed default: the job gets a sixth step, "6. Felhő takarítása" (Cloud cleanup), which
    carries "Minden törlése a felhőből" (moved off step 5). A downloaded job that is not
    cleaned stays in the sidebar until it is cleaned or hidden; a cleaned or hidden job
    leaves it, as today.
