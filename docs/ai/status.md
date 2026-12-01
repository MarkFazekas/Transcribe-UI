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
  writes a GPU report per failed pod and stops leftovers. A4 (GUI) is built.
- Windows paths: a short temp name so MAX_PATH targets fit (#129); placement uses long paths
  when Windows has them on, and while they are off the download page offers a button that
  enables them (#131; not yet tried on Windows).
- On the uploading computer, a download made on another computer is not visible (R2 holds no
  record of downloads; by design, architecture §3.9).
- Last real Runpod run: 01M8PMP7G5GB0YK8YT5JDDMPPS (2026-11-30, 153 jobs, all ok; image
  `schema-1`, so A3b has not run on Runpod yet), in `research/runpod-run-2026-11-30b.md`.
- Known flaky GUI test: `test_gui_download_view.py::test_failures_are_said_after_leaving_the_step`
  timed out once on Ubuntu (waitUntil 10 s, PR #137, passed on re-run); fix if it recurs.

## Waiting on the architect

- Confirmation of the GUI navigation model, after clicking through 3a2165b (both navigation PRs).
- The next approved Runpod run: a full flow test from the desktop app, run when the
  architect judges it needed (the architect present; one run at a time; requirements "Cloud
  GPU types": no separate run for the `-claim` image). It verifies the worker image of M8.9 and
  M8.11: careful mode only by the user's choice and the clearer worker log (M8.9), the zstd
  image pull (a shorter extraction in the pod log; if the pull fails, the release goes back to
  gzip, `plans/m8.md` M8.11 "Revert path"), the disk-use log lines (whether the image counts
  toward the container disk, `research/runpod.md` §11) and Hungarian transcription with
  alignment. As the first run with the `-claim` image it also verifies the A3b claim and
  multi-queue flow and `research/runpod.md` "Items to test" 11 and 12 (one Global Volume
  mounted by several pods, the account's queue limit, and whether the pod-scoped key may read
  its own pod and list and cancel queued pods). It is also M7's end-to-end run (architecture
  §10), which completes M7. M4's worker-only checks (architecture §10) stay deferred until
  everything else works (architect) and are not part of it.
- The batch size: the GPU memory headroom (13.1 of 24.5 GB at `batch_size` 16,
  `research/runpod-run-2026-11-30b.md`) suggests a larger batch size, to be measured only in an
  approved run (among the first app-flow test's findings, `plans/m8.md` M8.8).
- The Windows acceptance (A24, `plans/m8.md` §1 "Manual acceptance") of the files of the
  latest release in `gh release list` (now 0.1.0+20261130.234707.672b394). Testable there
  without Runpod: the GPU choice in the start dialog (#115, #132), the short temp name
  (#129) and the long-paths button on the download page (#131). M8.1-M8.13 are built; M8
  itself is marked **(built)** in architecture §10 only after this acceptance and the
  navigation confirmation, by the status PR that records them.
- On the architect's machine: compacting the WSL vhdx and pruning the uv cache (the local disk
  is nearly full).
- Open questions: the deferred A29 (parallel machines; after the GPU chooser) and A30-A34
  (M9) in `questions-for-architect.md` (next ID A40); Q50 (the default wait for a machine) and
  Q51 (F52, step 6 and the sidebar) in `questions-for-product.md` (next ID Q52).

## Next

0. Secure GPUs (`plans/secure-gpus.md` §10): A5 (measured pace per GPU), which needs approved
   runs on each GPU (the architect present, one at a time); then the dynamic GPU catalog
   (§11); A29 later (deferred by the architect).
1. After the navigation confirmation: a status PR marks M8.14 and M8.15 **(built)**; after
   that and the A24 acceptance, M8 **(built)** in architecture §10. Windows is the focus
   platform; macOS work stays minimal (architect).
2. One GUI PR for F52, F53 and F54 (requirements, test of build af7243d, 2026-12-01), not
   started:
   - F52 (Q51's proposed default): a sixth job step "6. Felhő takarítása" (Cloud cleanup)
     that carries "Minden törlése a felhőből", moved off step 5; the audio-only cleanup (Q48,
     `cleanup/constants.py` scope `audio`) stays where it is now. A downloaded job that is not
     cleaned stays in the sidebar until it is cleaned or hidden; "cleaned" means
     `phase == cleaned` or `removed_from_cloud` (as `batches/actions.py` and
     `placement/sources.py` decide it). Today the sidebar drops a job once it is downloaded
     (`gui/steps/constants.py` `FINISHED_PHASES` holds `downloaded` and `cleaned`, Q37 b),
     so this is a change, not a check.
   - F53 and F54, one task: the start dialog's GPU list becomes a real table with column
     headers (GPU, VRAM, USD per hour, USD per 100 hours of audio, these jobs, availability);
     the cells hold only the values (no "100 óra hanganyag ≈" repeated per row), the `*` and
     "(durva)" markers stay as cell suffixes with their footnotes below, the checkbox in the
     first column.
   - F54's availability column ("Elérhetőség"): the Secure level (`NONE`/`LOW`/`MEDIUM`/`HIGH`)
     per GPU from `GET /v2/catalog/gpus?include=AVAILABILITY&product=POD`, already read for the
     prices (`research/runpod.md` §8). It changes by the minute, so it is a sample taken when
     the dialog opens (and on a refresh), shown as information only, never used for the order
     or the queue. It only displays the availability of the listed GPUs; it is not the dynamic
     GPU catalog of `plans/secure-gpus.md` §11.
   - Q50's answer (the default wait for a machine): Claude proposes 4 h instead of today's 1 h
     (`runs/constants.py` `WAIT_DEFAULT_S`, A19), the GUI's and the CLI's default.
3. T16 W2, planned, not started (architect: "Put it on the task list, don't start it now."):
   - (a) Batched wav2vec2 alignment, the main expected gain (alignment is about 31% of the
     GPU busy time, `research/runpod-run-2026-11-30b.md`): align the segments of a job in
     batches with padding and an attention mask instead of one `_align` call per segment
     (`engine/whisperx_engine.py`); the segments are independent (no cross-segment state). A
     segment that loses text falls back to its own call.
   - (b) Moving the next job's `whisperx.load_audio` and VAD out of the GPU path, during the
     current job's GPU work; the output stays identical. The VAD runs inside
     `self._pipeline.transcribe`, so this means running the VAD separately and passing its
     segments in. Low value: audio load and the gaps between jobs were only about 1-2% of
     the run each (199 s and 332 s of 17 430 s).
   - Acceptance: a regression test compares the old and the new alignment on the same audio,
     word timestamps within about 20 ms, runnable on CPU in GitHub Actions on a short sample.
     The speed is measured only in an approved Runpod run, with the existing per-phase job
     times (`pipeline/process.py`).
   - Estimate (not measured): 15-25% less GPU time, resting on (a).
4. M9 (S3-compatible storage beyond R2; architecture §10) is recorded but not planned yet; it
   comes before MCP, which stays out of scope unless the architect asks.
