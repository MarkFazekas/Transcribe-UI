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

- The architect is testing the desktop build 0.1.0+20261130.ee9010c on Windows; the feedback
  is being collected and will become one GUI navigation PR (step buttons, sidebar steps,
  enforced check before upload) after the architect confirms the navigation model.

## Waiting on the architect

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
- Open questions: none in `questions-for-architect.md` (next ID A29) or
  `questions-for-product.md`.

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
