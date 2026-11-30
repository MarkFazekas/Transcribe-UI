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

- Navigation (M8.14, M8.15, `plans/m8.md`) is merged; both get **(built)** in architecture
  §10 only once the architect confirms the navigation model.
- Desktop releases are normal releases marked latest (#101): version
  `0.1.0+YYYYMMDD.HHMMSS.<sha>`, tag `desktop-YYYYMMDD-HHMMSS-<sha>`. A release is published
  without unfinished macOS legs (Windows and Linux required; re-running the failed jobs adds
  the missing macOS files; #127).
- Secure GPUs (`plans/secure-gpus.md`): A1, A2, A3, A3b and A4 are built. A worker claims
  the run only after its engine start and GPU self-test pass; a pod that fails them writes
  only its own `failed-<pod_id>.json` and `.log` and exits; the claimant cancels the run's
  other queued pods. The desktop queues on every checked GPU in round 2, follows the claimant,
  writes a GPU report per failed pod and stops leftovers. The GUI (A4) has the start dialog's
  GPU checkboxes and cost question, the wait in whole hours 1-24 (default 1 h), the run
  panel's GPU rows and the GPU report button; the job pages are sized by the page shown.
- In flight: a PR with the lows from the #131 to #134 reviews.
- Windows paths: a short temp name so MAX_PATH targets fit (#129); placement uses long paths
  when Windows has them on, and while they are off the download page offers a button that
  enables them (#131; not yet tried on Windows).
- On the uploading computer, a download made on another computer is not visible (R2 holds no
  record of downloads; by design, architecture §3.9). A possible product question was raised in
  chat; awaiting the architect.
- Last real Runpod run: 01M8PMP7G5GB0YK8YT5JDDMPPS (2026-11-30, 153 jobs, all ok; image
  `schema-1`, so A3b has not run on Runpod yet), in `research/runpod-run-2026-11-30b.md`.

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
  completes M7. The first run with the `-claim` image also verifies the A3b claim and
  multi-queue flow and `research/runpod.md` "Items to test" 11 and 12 (one Global Volume
  mounted by several pods, the account's queue limit, and whether the pod-scoped key may read
  its own pod and list and cancel queued pods).
- T16 W2 and the batch size: W1's phase times are in `research/runpod-run-2026-11-30b.md`.
  Alignment is about 31% of GPU busy time, so W2 (batched alignment / prefetch) is the
  architect's call; the GPU memory headroom (13.1 of 24.5 GB at batch_size 16) suggests a
  larger batch size, to be measured only in an approved run (the batch size is among the
  first app-flow test's findings, `plans/m8.md` M8.8).
- The Windows acceptance (A24, `plans/m8.md` §1 "Manual acceptance") of the latest
  release's files, today `desktop-20261130-232626-65f4f95` (with A4, A3b and the Windows long
  paths; a newer one in `gh release list` replaces it). M8.1-M8.13 are built; M8 itself is
  marked **(built)** in architecture §10 only after this acceptance and the navigation
  confirmation, by the status PR that records them.
- On the architect's machine: compacting the WSL vhdx and pruning the uv cache (the local disk
  is nearly full).
- Open questions: only the deferred A29 (parallel machines; after the GPU chooser) and A30-A34
  (M9) in `questions-for-architect.md` (next ID A40); none in `questions-for-product.md` (next
  ID Q50).

## Next

0. Secure GPUs (`plans/secure-gpus.md` §10): A5 (measured pace per GPU), which needs approved
   runs on each GPU (the architect present, one at a time); then the dynamic GPU catalog
   (§11), then A29.
   Optimisation idea, not planned: the GPU idles during each job's CPU decode and VAD;
   overlapping the next job's decode and VAD with the current GPU work could save time.
1. After the navigation confirmation: a status PR marks M8.14 and M8.15 **(built)**; after
   that and the A24 acceptance, M8 **(built)** in architecture §10. Windows is the focus
   platform; macOS work stays minimal (architect).
2. M9 (S3-compatible storage beyond R2; architecture §10) is recorded but not planned yet; it
   comes before MCP, which stays out of scope unless the architect asks.
