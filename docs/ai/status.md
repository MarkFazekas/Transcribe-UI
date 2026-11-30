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

- Navigation PR 2 (M8.15, `plans/m8.md`): the Cloud split (Felhő with Korábbi futások, Más gépek
  feladatai and Felhőgépek), download as the step-5 page, duplicate progress removed, Q38 edit
  selection until the upload, Q39 open at step 2 after create, Q48 maintenance on step 5, the
  removal of "Összes feladat" and "Vissza a feladathoz", Q47 cost range 0.03-0.1 and T15
  display names everywhere (moved from PR 1).
- Navigation PR 1 (M8.14, #93) is merged: 5-step job flow, clickable step bar, sidebar with the
  unfinished jobs and the open job's steps, action rows, auto-check on step 2, step-3 per-file
  upload page, auto-advance after the upload, T1 last folder, T12 dialogs fit their content and
  T13 typical remaining time. M8.14 and M8.15 get **(built)** in architecture §10 once the architect
  confirms the navigation model.
- The desktop pre-release 0.1.0+20261130.ea36a70 contains PR 1; it is the build for the
  architect to click through next (the architect tested 0.1.0+20261130.ee9010c before).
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

- Confirmation of the GUI navigation model, after clicking through ea36a70 (PR 1) and later
  PR 2.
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
  pre-release's files. Every planned M8 part (M8.1-M8.13) is built; M8 itself is marked
  **(built)** in architecture §10 only after this acceptance, by the status PR that records it.
- On the architect's machine: compacting the WSL vhdx and pruning the uv cache (the local disk
  is nearly full).
- Open questions: only the deferred A29 (parallel machines) in `questions-for-architect.md`
  (next ID A30); none in `questions-for-product.md`.

## Next

1. After the A24 acceptance: a status PR marks M8 **(built)** in architecture §10. M7's
   completing PR turns `PRERELEASE` off in `scripts/release_desktop.py`, switches the README
   and `docs/cli.md` to `/releases/latest/download/` links and drops the README's pre-release
   note. Windows is the focus platform; macOS work stays minimal (architect).
2. Every database schema change, including any change of a stored payload's shape (an added
   field too), is a new Alembic revision (architecture §3.8); the initial revision is not
   edited.
3. M9 (S3-compatible storage beyond R2; architecture §10) is recorded but not planned yet; it
   comes before MCP, which stays out of scope unless the architect asks.
4. The reaper runs on schedule (`RUNPOD_REAPER_API_KEY`, Pods read+write only, in the
   `runpod-reaper` environment limited to `main`); `gh run list -L 3 --workflow reaper.yml`
   shows whether it keeps passing.
