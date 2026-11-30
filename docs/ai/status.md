# Status

Current state of the work, so a new session can continue from "continue" alone. Only the
present state and the plan: no history (git has it), no design and no milestone list (both
live in `architecture.md`; milestones in §10). Feature PRs do not change this file; after
merges, the main session updates it in a docs-only PR (`docs: update status`). Before an
orderly stop, put the current status into such a PR and push it. On a merge conflict in this
file, re-derive it from `gh pr list` and architecture §10 rather than merging line by line.

## Resuming a session

1. `git fetch --prune`, then reconcile this file with reality: it lags behind merges and open
   PRs since its last update.
   - `git worktree list`, and `git status` in every worktree: uncommitted work, stale worktrees.
   - `git branch -a`, `gh pr list`: unfinished branches, open PRs with review / CI state.
   - `gh run list -L 10 --branch main --event push`: CI and release runs on `main`, failures
     first; `gh run list -L 3 --workflow reaper.yml` for the scheduled reaper.
2. Unmerged work on a branch: inspect it against `origin/main` (`git log origin/main..<branch>`,
   `git diff origin/main...<branch>`) and continue it or start over; record which.
3. Then take the first item of "Next" that is not blocked. A milestone without its
   `docs/ai/plans/mN.md` (architecture §10) is planned before its first PR; when "Next" is
   empty, plan the next milestone.

## In progress

- Navigation PRs 1 and 2 (M8.14, #93; M8.15, #96, `plans/m8.md`) are merged: the 5-step job
  flow with a clickable step bar and sidebar; the Cloud split into sections (current run,
  Earlier runs, Other computers' jobs, Cloud machines); download as the step-5 page (tabs
  Download subtitles / Results); one progress per view; Q38 edit selection until the upload
  (the save waits for a running check); Q39 Create/Save open step 2 and check; Q48 Delete on
  steps 1-2 and maintenance on step 5; "All jobs" removed; Q47 cost range 0.03-0.1; T15 job
  display names everywhere. M8.14 and M8.15 get **(built)** in architecture §10 once the
  architect confirms the navigation model.
- Desktop releases are normal releases marked latest (#101): version
  `0.1.0+YYYYMMDD.HHMMSS.<sha>`, tag `desktop-YYYYMMDD-HHMMSS-<sha>`. The architect is testing
  builds up to 0.1.0+20261130.173959.1ec2588, the latest desktop release (it includes A3).
- Merged since the navigation PRs (#113-#120, `plans/secure-gpus.md`): the worker's GPU facts,
  memory peaks, self-test and pricing log (#112-#114); the pod's GPU recorded and a pricing
  summary logged (#113); leases judged by the Runpod lists (#117); A3 (#115): launch over the
  checked Secure GPUs, then a queued create, default A4500; the A3b design (§5a, #116, #119;
  A39 and Q49 answered, in `requirements.md`); retry hooks, refused launches and a hardened
  engine host (#120).
- A3b worker part, PR #121 (claim, release, owner cancel of losing queued pods, GPU
  diagnostic, `schema-<major>-claim` image tag): in review.
- On the uploading computer, a download made on another computer is not visible (R2 holds no
  record of downloads; by design, architecture §3.9). A possible product question was raised in
  chat; awaiting the architect.
- The worker logs the per-phase times of each job (aligner, load, asr, align, wait, build,
  upload, plus a run total; #90, #94). The phases use a monotonic clock and are kept on upload
  and build failures; release-worker for 81f758c is green. The next Runpod run's worker log
  shows these lines (T16 W1). Next step for T16 is W2 (batched alignment / prefetch), decided
  from those numbers.
- Last real Runpod run (2026-11-30, run 01M8MZ1W39R6QPHYE35ZAG6E8P): 56 jobs, 59.5 h of audio,
  all 81 results across 2 batches ok and aligned (en), about 33.8x real time in normal mode,
  transcription 1 h 49 min, start-up about 4 min (extracting the image's venv layer, about
  2 min, is the main cost; T14 research note pending). The pod deleted itself after the run.

## Waiting on the architect

- Confirmation of the GUI navigation model, after clicking through 3a2165b (both navigation PRs).
- The go for the next approved Runpod run from the desktop app (the architect present; one
  run at a time). It verifies the worker image of M8.9 and M8.11: careful mode only by the
  user's choice and the clearer worker log (M8.9), the zstd image pull (a shorter extraction
  in the pod log; if the pull fails, the release goes back to gzip, `plans/m8.md` M8.11
  "Revert path"), the disk-use log lines (whether the image counts toward the container disk,
  `research/runpod.md` §11) and Hungarian transcription with alignment. M4's worker-only
  checks (architecture §10) stay deferred until everything else works (architect) and are not
  part of it. This approved run is also M7's end-to-end run (architecture §10), which
  completes M7.
- The batch-size measurement: listed among the first app-flow test's findings (`plans/m8.md`
  M8.8); raised in chat; details with the architect.
- The Windows acceptance (A24, `plans/m8.md` §1 "Manual acceptance") of the latest
  release's files. Every planned M8 part (M8.1-M8.13) is built; M8 itself is marked
  **(built)** in architecture §10 only after this acceptance, by the status PR that records it.
- On the architect's machine: compacting the WSL vhdx and pruning the uv cache (the local disk
  is nearly full).
- Open questions: only the deferred A29 (parallel machines; after the GPU chooser) in
  `questions-for-architect.md` (next ID A40); none in `questions-for-product.md` (next ID
  Q50).

## Next

0. Secure GPUs (`plans/secure-gpus.md` §10), in order: the A3b desktop part (round-2 queues
   per GPU, claim reading, cancelling losing queues, the desktop-side release, GPU report
   rendering, the `-claim` template); then A4 GUI (GPU checkboxes, costs, the wait-time
   spinbox in whole hours 1-24, default 4 h, and the GPU report button next to Worker log);
   then A5 (measured pace per GPU); later the dynamic GPU catalog (§11), then A29.
   Optimisation idea, not planned: the GPU idles during each job's CPU decode and VAD;
   overlapping the next job's decode and VAD with the current GPU work could save time.
1. After the A24 acceptance: a status PR marks M8 **(built)** in architecture §10.
   Windows is the focus platform; macOS work stays minimal (architect).
2. Every database schema change, including any change of a stored payload's shape (an added
   field too), is a new Alembic revision (architecture §3.8); the initial revision is not
   edited.
3. M9 (S3-compatible storage beyond R2; architecture §10) is recorded but not planned yet; it
   comes before MCP, which stays out of scope unless the architect asks.
4. The reaper runs on schedule (`RUNPOD_REAPER_API_KEY`, Pods read+write only, in the
   `runpod-reaper` environment limited to `main`); `gh run list -L 3 --workflow reaper.yml`
   shows whether it keeps passing.
