# Questions for the architect

Answer each with "default" to accept the proposed default, or with a different decision.
Answered questions are removed from this file; the answer goes to
`docs/human/requirements.md` and its consequences to the affected docs. IDs are never reused
(next: A28).
Background for most items: `docs/ai/architecture.md` and `docs/ai/research/`.

## Open

- **A27 Reuse boto3 S3 clients.** The desktop builds a new boto3 S3 client (with its own
  session) each time it opens the object store (`storage/client.py` `open_object_store`,
  `r2_client`) instead of reusing one. Proposed default: one client per bucket per thread, kept for the app's
  lifetime, built in a separate PR after the test-speed work.
