# Questions for product

Answer each with "default" to accept the proposed default, or with a different decision.
Answered questions are removed from this file; the answer goes to
`docs/human/requirements.md` and its consequences to the affected docs. IDs are never reused
(next: Q50).

Terms used below: a **job** is one run of transcriptions that the user starts; the **cloud
machine** is the rented graphics-card computer that does the transcription.

## Open

- **Q49.** Where the user finds the report of a graphics card that failed its check, to send it
  as feedback (`docs/ai/plans/secure-gpus.md` §5a "The released GPUs and the GPU report").
  - Proposed default: a **GPU report** button in the Cloud page's run history row, next to
    the existing **Worker log** button, shown only when the run has such a report. It opens
    the report as a text file in the computer's usual viewer, where it can be copied or saved.
    The run panel's line about the failed card ends with "see GPU report".
