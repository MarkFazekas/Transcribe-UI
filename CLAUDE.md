# CLAUDE.md

Transcribe-UI: a desktop app (GUI + CLI; MCP is out of scope unless the architect asks) that
selects local audio/video files, uploads their audio to Cloudflare R2 in resumable batches
and starts a Runpod GPU worker that transcribes them with Whisper into subtitles; the app
then places the subtitles locally.

## Read first

- `docs/ai/status.md` — current state and next steps; start here when asked to continue.
  Milestones: `docs/ai/architecture.md` §10 (the PR that completes a milestone or part marks
  it **(built)**).
- `docs/human/requirements.md` — what was asked (source of truth for scope).
- `docs/human/working-agreements.md` — roles, communication, git/CI and secret rules.
- `docs/ai/architecture.md` — current design. `docs/ai/tooling.md` — lint, tests, CI, hooks.
- Open questions: `docs/ai/questions-for-product.md` (Q#),
  `docs/ai/questions-for-architect.md` (A#).

## Working rules (summary of docs/human/working-agreements.md)

- Quality and the end-user experience are the main principle (see working-agreements).
- The user is the **architect**. Architecture, hosting, CI and implementation questions go to
  `questions-for-architect.md` and chat; product (UI/behaviour) questions go to
  `questions-for-product.md`, each with a proposed default. "default" means: apply the
  proposed default.
- Less over-engineering: a rare edge case gets the simplest safe outcome (clear error, the
  run fails, existing cleanup); anything more complex is an architect question with the simple
  outcome as the default. Review findings are proposals, weighed by rarity against added code;
  stop plan review rounds once only edge cases remain.
- Chat may be Hungarian; everything in the repo is English.
- Keep interim reports short. If compacting would not hurt quality, end the report with the
  line `Compactable: True`; otherwise omit the line.
- Keep `docs/ai/status.md` current, but not in feature PRs (parallel PRs would conflict on
  it). After merges, the main session updates it in a small docs-only PR (`docs: update
  status`). Before an orderly stop, put the current status into such a PR and push it, so a
  new session can continue from "continue" without a handoff note.
- Work until a real blocker; a merged PR is not a stopping point (start the next planned item
  while `main`'s runs are checked). Record small decisions instead of asking. Never trade
  quality for quota; stop in an orderly way (finish or save the current step, start nothing
  new).
- The main session only orchestrates: all file writing (merge conflicts and small doc edits
  included) always goes to sub-agents. The one exception is `docs/ai/status.md`, which the
  main session writes itself (sub-agents writing it collide). How many run in parallel
  depends on the real speed-up, within the cap of 2-3 developer sub-agents (current cap in
  working-agreements; reviewers do not count). Sonnet/Haiku where quality allows.
- Effort: the main session runs at medium. `code-reviewer` sub-agents and any agent writing
  concurrency or failure-handling logic (threads, processes, restarts, timeouts, retries) run
  at high effort (pass `effort: "high"` when the agent definition does not set it).
- Reviews are always started by the main session, never by a sub-agent: sub-agents write
  code, the main session runs the `code-reviewer` on the result and decides on the findings.

## Git

- Never commit on `main`. Branch → PR → `code-reviewer` sub-agent review → merge.
- Conventional Commits; no co-author or attribution trailers in commits and no "Generated
  with Claude Code" line in PR descriptions. Signed commits (configured).
- Rebase only before a branch's first push; afterwards merge `origin/main` or cherry-pick the
  commits onto a fresh branch. **Never force push**. Pushing a feature branch is not a blocker: a
  developer sub-agent pushes its own branch (normal push, never `main`) and opens the PR when
  its work is committed, gitlint and checks pass, then reports the PR number and head SHA; the
  main session reviews that exact commit and merges. Fixes are new commits pushed by the fixing
  sub-agent; conflicts are resolved by merging `origin/main`. The status PR is the exception:
  the main session writes, pushes and opens it.
- Merge (squash) once every check is green (`gh pr checks`) and no high (or
  behaviour-breaking medium) finding is open, even with lows open; fix those later with a
  fresh agent. Merge with `--match-head-commit <reviewed sha>`, so an unreviewed push cannot
  slip in. After a merge, re-check all of `main`'s runs a few minutes later without
  blocking other work (`gh run watch --interval 60`; see tooling).
- The `.env` keys have limits on their use: see working-agreements (secrets, real
  infrastructure) and tooling (environment).
- Never commit credentials. Local secrets live in `.env` (git-ignored); CI uses GitHub secrets.

## Code

- uv workspace, Python 3.13: `packages/contracts` (shared Pydantic models),
  `apps/desktop` (backend + frontends), `apps/worker` (Runpod worker).
- Business logic lives only in the backend. Frontends (GUI, CLI, any future frontend) build
  Pydantic requests and render responses; the same request must produce the same response from
  every frontend. Clock, ID generation and external clients are injected so this stays
  testable.
- Layout (Django-like): per app/sub-package `constants.py` (each constant with a one-line
  comment; no `_CONSTANT`s at the top of other modules), `classes.py` for Pydantic models,
  `models.py` for SQLAlchemy models, Alembic migrations in `migrations/`.
- Never start anything on Runpod (pods, tests, checks) unless the architect is present and said
  go; one at a time. Exception: the read-only key (`RUNPOD_API_KEY_READONLY`, created with
  "Read Only" permission) may be used at any time. The only other standing exception:
  `RUNPOD_API_KEY_POD_STOP` may terminate the current architect-started test pod, nothing
  else (see tooling).
- The local disk (C:) is currently nearly full: no local work above about 200 MB; measure in
  GitHub Actions (see tooling, environment).
- Strict quality bar: ruff (`ALL`) + flake8 with wemake and other plugins + mypy strict. Fix
  findings rather than suppressing them; any `noqa` names the code and gives a reason.
- Tests: few unit tests; mostly regression and flow tests (see architecture §7).
- Run checks from the repo root: `uv run ruff format .`, `uv run ruff check .`,
  `uv run flake8 .`, `uv run mypy <src>`, `uv run pytest <tests>` (or `scripts/check.py` once
  it exists, which runs members in parallel).

## Documentation

- `docs/human/`: only what humans (architect, product) said. Record new human input here,
  translated to English, without interpretation.
- `docs/ai/`: what Claude derives from inputs and discoveries: status, architecture, tooling,
  questions, `plans/` (per-milestone plans) and `research/` for reusable external facts (with
  sources).
- Keep information that stays useful; no change history or narratives (git has the history).
  Update the relevant doc in the same PR as the code that changes the behaviour.
- Tables only for short cells; longer entries go in lists, so parallel PRs do not conflict.
- When a question is answered, remove it from its file: record the answer in
  `docs/human/requirements.md` (accepted defaults written out) and put its consequences into
  the affected docs and code. Question IDs are never reused.

## Hooks

A Stop hook (`.claude/hooks/review_gate.py`) asks for a `code-reviewer` sub-agent review when
files changed during the turn. Address high/medium findings (or justify) before finishing.
