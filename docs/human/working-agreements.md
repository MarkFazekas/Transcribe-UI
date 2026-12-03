# Working agreements (human input)

Source: the architect's initial brief (2026-11-26) and later chat input (from 2026-11-27),
translated to English.

## Roles and communication

- The repo owner acts as **architect**, not product. Product questions (UI, behaviour) go to
  product via `docs/ai/questions-for-product.md`. Architecture, hosting, CI and implementation
  decisions are agreed with the architect via `docs/ai/questions-for-architect.md` and chat.
- Chat may be in Hungarian. The project itself (code, docs, commits, PR texts, product
  questions) is in English.
- Interim reports are short. If compacting would save tokens without hurting quality, the last
  line of a report is `Compactable: True`; otherwise the line is omitted. No explanation either
  way.

## Autonomy and blockers

- Work continues until a real blocker. Do not stop for a question that can be written down.
- A normal (never force) `git push` of a feature branch is not a blocker: it is done without
  asking (architect, 2026-11-27: "Isn't it written somewhere that you work until there is a
  blocker, and that git push is not a blocker?").
- Who pushes (architect, 2026-12-01): "The sub-agent should push."
- Open product questions go to `docs/ai/questions-for-product.md` with numbered IDs (Q1, Q2,
  ...), each with a proposed default, so answering "default" is enough. Surface them early,
  especially before a product meeting.
- Developer/architect questions go to `docs/ai/questions-for-architect.md` (IDs A1, A2, ...)
  and are raised in chat.
- Unimportant questions must not become blockers: decide sensibly, record the decision, move
  on. If confirmation still seems necessary, state the decision situation, the decision taken
  and why.
- When the answer is "default", apply the proposed default and record it.
- Answered questions are taken out of the question files; the answers and what follows from
  them are put in their place in the docs.

## Session continuity

- The repo tracks the state of the work, so the architect does not have to copy handoff notes
  between sessions: telling a new session to continue is enough for it to pick up the work.
- Feature PRs do not update `docs/ai/status.md`; it is updated in a separate docs-only PR
  after merges. (Reason: every parallel PR edited it, so after each merge the others
  conflicted, and conflicting PRs get no CI.)

## Quality first

- Quality and the end-user experience are the first and main principle (architect).
- Never compromise quality or usability because of usage quota. Stopping and resuming later is
  fine; nothing is lost.
- If a stop is imminent (quota or `/exit`), stop in an orderly way: finish the step in progress
  or save its state, and do not start anything new.

## Less over-engineering

- Work with less over-engineering (architect, 2026-11-30: "Let's write down somewhere that we
  should try to work with less over-engineering, or those should be architect questions."
  Earlier, on Q29, 2026-11-27: "This is over-engineering an edge case.").
- A rare edge case gets the simplest safe outcome: refuse with a clear error, let the run
  fail, or let the existing cleanup handle it.
- More complex handling of a rare case is not built on Claude's own judgment. It is asked as
  an architect question (`questions-for-architect.md`) with the simple outcome as the proposed
  default.
- Review findings (plan or code reviews) are proposals: weigh how rare the case is against the
  code the fix adds. Plan review rounds stop once only edge cases remain.

## Sub-agents and models

- Run as many sub-agents in parallel as give a real speed-up without hurting quality. Do not
  parallelise when coordination, conflicts or merges cost more than parallelism gains. (This
  governs parallelism only; file writing is always delegated, see below.)
- Use Sonnet (or Haiku where adequate) where it does not hurt quality.
- The main session only orchestrates (inspecting diffs, checks and CI watches, starting
  reviews, merging PRs, deciding on findings). All file writing goes to
  sub-agents, including rebase conflict resolution and small doc edits (architect,
  2026-11-27, after the main session had resolved rebase conflicts itself: "Why are you
  working on the main thread?").
- The one exception: the main session writes `docs/ai/status.md` itself (architect,
  2026-12-01: "Writing status.md [by sub-agents] is not good because the sub-agents
  collide").
- At most 2-3 developer (code-writing) sub-agents run at the same time; `code-reviewer`
  sub-agents do not count toward this limit (architect, 2026-11-28: "max 2-3 developer
  sub-agents at once").
- Temporarily at most 2 developer sub-agents, from 2026-11-30 until the architect lifts it.
  Running agents are not stopped; the new cap applies as they finish (architect, 2026-11-30:
  "Temporarily lower sub-agent parallelism to 2 as the current ones finish").
- Developer sub-agents may start their own sub-agents (cheaper models under the same
  condition), but must close them: every helper is finished or stopped before the agent
  reports, and running helpers count toward the cap (architect, 2026-11-28: "They may start
  their own sub-agents, they just have to close them").
- New architect feedback can be collected and handed to a running developer agent later,
  together, instead of interrupting it for each item (architect, 2026-11-29: "Feedback can
  be collected for a later point, so we don't disturb the running agent again and again.").
- The main session can run at medium effort; code reviews and concurrency or
  failure-handling work stay at high effort.
- The code review is started by the main session, not by the sub-agent that wrote the code.
- Side questions (research, "would X help?") are handled by sub-agents so the main thread does
  not stall.

## Git and CI

- Conventional commits. No Claude co-author or other attribution lines in commits, and no
  "Generated with Claude Code" or similar line in PR descriptions.
- Rebase only before a branch's first push; afterwards merge `origin/main`. Never force push.
- Never work directly on `main`: branch + PR; a sub-agent reviews each PR before merge.
- `main` is protected: PR required, signed commits required, status checks must pass.
- PRs are merged by squash merge only; merge commits and rebase merges are disabled in
  the repo settings (architect, 2026-11-28).
- A few minutes after a merge, re-check the CI runs. Waiting for CI must not block other work,
  but the result must be checked.
- A PR whose CI is green and that has no high (or behaviour-breaking medium) finding open is
  merged even when low review findings or a missing test are still open; a new agent with a
  fresh context fixes them afterwards (architect, 2026-11-30: "Merge it because it's green,
  then a new agent with clean memory does the test.").
- Every check of a PR counts before merging, not only `ci`, and after a merge every run of
  `main` for the merge commit is checked (architect, 2026-11-30, after a PR was merged with a
  failed `release-worker` run: "Did you see that release-worker died?").
- CI is scoped sensibly: release builds only when relevant code (UI app, deployed app) changed;
  no publishing on PRs. The only uploaded artifacts are the runnable single-file executables,
  two per platform (GUI and CLI; architect decision A20), with no extra zip or other files.
  Exception: the two macOS GUI files are disk images (`.dmg`, one per architecture, each
  holding `Transcribe-UI.app`) instead of executables (architect, A23: "default", 2026-11-28).
  Exception: each release also carries the FFmpeg source tarball, with a note on why it is
  there (architect, A25: "Put in a tarball, with a note on why it is there.", 2026-11-28).
- Desktop release builds on pull requests. The proposal: a pull request runs `release-desktop`
  only when packaging-relevant files change, or when it has the `release-build` label; every
  push to `main` keeps the full build on the same paths as before. The architect's answer
  (2026-11-29): "The proposal is good."
- Local lint, typecheck and tests run in parallel (UI app and deployed app at the same time),
  but no parallelism without real gain (e.g. no pytest-xdist).
- CI speed-up (architect, 2026-11-29):
  - Lint and tests run as two separate CI jobs.
  - If ruff, mypy and flake8 have no point on Windows, run them on Linux only.
  - The tests get a measurement that shows the 10 slowest tests.
  - pytest-xdist only as the last resort, and only with the architect's manual approval.
  - pytest-xdist approved (architect: "Use GitHub Actions, don't kill the machine. Prepare the
    pytest-xdist PR. If it does everything right I may even approve it.", then "xdist approved,
    once it is done.", 2026-11-29).
  - Splitting the Windows desktop tests onto 2 runners with pytest-split (architect,
    2026-11-29, accepting the proposal): "The split can go ahead."
- macOS tests (architect, 2026-11-29): "macOS tests are not needed."
- Dependabot (architect, 2026-11-29): "Dependabot can go."
- Finished fixes are not thrown away even if the experiment they belonged to is dropped.
- The repo will be private for a longer time (architect, 2026-12-03: "I want it private for a
  longer time."). The Free plan's Actions storage (0.5 GB) and minutes then apply: workflow
  artifacts are kept 1 day.

## Secrets and data

- Passwords or credentials never get committed. Remove them from received data files before
  committing.
- During development, credentials live in an uncommitted local `.env` file; in CI in GitHub
  repository or environment secrets.
- Claude's R2 access uses the app's own read-write key (architect, 2026-11-29: "The same key
  as the thing uses"), in `.env` as `R2_ENDPOINT_URL`, `R2_BUCKET`, `R2_ACCESS_KEY_ID` and
  `R2_SECRET_ACCESS_KEY`. Claude only lists and reads objects with it; it never puts, copies,
  deletes or changes anything in the bucket unless the architect explicitly asks at that
  moment.

## Real infrastructure

- Tests or checks that start anything on Runpod run only while the architect is present and
  after an explicit go, one at a time. Nothing is started on Runpod autonomously.
- The read-only Runpod token may be used without the architect.
- `RUNPOD_API_KEY_POD_STOP` in `.env` is the app's own Runpod key, entered by the architect
  for stopping the test pod (architect, 2026-11-29: "Give me an interactive command with
  which I give you write permission so you can stop the worker if needed", then, on hearing
  that the reaper stops a pod only 10 minutes after its name's deadline: "Oh, then stop it
  within 10 minutes").

## Process gate

- First: create the repo. Then research (Runpod deploy, templates, the referenced repos, docs)
  and surface open questions for both architect and product.
- Before development starts, the architect reviews the technical docs. After that,
  development proceeds until the next blocker.
