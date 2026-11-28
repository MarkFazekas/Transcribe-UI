# Status

Current state of the work, so a new session can continue from "continue" alone. Only the
present state and the plan: no history (git has it), no design and no milestone list (both
live in `architecture.md`; milestones in §10). Update this file in every PR that changes the
state (an item done, a new blocker, a changed plan). Before an orderly stop, commit and push
the status change on the current branch. On a merge conflict in this file, re-derive it from
`gh pr list` and architecture §10 rather than merging line by line.

## Resuming a session

1. `git fetch --prune`, then reconcile this file with reality. This copy on `origin/main` lags
   behind open branches: where a branch changed this file
   (`git diff origin/main...origin/<branch> -- docs/ai/status.md`), apply those changes section
   by section; a branch that did not change it says nothing about the state.
   - `git worktree list`, and `git status` in every worktree: uncommitted work, stale worktrees.
   - `git branch -a`, `gh pr list`: unfinished branches, open PRs with review / CI state.
   - `gh run list -L 10 --branch main --event push`: CI and release runs on `main`, failures
     first; `gh run list -L 3 --workflow reaper.yml` for the scheduled reaper (once it is on
     `main`).
2. Unmerged work on a branch: inspect it against `origin/main` (`git log origin/main..<branch>`,
   `git diff origin/main...<branch>`) and continue it or start over; record which.
3. Then take the first item of "Next" that is not blocked. A milestone without its
   `docs/ai/plans/mN.md` (architecture §10) is planned before its first PR; when "Next" is
   empty, plan the next milestone.

## In progress

- M8.5 (the release job: `release-check` and `publish`, `scripts/release_desktop*.py`, the
  release notes template, the FFmpeg source tarball as a release asset, the README's download
  and first-start sections) on `feat/m8.5-release-job`: built. Its pull request run exercises
  `release-check` (the file set, the tarball, the notes in the job summary, a read-only dry run
  of the publication); the first real publication is the run of its merge. Before the merge the
  architect creates the `desktop-release` environment (`tooling.md` "CI/CD"); after it the main
  session checks that the run published the pre-release with nine files and checks the Linux
  CLI's `--version` from it on WSL.

- M8.7 (appearance) on `feat/m8.7-appearance`: built; the architect checks the look on the
  pull request's Windows build artifact.

## Waiting on humans

- No open question. The architect runs the M8 manual acceptance on Windows (A24) after M8.6,
  with the files of the latest release; M8 is marked built after it. M5 and M6 are built.

## Next

1. The reaper is live: `RUNPOD_REAPER_API_KEY` (scope: Pods read+write only) is in the
   `runpod-reaper` environment (deployment branch policy: `main` only); its first real run on
   `main` (run 45975242900, 2026-11-27) passed ("0 queued pods listed, 0 pods listed, pass
   ok"). `gh run list -L 3 --workflow reaper.yml` shows whether it keeps passing.
2. M6 (desktop frontends, `docs/ai/plans/m6.md`) is built (architecture §10); M6.13 (several
   installations on one bucket) was its last part. Its worker reads the run lease (contracts
   1.1): no Runpod run before the new `schema-1` worker image is pushed (`release-worker.yml`
   pushes it on `main`; an older image ignores the lease). The M4 Runpod trial run is deferred
   until everything else works (architect); nothing waits on it, and it still needs the
   architect present and their go.
3. M8 (desktop release) is planned in `docs/ai/plans/m8.md` (merged, #51); M8.1 (#53,
   c43bf73), M8.2 (#56, c63861e), M8.4 (#57, 2e80fbe), M8.3 (#58, f3749d0) and M8.5 (#60,
   f58c463) are merged, M8.7 (appearance: accent colour, tinted backgrounds, the Appearance
   setting; from the architect's Windows trial) is in review (above), and M8 does not wait for
   M7. Then M8.6 (README for users, screenshots script, `docs/cli.md`; links to the releases
   page while releases are pre-releases; after M8.7, whose look its screenshots show), the
   architect's Windows acceptance (A24) of the latest release's files, and then M8 is marked
   built (architecture §10). M7's completing PR turns `PRERELEASE` off in
   `scripts/release_desktop.py` and switches the README to `/releases/latest/download/` links.
   Windows is the focus platform; macOS work stays minimal (architect).
4. From now on every database schema change, including any change of a stored payload's
   shape (an added field too), is a new Alembic revision (architecture §3.8); the initial
   revision is no longer edited.
5. M5 follow-ups: the repeat of an interrupted cleanup is built by M6.10 (M6.5 shows
   `cleanup_pending`, M6.6 links its launch refusal to the job). `reconcile_cloud` at start-up
   and `refresh_status` while a run is active are built in M6.6.
