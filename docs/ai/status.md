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
  `0.1.0+YYYYMMDD.HHMMSS.<sha>`, tag `desktop-YYYYMMDD-HHMMSS-<sha>`. A release is published
  without unfinished macOS legs (Windows and Linux required; re-running the failed jobs adds
  the missing macOS files; #127). The latest is 0.1.0+20261130.215724.04db77d (A3b); #131's
  release was still building at this update.
- Secure GPUs (`plans/secure-gpus.md`): A1, A2, A3 and A3b are built. A worker claims the run
  only after its engine start and GPU self-test pass; a pod that fails them writes only its
  own `failed-<pod_id>.json` and `.log` and exits; the claimant cancels the run's other queued
  pods (#121, #123, #125, #128). The desktop queues on every checked GPU in round 2, follows
  the claimant, writes a GPU report per failed pod and stops leftovers (#124).
- Open PRs:
  - #132 A4 GUI: GPU checkboxes, the cost question, the run panel's GPU rows, the GPU report
    button, the wait spinbox in whole hours 1-24 (default 1 h) and F50 page sizing; review
    fixes in progress.
  - #133 lows from the #124, #125 and #128 reviews: in review.
- Windows paths: a short temp name so MAX_PATH targets fit (#129); placement uses long paths
  when Windows has them on, and the download page offers an "Enable long paths" button (F51,
  #131; not yet tried on Windows).
- On the uploading computer, a download made on another computer is not visible (R2 holds no
  record of downloads; by design, architecture §3.9). A possible product question was raised in
  chat; awaiting the architect.
- Last real Runpod run (2026-11-30, run 01M8PMP7G5GB0YK8YT5JDDMPPS; the earlier long run is in
  `research/runpod-run-2026-11-30.md`):
  - 153 jobs in 2 batches, 551 575 s (153.2 h) of audio, all ok (en, aligned, normal mode), on
    an RTX A5000 Secure in CA-MTL-1 at 0.27 USD/h.
  - Queued 16:30 UTC, deployed 17:55 UTC (about 1 h 25 min in Runpod's queue). The worker
    entry came about 4.5 min after the pod was created, the engine was ready 15.3 s later, and
    the self-test took 0.6 s.
  - The worker ran 17 430 s, the desktop saw the pod for 17 905 s; 1.34 USD, which is 0.88 USD
    per 100 h of audio (the plan said 0.84). 33.5x real time on the GPU, 31.0x over the wall
    clock; gpu_share 0.96.
  - Phase totals: asr 11 188 s, align 5 087 s (31% of busy time), load 199 s, upload 367 s,
    build 112 s, wait 51 s; gaps between jobs about 332 s in all. Peak GPU memory 13.1 GB of
    24.5 GB at batch_size 16. The pod ended by itself.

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
- T16 W2 and the batch size: W1's phase times are in (the run above). Alignment is about 31% of
  GPU busy time, so W2 (batched alignment / prefetch) is the architect's call; the GPU memory
  headroom (13.1 of 24.5 GB at batch_size 16) suggests a larger batch size, to be measured
  only in an approved run (the batch size is among the first app-flow test's findings,
  `plans/m8.md` M8.8).
- The Windows acceptance (A24, `plans/m8.md` §1 "Manual acceptance") of the latest
  release's files. Every planned M8 part (M8.1-M8.13) is built; M8 itself is marked
  **(built)** in architecture §10 only after this acceptance, by the status PR that records it.
- On the architect's machine: compacting the WSL vhdx and pruning the uv cache (the local disk
  is nearly full).
- Open questions: only the deferred A29 (parallel machines; after the GPU chooser) and A30-A34
  (M9) in `questions-for-architect.md` (next ID A40); none in `questions-for-product.md` (next
  ID Q50).

## Next

0. Secure GPUs (`plans/secure-gpus.md` §10): A4 (the GUI) is in #132; then A5 (measured pace
   per GPU), which needs approved runs on each GPU (the architect present, one at a time);
   later the dynamic GPU catalog (§11), then A29.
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
