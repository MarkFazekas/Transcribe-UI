# Tooling

## Environment

- uv manages Python (3.13, `.python-version`) and the workspace. `uv sync --all-packages`
  installs every member plus the root's default dependency groups, `dev` and `lint-ci` (plain
  `uv sync` installs only the root project and the contracts, not the apps).
- Credentials for local integration work live in an uncommitted `.env` (see `.gitignore`,
  mode 600); CI uses GitHub repository/environment secrets. Local names:
  `RUNPOD_API_KEY_READONLY` (a Runpod key created with "Read Only" permission; usable without
  the architect, e.g. to list pods or read the GPU catalog). Anything that creates, changes or
  deletes on Runpod (including starting pods) needs the architect present. The only other
  standing exception is `RUNPOD_API_KEY_POD_STOP` (the app's own Runpod key): it may only
  terminate the pod of the current architect-started test run, and only when that pod is still
  alive about 10 minutes after the run finished (all results in R2, the worker idle); it never
  creates, starts, resumes or changes anything. Pod responses can contain `env` values (R2
  secrets): never print or log them. `R2_*` is the app's own read-write key: Claude only lists
  and reads objects with it (see `docs/human/working-agreements.md`, secrets).
- The development machine is WSL, whose disk image lives on the C: drive, which is currently
  nearly full (WSL's `df -h /` overstates the free space; check `df -h /mnt/c`). A full disk crashes WSL and
  every session with it, and can leave zero-length files in `.git` and the worktrees. No local
  work above about 200 MB (image layers, large downloads or extractions): run such
  measurements in GitHub Actions. After a crash, look for zero-length files (`find -size 0`)
  and run `git fsck`.

## Lint and typecheck

Taken from `ApplicantFilterSystemO/manager_backend` (see `research/reference-lint-config.md`)
and adapted. Both linters are needed: ruff does not implement wemake-python-styleguide (WPS),
flake8-assertive, flake8-spellcheck, flake8-pydantic, several bugbear rules (B036, B037,
B040–B042, B902, B906–B908, B910, B950) and a few print/annotation/naming rules.

| Tool | Config | Notes |
|---|---|---|
| `ruff format` | `pyproject.toml` `[tool.ruff.format]` | double quotes, 120 columns |
| `ruff check` | `[tool.ruff.lint]` | `select = ["ALL"]`, WPS declared `external`, mccabe 8 |
| `flake8` | `.flake8` | plugins pinned in the `dev` group; spellcheck words in `whitelist.txt` |
| `mypy` | `[tool.mypy]` | `strict = true` + `pydantic.mypy` plugin |

Deviations from the reference: `W503`, `E704` and `E701` ignored (they contradict
`ruff format`; setting `ignore=` replaces flake8's default ignore list), ruff mccabe aligned to
8, `exclude` added to `.flake8`, `pandas` dictionary dropped, fresh `whitelist.txt`, pytest
`--import-mode=importlib`. Tests additionally ignore `WPS202` (module members), `WPS221`
(Jones complexity: assertions read better inline) and `N802` (`http.server` handler names in
fakes); ruff's `INP001` is ignored for `tests/` and `scripts/` (no `__init__.py` on purpose).

Spellcheck: add genuine technical words to `whitelist.txt` (one per line, lower case) instead
of `noqa`. Any `noqa` needs the specific code and a reason in a comment.

Commands (from the repo root):

```
uv run ruff format .
uv run ruff check .
uv run flake8 .
uv run mypy <member src dirs>
uv run pytest <member tests dir>
```

`uv run scripts/check.py [--fix] [--only {lint,test}] [--slowest] [--serial] [--split N/M] [target ...]`
runs all of these per target in parallel (the repo tooling and each workspace member at the same
time; steps within a target run in order, with a separate mypy cache per target and platform)
and prints one block per target with each step's time; a failed step prints its output.

- `--only lint`: ruff format --check, ruff check, flake8, mypy, (desktop) the catalog check and
  (tooling) actionlint on the workflows, with shellcheck on their `run:` scripts (both binaries
  from the `lint-ci` group: `actionlint-py`, `shellcheck-py`, so CI and local runs check the
  same).
  `--only test`: pytest only. Default: both (local use and the agents). `--fix` belongs to the
  lint part and is refused with `--only test`; `--split` needs `--only test` and exactly one
  target.
- pytest always runs with `--durations=10`, so a failed run's output shows the 10 slowest test
  phases (setup, call or teardown; pytest's default `--durations-min` of 5 ms hides faster
  ones). `--slowest` prints them under a passing pytest step too and, when
  `GITHUB_STEP_SUMMARY` is set, appends them to the job summary (`### Slowest tests: <target>
  (<sys.platform>; pytest step <seconds> s)`; the step time shows how even the Windows shards
  are). CI passes it; locally it is off to keep the output short.
- mypy checks only the `sys.platform` branch of the platform it checks for (a Windows-only
  branch is unreachable on Linux and never type-checked there). The `desktop` and `tooling`
  targets branch on `sys.platform` (media runner and Windows job object, file locks, path
  search, language detection, the build and smoke scripts), so `check.py` runs mypy for them
  once per shipped platform: `--platform linux`, `win32` and `darwin`, on any host. The worker
  (Linux only) and the contracts have no such branches and get one run. This is why CI needs no
  Windows or macOS lint job.
- pytest-xdist (approved by the architect, 2026-11-29): `check.py` runs the `desktop` and
  `worker` tests with `-n auto --dist load` (one worker per CPU, each test to the next free
  worker). Whenever one `check.py` call runs both (with no target names, or with both named),
  each is capped at half of the usable CPUs (`--maxprocesses`; `scripts/check_xdist.py`), so
  together they start about as many workers as there are CPUs, not twice as many (`-n auto`
  counts physical cores when psutil is installed, so the cap can be above what it starts; on one
  CPU each still gets one worker). `--serial` runs them without workers;
  `PYTEST_XDIST_AUTO_NUM_WORKERS=N` sets how many workers `-n auto` starts. The `contracts` and
  `tooling` suites stay serial: measured on GitHub's 4-CPU runners, contracts took 1-2 s either
  way and tooling 10 s serially against 7-9 s on workers, a gain too small for the extra worker
  processes. Measured pytest step times on those runners (two or three runs, seconds):

  | Leg | serial | `load` | `loadfile` |
  |---|---|---|---|
  | desktop, ubuntu-24.04 | 475-570 | 172-199 | 201-234 |
  | desktop, windows-2025 | 730-842 | 295-454 | 355-385 |
  | worker, ubuntu-24.04 | 59 | 20-24 | 26-27 |

  `load` beat `loadfile` on Linux in every run; on Windows the ranges overlap. A likely cause
  (not measured) is that `loadfile` sends a whole file to one worker, and the long files
  (`test_gui_review_view.py`, `test_cleanup.py`) keep it busy at the end. `--dist loadgroup` was
  measured too and grouped nothing: the tests of the 20 000-file `large_tree` session fixture
  still ran on different workers, each building the tree. Reading xdist 3.8 and pytest 9
  suggests why (a hypothesis): xdist adds the group to `item._nodeid`, which pytest 9 no longer
  reads. Instead, `large_tree` is built once per run below the run's temp folder, under a
  filelock lock (`support/trees.py`): the first worker that needs it builds it, the others wait
  for the lock; a builder that died leaves no done mark, so the next holder builds it again.
- Plain `uv run pytest <tests>` runs serially (`addopts` has no `-n`). With `-n auto` in the
  command, add `-n 0` (or `-p no:xdist`) for `--pdb`, breakpoints and tracebacks without the
  worker wrapping.
- pytest-split (approved by the architect): `check.py --split N/M` runs only shard N of M of
  each selected suite (`--splits M --group N`, on the xdist workers as usual), balanced by the
  suite's committed durations file, `<tests>/.test_durations` (only
  `apps/desktop/tests/.test_durations` exists). CI splits only the Windows desktop leg, into two
  runners (its pytest step took ~450 s of a ~9 min job; Ubuntu's ~4.4 min leg stays whole). The
  default `duration_based_chunks` algorithm cuts the suite, in collection order, into
  contiguous chunks of about equal recorded time, so a module's tests and fixtures mostly stay
  in one shard; the shards together are exactly the full suite, each test in one shard, by
  pytest-split's construction. `scripts/tests/test_workflows.py` guards it cheaply: it collects
  (`--collect-only`, nothing runs) the whole suite and every shard of each split leg in `ci.yml`
  at once, with the commands `check.py` builds for a CI leg, and the shards must be disjoint and
  together select exactly the tests of the unsplit collection.
  A test missing from the file counts as the average recorded duration, so a stale file only
  costs balance, never coverage. Durations recorded on Linux balance the Windows shards well
  enough (the shards only need the ratios); regenerate the file from a Windows run when the two
  Windows shards' times drift more than about 20% apart. Refresh it after larger test changes
  too (`--store-durations` works under xdist, the controller writes the file last;
  `--clean-durations` drops removed tests):
  `uv run pytest -q -n auto --dist load apps/desktop/tests --store-durations --clean-durations
  --durations-path apps/desktop/tests/.test_durations`.
- Random orders (pytest-randomly, seven seeds, both OSes) and `load`/`loadfile` runs found no
  dependency between tests. pytest-randomly is not a dependency (no architect approval);
  `uv run --with pytest-randomly pytest [--randomly-seed=N] <tests>` runs a suite in a random
  order to check again (the plugin turns itself on and prints the seed of the run).

CI runs the same script per changed target, lint and tests as separate jobs (CI/CD below).
The `tooling` target (`.claude/hooks`, `scripts`) runs `scripts/tests` (the pure parts of
the build and smoke scripts; pytest's `pythonpath` has `scripts`, so they import the scripts as
top-level modules; `test_workflows.py` checks the workflows' structure on their parsed YAML:
every job has a timeout, every action is pinned by SHA with its version as a comment, `ci.yml`
has a paths filter per target covering its member, every push to `main` runs on its own, the
split legs cover shards 1..M and the durations file parses, and `release-desktop.yml` keeps its
label trigger without a paths filter, every job behind `scope`, `publish` on `main` and one
spelling of the label); a member's `packaging/` folder is type-checked with its sources (the
desktop's PyInstaller hooks and runner, against `types-pyinstaller`).

Schema snapshots of the contract (`packages/contracts/tests/snapshots/`) are regenerated with
`UPDATE_SNAPSHOTS=1 uv run pytest packages/contracts/tests`; review the diff. The desktop's
`Request`/`Response` schema snapshots (`apps/desktop/tests/snapshots/`) and golden files
(`apps/desktop/tests/golden/`) are regenerated the same way with
`UPDATE_SNAPSHOTS=1 uv run pytest apps/desktop/tests` (serially, as plain pytest runs; an update
rewrites only the files that differ, each atomically, so a test on another xdist worker never
reads one half written, but on Windows the rename fails while another worker has the file open).
On a rebase conflict in a snapshot or golden file, regenerate it; never merge it by hand.

The desktop's R2 tests use moto behind the app's own client settings: `conftest.py` sets
`MOTO_S3_CUSTOM_ENDPOINTS` to the test endpoint `https://r2.example.invalid` before moto loads
its S3 routes, so a test without the mock fails on DNS instead of reaching a network. Error
mapping uses botocore's `Stubber`. The credential and storage tests use the `conftest.py`
fixture `no_credential_logs`, which captures DEBUG records and fails on any test credential. Golden files of the credential requests are named after the
action first (`store_credentials_*.json`): `.gitignore` drops `credentials*.json`.

Desktop tests never call the real Runpod API (not even read-only): the Runpod client gets an
`httpx.MockTransport` over the fake API in `apps/desktop/tests/support/runpod_api.py`, and
retry waits are recorded, not slept.

Desktop tests import their helpers as `support.*` from `apps/desktop/tests/support/` (pytest
`pythonpath` in the root `pyproject.toml`; `support` is first-party for isort). The desktop CLI
runs as `uv run transcribe-ui ...` (`schema`, `run <request.json | ->`, `credentials`,
`--version`) after `uv sync --all-packages`.

The GUI runs from source as `uv run transcribe-ui-gui` (a `[project.gui-scripts]` entry) after
`uv sync --all-packages`. Its log is `transcribe-ui-gui.log` in the user log
dir, and it uses the real per-user state like the CLI.

GUI tests (pytest-qt, `qtbot`) run headless: `conftest.py` sets `QT_QPA_PLATFORM=offscreen`
with `setdefault`, so `QT_QPA_PLATFORM=xcb uv run pytest apps/desktop/tests/test_gui_shell.py`
(or `windows`, `cocoa`) shows the windows. No Xvfb, no screenshots. Tests wait on the event loop
with `qtbot.waitUntil` (`support.gated.wait_for`), never with sleeps; the gated fake runner
(`support/gated.py`) holds chosen actions until released, so pool and cancel states are
deterministic.

Desktop test backends come from `support.fakes.seeded_ports(root)`: fixed clock, seeded ids and
the local state under `<root>/app/{data,config,cache,log}`; close `ports.state` when a test opened
the database (the parity runner closes its legs). The CLI run by hand uses the real per-user
directories (architecture §3.8); its log is `transcribe-ui-cli.log` in the user log dir. Every
schema or payload change is a new Alembic revision (architecture §3.8; the existing ones are never
edited), so a local database upgrades on its next opening; `test_state_revisions.py` upgrades a
database of an older revision holding old payloads. Alembic revisions
(`state/migrations/versions/`) are frozen snapshots, so `.flake8` lets them use literal names and
lengths (`WPS226`, `WPS432`) instead of app constants.

## Dependencies

- The worker's GPU stack (WhisperX, torch cu128 from the PyTorch index) is the worker's
  optional `engine` extra. `uv sync` and CI do not install it; worker tests use a fake engine.
  The Docker build installs it (`uv sync --package transcribe-worker --extra engine`).
- boto3 is typed through the `types-boto3[s3]` dev dependency (imported only under
  `TYPE_CHECKING`).
- The workflow tests parse YAML with PyYAML (`pyyaml`, typed by `types-pyyaml`, dev group).
- actionlint and shellcheck come from the `lint-ci` dependency group, a default group (a local
  `uv sync` installs it) that CI installs only in the tooling lint job: every other CI and release
  `uv sync` that takes the default groups passes `--no-group lint-ci` (a member's `--package`
  sync, `--only-dev` and `--no-default-groups` leave them out anyway; a bare `--no-dev` does
  not), and `uv run` there is `--no-sync` (a syncing `uv run`
  installs the default groups); `scripts/tests/test_workflows.py` checks both. `shellcheck-py`
  is a wheel whose hash `uv.lock` pins. `actionlint-py` has no wheel: `uv.lock` pins the sdist's
  hash, and building it downloads the platform's actionlint archive from GitHub's releases,
  retried up to five times and checked against the SHA-256 in the sdist's `checksums.cfg`, so the
  binary is pinned through the sdist but the install needs github.com. Its build requirements
  (setuptools, wheel, requests, semver) are not locked; uv builds them in isolation and caches
  the built wheel.
- CI puts an `ffmpeg` and `ffprobe` on `PATH` for the worker and desktop targets; the worker's
  decode tests and the desktop's media tests run the real binary, the desktop's generating tiny
  media with `lavfi` sources in `apps/desktop/tests/support/media.py`; locally it must be on
  `PATH`. Ubuntu legs: apt's `ffmpeg` (reliable, and a second, fully featured build next to the
  shipped one, which `release-desktop.yml` already tests on every platform). The Windows desktop
  leg: the shipped static LGPL build, restored (never saved) from `release-desktop.yml`'s cache
  with the same path (`build/ffmpeg/dist`), key (`build_ffmpeg.py pins --platform windows-x64`)
  and `enableCrossOsArchive`, put first on `PATH` and checked with
  `build_ffmpeg.py verify --first-on-path`. A pull request can restore entries of its own ref,
  of its base branch and of the default branch (`main`), and only `release-desktop` saves this
  entry (on a miss, on every run that builds), so the entry normally comes from `main`'s runs;
  ci's restores keep it from the week-unused eviction. On a miss (an evicted entry, or changed
  build scripts that no `main` run has built yet) the leg falls back to Chocolatey, retried up to
  three times and passed only once the `ffmpeg` and `ffprobe` shims run, since Chocolatey can
  exit 0 without installing. A `::notice::` names the source used. A hit never falls back: a
  broken Windows entry on `main` fails the Windows leg of every desktop pull request, by design
  (the Windows build is cross-compiled, so `release-desktop` cannot run it before saving it);
  the recovery is a `CACHE_SALT` bump in `scripts/build_ffmpeg_pins.py`, which changes the key
  (until an entry with the new key exists, the leg falls back to Chocolatey) and makes the next
  `main` run rebuild. The generator uses only
  FFmpeg's own encoders (Opus through the native encoder with `-strict experimental`), so the
  same tests also run on the bundled LGPL build in `release-desktop.yml` (and on the Windows ci
  leg); `apps/desktop/tests/fixtures/zlib_subtitles.mkv` (a zlib-compressed
  SubRip track, made with mkvmerge as noted in `support/media.py`) needs an ffmpeg with zlib,
  which every common build has. Kill-on-cancel and
  timeout through the media adapter are tested on every OS with a Python child standing in for
  ffmpeg (directly and behind a shim-like parent, `test_media_kill.py`); the same tests on the
  real ffmpeg read a named pipe and run on POSIX only.
- The Windows desktop leg sets `LongPathsEnabled` to 1 before pytest (the runner is
  ephemeral; HKLM needs the administrator a GitHub-hosted runner is) and exports
  `REQUIRE_LONG_PATHS=1`, so `test_long_paths_windows.py` must find long paths `enabled` and
  write past MAX_PATH instead of skipping.
- The desktop's runtime dependencies for all of M5 (pydantic, sqlalchemy, alembic,
  platformdirs, keyring, httpx, boto3) were added at once by M5.1, so parallel parts do not
  conflict on `uv.lock`. `keyring` and `platformdirs` ship their own types.
- The release build's tools are the desktop app's `packaging` dependency group (PyInstaller
  only: the icon's `.ico` and `.icns` are committed, made by `scripts/build_icon.py` with Qt),
  installed only into the build environment
  (`uv sync --locked --no-dev --no-editable --package transcribe-ui --group packaging`), never
  with the dev tools, so no dev tool can reach a bundle. The dev group has only
  `types-pyinstaller` for the packaging files' types.
- The GUI uses `pyside6-essentials` (QtCore, QtGui, QtWidgets, QtTest; LGPL modules only) as a
  runtime dependency and `pytest-qt` as a dev dependency, both added by M6.2 for all of M6.
  mypy strict uses PySide6's own stubs; no override was needed. Only `gui/` imports Qt, and the
  CLI never imports `gui/` (tested). CI's Ubuntu desktop leg installs the libraries Qt loads
  even offscreen: `libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3` (apt); Windows
  needs nothing extra.
- Qt overrides keep Qt's names (`closeEvent`, `run`, `reject`, later `rowCount`, `data`,
  `index`) and carry `@typing.override`, which mypy checks and both ruff's and pep8-naming's
  N802 honour. WPS110 does not: `.flake8` ignores WPS110 for `*/gui/*/models.py` and
  `*/gui/*/*table.py`, the Qt item models (`data`, `index`, `setData`'s `value`; ruff needs
  none). An override returns
  `object` rather than `Any` (flake8-annotations' ANN401), and Qt's default parent index is a
  module constant (`TOP_LEVEL = QModelIndex()`, WPS404).
- pytest-qt imports QtGui, QtWidgets and QtTest when pytest starts, which needs the system
  libraries Qt loads. `scripts/check.py` therefore runs pytest with `-p no:pytest-qt` for every
  target except `desktop` (the only one CI installs them for); run other members' tests by
  hand the same way on a machine without them.
- mypy runs on the worker without the `engine` extra: `[[tool.mypy.overrides]]` sets
  `ignore_missing_imports` for `whisperx`, `torch`, `torchaudio`, `ctranslate2` and
  `faster_whisper`; only the engine adapter modules (`engine/whisperx_engine.py`,
  `engine/silero.py`, `engine/bake.py`) import them.
- Markers: `integration` (real R2/Runpod) and `gpu` (needs the GPU stack) are deselected by
  default and in CI; Runpod ones that create or change anything run only with the architect
  present (read-only calls may run any time).

## Translations

- Babel (a dev dependency only; the app reads the catalogs with the standard library) through
  `uv run scripts/catalogs.py update`: it extracts the texts marked with `tr` and `ntr:1,2`
  (no default keywords: `_` is the linters' name for unused values) from the files
  `apps/desktop/babel.cfg` maps into `transcribe_ui/locale/transcribe_ui.pot` (sorted by msgid,
  file names without line numbers, so moving code changes nothing), merges it into the `en`
  and `hu` catalogs (new texts empty, removed ones dropped, no fuzzy matching) and compiles the
  committed `.mo` files, so the app also runs from source. A file whose content would not
  change apart from its `POT-Creation-Date` is not rewritten. A new or changed text therefore
  means: run `update`, write the Hungarian text in `hu/LC_MESSAGES/transcribe_ui.po`, run
  `update` again (it compiles the `.mo`). `.gitattributes` marks `.mo` files binary.
- The desktop target of `scripts/check.py` runs `scripts/catalogs.py check`: it fails when
  `update` would change a file (the `.pot` equals a fresh extraction and each `.po` the merge
  of it, ignoring `POT-Creation-Date`; each `.mo` equals a fresh compile), when a Hungarian
  text is missing or fuzzy, or when a Hungarian text does not use exactly the `{fields}` of
  its English text, format specs included (`{cost:.2f}`, `{audio_s:duration}`).
- PyInstaller bundles the `.mo` files in both executables (data of the `transcribe_ui`
  package, `transcribe_ui/locale/**/*.mo`, through the project hook; not the `.po`/`.pot`) and,
  in the GUI executable, Qt's `qtbase_hu.qm` (Qt's translations folder; without it Qt's own
  buttons stay English). The release smoke test (`cli-help-hu`) runs the CLI's `--help` in
  Hungarian on every OS (Linux with `LANGUAGE=hu`, Windows and macOS after setting the
  `language` setting to `hu`) and looks for the Hungarian help of `--version` read from the
  repository's `hu` catalog; the GUI checks then run in Hungarian too, and the GUI's smoke mode
  fails when Qt's Hungarian translation did not load.

## User docs and screenshots

- `README.md` is the product page for users; `docs/cli.md` is the command line's reference
  (every request, its fields, responses, confirmations, exit codes). A PR that changes what a
  user sees or sends updates them: a new or changed request or field goes into `docs/cli.md`
  (`apps/desktop/tests/test_cli_reference.py` fails when a request action has no
  ``### `<action>` `` section, or a request field is not named in its section), and every
  command and request shown in either file must run as shown against the CLI (check new ones
  with `uv run transcribe-ui ...` in a sandbox: the `XDG_*` folders under a temporary folder,
  `PYTHON_KEYRING_BACKEND=keyring.backends.fail.Keyring`, no `R2_*`/`RUNPOD_API_KEY`
  variables; requests that would reach R2 or Runpod then answer `credentials_missing` without a
  network call). `scripts/tests/test_doc_links.py` (tooling target) checks that the relative
  links of both files name existing files and their anchors existing headings (GitHub's
  anchor rules); links with a scheme are not followed. `ci.yml`'s `tooling` filter lists
  `README.md`, `docs/**` and the other files the two link to (`LICENSE`, `CLAUDE.md`,
  `api/routes.py`; add a new link target there), its `desktop` filter `docs/cli.md`.
- Screenshots: `uv run scripts/screenshots.py [--out FOLDER]` writes the README's PNGs and the
  job's steps for review before a test build (`step-1-files`, `step-2-check-done`,
  `step-3-upload`, `step-4-transcription`, `step-4-running`, and the Cloud page's sections
  `cloud-history`, `cloud-others`, `cloud-machines`; `download` and `job` are the two tabs of
  step 5; `navigation` is the navigation
  alone over the seeded scenarios, several named jobs and the open one's steps, so it shows no
  path) (default `docs/images/`). It runs `apps/desktop/tests/screenshots.py` through pytest (the
  name keeps it out of the normal test run): the real window offscreen, in English, at a fixed
  size (window 1200x760; the start dialog at a fixed width, the set-up wizard at its
  size hint), painted as `run_gui` paints it (`tests/support/painting.py`: the light scheme, the
  default tint, and the app's own accent `FALLBACK_ACCENT`, since the offscreen platform has
  none), over the seeded
  backend and the fake clients of the end-to-end flow (fake media tools, moto, the fake Runpod
  API; no network) with a demo library (`tests/support/demo.py`, `demo_library.json`: sparse
  files of realistic sizes, about 7 GB in all, so the temporary folder's file system must
  support sparse files; probes of realistic lengths) and a simulated worker; the steps are
  in `tests/support/demo_tour.py`. pytest's base folder is fixed to
  `/tmp/transcribe-ui-demo` (pytest empties it first), so the paths in the pictures are the same
  on every run and name no user: the script refuses to run unless the temporary folder is `/tmp`
  on Linux. It deletes the pictures in the target folder first, so a picture the tour skipped
  fails the run instead of passing as a stale file. `QUOTED` in `screenshots.py` pairs what the
  README says about each picture (captions, the cost example) with the window's text that says
  the same: the tour fails when the README no longer contains the phrase or the window no longer
  shows the text, so a change of either side needs `QUOTED` and the other side updated. Each
  picture is taken after a fresh layout pass (a resize back and forth: a wrapped label laid out
  while its width still changed kept a height that differed between runs) and once two grabs in
  a row are equal. With seeded ids and a fixed clock, two runs on one machine give identical
  files. The PNGs are written by Qt at its highest zlib level (palette
  reduction shifted the colours, so it is not used). Regenerate them on Linux (fonts differ
  between systems) in M8.6 and in every PR that visibly changes a pictured page or dialog
  (the new job page, a job's step pages, the Cloud page's sections; the set-up wizard and the
  start dialog), and
  look at them before committing. CI's Linux desktop leg runs the script into
  `$RUNNER_TEMP` and checks only that it succeeds: no pixel comparison, since offscreen fonts
  differ between machines.

## Commits and branches

- Conventional Commits, enforced by gitlint (`.gitlint`, `contrib-title-conventional-commits`)
  in CI on PR commits, intermediate commits included; titles at most 72 characters, body lines
  at most 80 (wrap at 72). No co-author or attribution trailers, no "Generated with" line in
  PR descriptions. A pushed commit that fails gitlint cannot be fixed by force push: recreate
  the branch under a new name. So run `uv run gitlint --commits origin/main..HEAD` before every
  push.
- `main` is protected: PR required, signed commits required, no force push, required status
  checks (added once `ci.yml` exists). Work happens on branches; each PR is reviewed by a
  `code-reviewer` sub-agent before merge.
- PRs are squash-merged only. PR titles stay at most 65 characters so GitHub's " (#N)"
  suffix keeps the squash title within 72. Merge with `gh pr merge <N> --squash
  --match-head-commit <reviewed sha> --delete-branch` (an unreviewed push makes the merge
  fail); the local branch then needs `git branch -D` (`-d` sees it as unmerged), and a pushed
  branch based on the merged one gets `origin/main` merged in (rebase only before a branch's
  first push; otherwise cherry-pick its commits onto a fresh branch).
- Before merging, `gh pr checks <N>` and look at every line that did not pass, not only
  `ci-ok`: `release-worker` and `release-desktop` also run on pull requests and are not
  required checks. After a merge, watch every run of `main` for the merge commit (`ci`, and
  `release-worker` or `release-desktop` when their paths match), not only one.
- A developer sub-agent, once its work is committed and its checks pass, runs gitlint on its
  commits (before every push), pushes its feature branch (never force, never `main`) and
  opens the PR (`gh pr create`; squash-merge title of at most 65 characters, Conventional
  Commits, no attribution lines), then reports the PR number and the pushed head SHA, without asking. The
  main session runs the `code-reviewer` on that head, decides on the findings and merges.
  Follow-up fixes are new commits on the same branch, pushed by the fixing sub-agent; a
  conflict is resolved by merging `origin/main`.
- `gh run watch` polls every 3 s by default: always pass `--interval 60` and keep at most
  about three watches at once. Several default-interval watches used up GitHub's REST limit
  (5000 requests an hour), after which every `gh` call failed with HTTP 403 for about 25
  minutes, and a failed watch looks like a failed run. On a 403, check `gh api rate_limit`
  (not counted against the limit) and wait for the reset instead of retrying.

## Claude Code hook

`.claude/settings.json` registers `.claude/hooks/review_gate.py` (stdlib only, run via
`uv run --no-project`):

- Baselines are kept per repository root (worktree top-level) of the hook's `cwd`, so
  moving between worktrees never compares one against another's HEAD. `UserPromptSubmit`
  stores HEAD and a content digest of every uncommitted/untracked file for the current root
  and for every root stored earlier in the session (only here are roots that no longer exist
  dropped).
- `Stop` takes the paths changed between the baseline HEAD and HEAD plus the uncommitted and
  untracked ones, and keeps those whose content differs from the baseline digest (this turn
  changed it) and from `origin/main` (a path missing both now and on `origin/main` matches
  too). So a pull, a checked-out squash-merged branch or a worktree switch adds nothing that
  is already on `origin/main`. A root without a baseline gets one and no request; known gap:
  a worktree created or entered during a turn and edited in that same turn is therefore not
  reviewed. If paths
  remain and that change-set was not reviewed yet, it returns `additionalContext` that makes
  Claude run the `code-reviewer` sub-agent (`.claude/agents/code-reviewer.md`, read-only
  tools) and address high/medium findings.
- `stop_hook_active` and the stored "reviewed" fingerprint (the counted paths and their
  digests) prevent loops. State is kept under the OS temp dir, keyed by session id, never in
  the repo. Any hook failure lets Claude stop normally (with `REVIEW_GATE_DEBUG` set it is
  raised instead). `scripts/tests/test_review_gate.py` runs the hook on temporary
  repositories with a bare origin, with `REVIEW_GATE_DEBUG` set.
- New agent definitions are loaded at session start; after editing `.claude/agents/`, restart
  the session.

## CI/CD

`ci.yml`, `release-worker.yml`, `reaper.yml` and `release-desktop.yml` exist;
`release-desktop.yml` publishes a desktop release on `main` only.

| Workflow | Trigger | Jobs |
|---|---|---|
| `ci.yml` | every pull request and push to `main` (no workflow-level path filter) | Every job has a timeout (5 to 30 minutes, a few times the longest run seen). `changes` (dorny/paths-filter; a shared-config change, `.python-version` included, selects every target; besides its member's folder, `tooling` also takes the user docs and their link targets, `.github/**`, the PyInstaller hook and the desktop durations file, which its tests read, and `desktop` `docs/cli.md`, `README.md` and `release-desktop.yml`, which the CLI reference test, the screenshot tour and the Qt-free import test read; a `jq` step turns the changed targets into matrix legs) → `lint` matrix running `scripts/check.py --only lint <target>`, one job per changed target on `ubuntu-24.04` only (no system libraries or ffmpeg; mypy covers the Windows and macOS branches with `--platform`), and `test` matrix running `scripts/check.py --only test --slowest <target>`, every target on `ubuntu-24.04` and the desktop target also on `windows-2025` as two shards, `test (desktop, windows-2025, 1/2)` and `2/2` (the matrix's `split`, passed as `--split`; see pytest-split under "Lint and typecheck"; ffmpeg for the worker and desktop legs: apt on Ubuntu, on Windows `release-desktop.yml`'s cached build, else Chocolatey; the Linux desktop and tooling legs install the libraries Qt loads offscreen: the GUI tests and the icon script's tests; the Linux desktop leg then runs `scripts/screenshots.py` into a temporary folder; each leg's 10 slowest tests go to the log and the job summary); `gitlint` on PR commits; aggregate `ci-ok` (needs `changes`, `lint`, `test` (every leg, so both Windows shards) and `gitlint`; fails unless every needed job succeeded or was skipped) = the only required check (it covers `gitlint`) |
| `release-desktop.yml` | pushes to `main` touching `apps/desktop/**` (not `apps/desktop/tests/**`, except `test_media_ffmpeg.py`, `test_batches_ffprobe.py`, `support/media.py`, `conftest.py`, `fixtures/zlib_subtitles.mkv`), `packages/contracts/**`, `packages/*/pyproject.toml`, `uv.lock`, `pyproject.toml`, `.python-version`, `scripts/build_desktop*.py`, `scripts/build_platform.py`, `scripts/build_ffmpeg*.py`, `scripts/smoke_desktop_*.py`, `scripts/release_desktop*.py` or the workflow; manual dispatch; every pull request (opened, synchronize, reopened, labeled; no paths filter, since GitHub applies one to `labeled` events too), which builds only as `scope` decides | `scope` (`build scope`, 5 minutes; skipped for a `labeled` event of any label but `release-build`): a push or dispatch builds; a pull request builds when it has the `release-build` label or when `git -c core.quotePath=false diff --name-only --no-renames HEAD^1 HEAD` of its test merge (checkout with `fetch-depth: 2`) names a packaging-relevant file: the pyproject.toml of the root, `apps/desktop` and `packages/*`, `uv.lock`, `.python-version`, the build, ffmpeg, smoke and release scripts, the workflow, `apps/desktop/packaging/**`, the package data the PyInstaller hook bundles (`state/migrations/**`, `gui/icons/**`; not the translation catalogs, which the hook takes by pattern), the code only a release build runs or the smoke test checks (`cli/main.py`, `gui/main.py`, `media/tools.py`, `constants.py`, `api/info.py`, `gui/smoke.py`, `gui/settings/restart.py`, `gui/icon.py`, `state/upgrade.py`) and the tests that run against the built ffmpeg; the decision and its reason go to the log and the job summary. Otherwise every later job is skipped (not a failure; `release-desktop` is no required check). Then the `ffmpeg` matrix (`needs: scope`, only when it builds), one leg per platform (fail-fast off, 60 minutes, checkout without persisted credentials; Windows cross-built on `ubuntu-24.04` with Ubuntu's `gcc-mingw-w64-x86-64-win32` and `nasm`, macOS on `macos-15`/`macos-15-intel` with Homebrew's `nasm` on Intel, Linux in the manylinux container as root with `nasm` from CRB and `pkgconf-pkg-config`, run by the image's CPython 3.13 without writing bytecode, the files handed back to the runner's user): `build_ffmpeg.py pins` (the cache key, the build image and the packages to install, all pinned in `build_ffmpeg_pins.py`), `actions/cache/restore` with `lookup-only` (`enableCrossOsArchive` for Windows), and only on a miss `build_ffmpeg.py build` (into `build/ffmpeg/dist`), `build_ffmpeg.py verify` (not for Windows, whose programs cannot run on the Linux runner that cross-builds them) and `actions/cache/save`. Then the `build` matrix (`needs: ffmpeg`, `if: ${{ !cancelled() && needs.ffmpeg.result != 'skipped' }}`: it also runs when an ffmpeg leg did not succeed, such as a macOS leg that got no runner; each leg restores its own platform's entry with `fail-on-cache-miss`, so a platform without a cached build fails only its own leg; nothing runs in a cancelled run or when `scope` decided not to build), one leg per platform (fail-fast off, 75 minutes, `contents: read`): Windows x64 (`windows-2025`), macOS arm64 (`macos-15`), macOS x86_64 (`macos-15-intel`), Linux x64 (`ubuntu-24.04`, the build inside `quay.io/pypa/manylinux_2_34_x86_64` pinned by digest in `build_ffmpeg_pins.py` and read through `build_ffmpeg.py pins`, run as the runner's user with the runner's uv binary and cache). `UV_PYTHON_PREFERENCE=only-managed` for every leg and the container, so only uv's own CPython builds (a Homebrew Python built for a newer macOS, or the manylinux image's static ones, would be found otherwise); checkout without persisted credentials, actions pinned by SHA. Each leg: the ffmpeg entry restored (`fail-on-cache-miss`), `build_ffmpeg.py verify --first-on-path` (`-buildconf`, `-L`, the built programs first on `PATH`), `test_media_ffmpeg.py` and `test_batches_ffprobe.py` with the built programs first on `PATH` in a second environment with the dev group (`UV_PROJECT_ENVIRONMENT` in the runner's temp folder, `-p no:pytest-qt`), `build_desktop.py stamp` (version and tag from the commit), the build environment (`uv sync --locked --no-dev --no-editable --package transcribe-ui --group packaging`), `build_desktop.py build --ffmpeg-dir build/ffmpeg/dist` (both files into `dist/`, each bundling ffmpeg and ffprobe, the macOS GUI as `Transcribe-UI.app` packed into `transcribe-ui-macos-<arch>-gui.dmg` with `hdiutil`; it prints the build interpreter, and on macOS checks the floor of 14, a regression guard rather than a support claim (for the app every Mach-O file inside it, and its written `Info.plist`): a wheel's binaries by the wheel's `macosx` tag (from its `WHEEL` file, the binary found through the wheels' `RECORD` files), every other binary (the bundled ffmpeg and ffprobe among them) and the built executable itself (the bootloader) by its `minos` from `otool -arch all -l`; one line per wheel shows its tags and highest `minos`), on Linux the libraries of `apps/desktop/packaging/linux-packages.txt` plus Xvfb, `smoke_desktop_build.py` (the checks of architecture §8; on Linux also `linux-floor` in `ubuntu:22.04` pinned by digest, on macOS also `gui-signature`, on Windows also `exe-long-paths`; a summary with sizes and the CLI's cold start in the job summary), then the two files with `actions/upload-artifact` `archive: false`, the leg's last steps, so a leg's files exist only when every check of the leg passed (`test_workflows.py` checks it; one day, since the repository is private and the Free plan has 0.5 GB of Actions storage; the macOS legs' GUI file is the `.dmg`, matrix key `gui-suffix`; on macOS the smoke test attaches it read-only and runs the app inside it). uv pinned (`UV_VERSION`, the version `reaper.yml` pins; Dependabot does not bump it) and its cache through `setup-uv` per OS. Then `release-check` (`needs: build`, `if: ${{ !cancelled() && needs.build.result != 'skipped' }}`: every run that builds, once every build leg has ended, also when some failed or got no runner; `contents: read`, 30 minutes): the legs' files with `actions/download-artifact` (`pattern: transcribe-ui-*`, `merge-multiple`), `release_desktop.py publish --dry-run` (the exact file set, which is the gate: both files of Windows and of Linux, both or neither of each macOS platform (architect, 2026-11-30: "macOS: partial release"), the FFmpeg source tarball from the pin's first URL checked against its SHA-256, the release notes into the job summary, and a read of what `publish` would do, retried like a publication's). Then `publish` (`needs: release-check`, which must have succeeded (checked explicitly in its `if`, since `release-check` also runs after failed legs), not in a cancelled run; only a push to `main` or a dispatch on `main`; `environment: desktop-release`, the only job with `contents: write`, 75 minutes): the same download and `release_desktop.py publish`, which makes the GitHub Release (below, "Desktop release") |
| `release-worker.yml` | pull requests and pushes to `main` touching `apps/worker/**`, `packages/contracts/**`, `uv.lock`, `pyproject.toml`, `.python-version`, `.dockerignore`, `scripts/smoke_worker_*.py`, `scripts/smoke_fixtures.py` or the workflow, except changes only under `apps/worker/tests/` or `packages/contracts/tests/` (negated patterns after the ones they narrow; `.dockerignore` keeps tests out of the image and `ci.yml` runs them; `scripts/tests/test_workflows.py` checks the negations, that `.dockerignore` keeps those folders out of the image and that no `ci.yml` filter negates anything); manual dispatch | `build`: free runner disk, `docker buildx build -f apps/worker/Dockerfile`, `scripts/smoke_worker_image.py` (moto S3 in Docker, fake Runpod API on localhost, the image run as a pod with `TRANSCRIBE_ENGINE=fake`: the run's claim names the pod, result, `_done.json`, finished status, pod deleted, exit 0; then, inside the image, the CUDA libraries load and, with `--network none` and `HF_HUB_OFFLINE=1`, the GPU stack imports, the Whisper model resolves with `local_files_only` as the engine loads it, the baked aligners of the default languages load, WhisperX's Silero VAD is built from the baked copy and run on silence, the Whisper and Hugging Face aligner repositories are cached and none holds its weights twice), then the zstd conversion the publish does (`skopeo copy --format oci --dest-compress-format zstd` from the Docker daemon into a local OCI layout, every layer checked to be zstd and the layer DiffIDs and run settings (entrypoint, command, environment, user, working folder, labels) to be the smoke-tested image's; skopeo runs from `quay.io/skopeo/stable` pinned by digest with the Docker socket mounted, because the runner's skopeo 1.13 uses a Docker API version Docker 25+ refuses). On `main` only: the image is saved (`docker save` + zstd) as a one-day artifact (the Free plan has only 0.5 GB of Actions storage for a private repository), and a separate `push` job in `environment: dockerhub` loads it, pushes it with zstd layers to `markfazekasgh/transcribe-ui-worker:sha-<short>` with the same skopeo (not `docker push`, which pushes gzip; the Docker Hub login is mounted read-only into the skopeo container), reads that tag back (every layer zstd, the smoke-tested image's layer DiffIDs and run settings) before it copies the manifest to `schema-<major>`, `schema-<major>-claim` (the claiming image a desktop from A3b on pins) and `latest`, then reads all four back (same checks, one digest). The job holding the token never runs the image. Checkout pinned by SHA, without persisted credentials. Not part of the required check (`ci-ok`): a failing image build shows on the pull request but does not block its merge, so check it before merging a worker change. |
| `reaper.yml` | schedule (`*/15 * * * *`); manual dispatch with a `dry-run` input | `reap` in `environment: runpod-reaper`: without the secret only a `::warning::` and success; otherwise uv pinned to 0.11.8, `uv sync --locked --no-dev --package transcribe-worker` (no `engine` extra, no uv cache) and `transcribe-worker-reaper [--dry-run]`; concurrency groups `reaper-live` / `reaper-dry` (never cancelled; a dry run cannot replace a pending live pass), 15-minute timeout; checkout pinned by SHA |

Nothing is published from a pull request (`release-worker.yml` only builds and smoke-tests
there). Concurrency groups cancel superseded pull request runs; a running workflow on `main` is not
cancelled. In `ci.yml` every push to `main` has a group of its own (its run id), so none waits or
is replaced: paths-filter compares only a push's own commits, so a replaced push's changes would
never be tested. In the release workflows a newer push to `main` can still replace a run that is
only queued; nothing is lost, since every run builds the whole commit, which contains the older
one.

Pull requests from forks also run `release-desktop` when they change packaging-relevant files,
with a read-only token and no environment secrets; that costs only runner minutes (macOS
included).

There is no macOS test leg (architect, 2026-11-29): the macOS code paths are
type-checked with `mypy --platform darwin`, and `release-desktop.yml` builds and smoke-tests both
macOS builds.

Dependabot (`.github/dependabot.yml`, architect, 2026-11-29) opens one grouped pull request a
month for the GitHub Actions (`ci:` titles), offering only releases at least 14 days old
(`cooldown`). It keeps the SHA pins and updates the version
comments; `scripts/tests/test_workflows.py` fails on an action not pinned that way. `.gitlint`
exempts Dependabot's commits (author `dependabot[bot]`) from the title length (a single update's
title, "ci: bump <action> from <x> to <y> in the actions group", can pass 72 characters; the squash
subject is shortened at merge time) and from the body rules quoted release notes break (line
length, trailing whitespace, tabs); the conventional-commit title rule still applies. uv's own
version (`UV_VERSION` in `ci.yml`, `release-desktop.yml` and `release-worker.yml`, `version:` in
`reaper.yml`; `test_workflows.py` checks they agree) is not an action input Dependabot knows; bump
it by hand in all four.

A pull request builds the desktop release only when it changes packaging-relevant files
(`release-desktop.yml` `scope`); to build any pull request anyway, add the `release-build` label
(`gh pr edit <number> --add-label release-build`): the `labeled` event starts the build, and every
later push to the pull request builds until the label is removed. The label must exist in the
repository (`gh label create release-build --description "Build the desktop release on this pull
request"`). A `labeled` event of another label starts no job and has a concurrency group of its
own, so it never cancels the pull request's running build.

The scope's list names files, not imports: a pull request that adds an import PyInstaller may not
find or bundle on its own (a new Qt module, a new third-party package, a module loaded by name
through `importlib` or a plugin mechanism) should get the `release-build` label, since otherwise
only the next `main` run would build it. `scripts/tests/test_release_desktop_scope.py` runs
`scope`'s `relevant` and its whole `decide` step with bash over a table of paths (every data
pattern of the PyInstaller hook, every script in `scripts/`, plus paths that must not build) and
checks that the push `paths:` list builds every path a pull request builds; a new hook data
pattern or script fails it until the table classifies it. `ci.yml`'s `tooling` filter lists the
workflows and the hook, so a change to either runs it. Since the list cannot see imports, a
change it misses is built first by `main`'s run after the merge: check that run (as every
post-merge run) and fix a broken release build at once.

Deployment credentials live in GitHub environments whose deployment branch policy allows only
`main`, so jobs on other branches (even with an edited workflow) never receive them:

| Environment | Variables | Secrets | Used by |
|---|---|---|---|
| `dockerhub` | `DOCKERHUB_USERNAME` | `DOCKERHUB_TOKEN` (Docker Hub personal access token, Read & Write) | `release-worker.yml` push job |
| `runpod-reaper` | | `RUNPOD_REAPER_API_KEY` (Runpod key, scope Pods read+write only) | `reaper.yml` |
| `desktop-release` | | none (only the workflow token, with `contents: write`) | `release-desktop.yml` publish job |

`desktop-release` holds no secret: it keeps the unedited workflow from publishing outside `main`
(a dispatch on another branch). It does not stop a workflow edited on a branch, which could ask
for `contents: write` in a job without the environment; the real guards there are that only
trusted people push branches to this repository and that pull requests from forks get a
read-only token. It is created (the architect's repository settings) like the others:

```
gh api -X PUT repos/MarkFazekas/Transcribe-UI/environments/desktop-release --input - <<< '{"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}'
gh api -X POST repos/MarkFazekas/Transcribe-UI/environments/desktop-release/deployment-branch-policies -f name=main -f type=branch
```

Set them from the repo root with `gh variable set NAME --env <env> --body <value>` and
`gh secret set NAME --env <env>` (prompts for the value, so it never lands in shell history;
run it in a separate terminal: the Claude Code `!` prefix cannot answer the prompt and stores
an empty secret).

PyInstaller notes (`scripts/build_desktop.py`, `apps/desktop/packaging/`):

- Options for both executables: `--onefile --noupx --clean`, `--copy-metadata transcribe-ui`,
  `--copy-metadata keyring` and `--collect-submodules keyring.backends`, the stamp as
  `--add-data <work>/version.txt:transcribe_ui`, the project hooks with
  `--additional-hooks-dir`, ffmpeg and ffprobe of `--ffmpeg-dir` with `--add-binary <file>:.`
  (the archive's root, where `media/tools.py` `bundle_dir` looks). The CLI excludes `PySide6`, `shiboken6` and `transcribe_ui.gui`;
  the GUI excludes `PySide6.QtTest` and is `--windowed` on Windows (with a generated
  `--version-file`: product name, file description, numeric file version, the stamp as product
  version, original file name). Both Windows executables get the app icon
  (`--icon apps/desktop/packaging/icon/transcribe-ui.ico`); the macOS `.app` takes
  `transcribe-ui.icns` (`build_desktop_app.py` `APP_ICON`); the Linux and macOS one-file
  binaries carry none. PyInstaller writes its spec into the work folder (`build/desktop/`).
- The macOS GUI (A23) is the exception to `--onefile`: `--onedir --windowed --name
  Transcribe-UI` into `<work>/gui/app/`, giving `Transcribe-UI.app` (ad hoc signed by
  PyInstaller, which only warns when the deep signature fails unless
  `PYINSTALLER_STRICT_BUNDLE_CODESIGN_ERROR=1`; the build sets it and
  `PYINSTALLER_VERIFY_BUNDLE_SIGNATURE=1`; `--icon` with the app icon's `.icns`, `APP_ICON` in
  `scripts/build_desktop_app.py`). The
  `Info.plist` entries PyInstaller's command line cannot set go through a plist file named by
  `TRANSCRIBE_UI_INFO_PLIST`: `packaging/pyinstaller_main.py` passes them to the spec's
  `BUNDLE` as `info_plist`, and the build compares the written `Info.plist` with them. The
  build then moves the app into `<work>/gui/image/` next to an `Applications` link and packs
  that folder (`hdiutil create -fs HFS+ -format ULFO`, 600 s per try, three tries; between
  tries `hdiutil info -plist`, compared with its listing from before the try, finds a device
  the failed try attached, the image itself or a volume named `Transcribe-UI`, and `hdiutil
  detach -force` detaches it, best effort; an image attached before the try is never touched;
  the build log gives each try's duration) into `dist/`.
  The floor check of the app reads `BUNDLE-00.toc`, the one-file builds' `PKG-00.toc`.
- Third-party notices (`build_desktop_notices*.py`, `build_desktop_facts.py`,
  `build_desktop_distributions.py`, `build_desktop_interpreter.py`, `build_desktop_licences.py`,
  `build_desktop_packages.py`): `build_desktop.py` writes a
  configuration (`<work>/notices.json`) and names it in `TRANSCRIBE_UI_NOTICES_CONFIG`;
  `packaging/pyinstaller_main.py` then replaces PyInstaller's `Analysis` with a subclass that,
  once the analysis is done, attributes every collected file (its scripts, modules, binaries
  and data) and bundles `transcribe_ui/THIRD_PARTY_NOTICES.txt`. The build prints the
  interpreter's built-in modules before PyInstaller runs, so a failing leg still shows them.
  - A collected binary must come from the build environment, the interpreter, the ffmpeg
    build, the app's own folders or the OS's library folders (Linux `/lib`, `/lib64`,
    `/usr/lib`, `/usr/lib64`; Windows `%SystemRoot%\System32`); one from anywhere else (a tool
    folder on `PATH`, such as Git for Windows' OpenSSL or a JDK's Universal C Runtime) fails
    the build. On Windows `build_desktop.py` runs PyInstaller with only the build
    environment's, the interpreter's (and its `DLLs`) and the OS's folders on `PATH`
    (`build_desktop_facts.windows_build_path`), since PyInstaller resolves the DLLs a binary
    imports through `PATH`. PyInstaller 6 always collects the Universal C Runtime
    (`ucrtbase.dll`, `api-ms-win-core-*`, `api-ms-win-crt-*`) and the VC++ runtime DLLs it
    finds (its `_win_includes` list, even from `System32`; Windows prefers its own copy at run
    time anyway), so with that `PATH` they come from `System32` and get the Microsoft runtime
    entry.
  - Attribution, in order: the ffmpeg build (FFmpeg and its zlib, from `ffmpeg-build.json`:
    version, `urls[0]`, SHA-256, `served_from`, configure line, the licence files the build
    copied; the FFmpeg entry also says that the exact tarball is an asset of the release, M8.5);
    Microsoft's runtime DLLs by name; the libraries the Qt wheels vendor besides Qt, by name
    (ICU on Linux, Mesa's llvmpipe `opengl32sw.dll` on Windows, with committed texts); an
    installed distribution by its `RECORD` (name, version, `License-Expression`, else a one-line
    `License` that is not `UNKNOWN`, else the licence classifiers; the `License-File` texts, and
    each declared one that is missing is a problem; overrides for PySide6/Shiboken6, which ship
    no licence file: Qt's notice, the LGPL-3.0 and GPL-3.0, and the attributions of the
    third-party code inside Qt); the interpreter (Python's `LICENSE.txt` plus the licences of
    the software CPython incorporates, from the 3.13 documentation with HACL* added, and the
    libraries python-build-standalone links in: by built-in module of libpython, by extension
    module and by DLL name, versions where the interpreter reports them); the app's own build
    files; and on Linux the OS package of a library from the build system.
  - The build fails, naming each: a built-in or extension module of the interpreter that is
    neither CPython's own (`CPYTHON_MODULES`) nor in the library table (it may carry Tcl/Tk or
    gdbm); a DLL of the interpreter not in the table; a binary of the Qt wheels that is neither
    Qt's own (Qt libraries, the bindings, Shiboken, any plugin) nor a listed vendored library;
    Qt wheels of another Qt minor version than `qt-third-party.txt` was made from; a Qt-vendored
    ICU of another major than `icu.txt` (ICU 73); an entry without a licence expression or text;
    an unreadable licence file. A library counts as vendored only when it is a file of a Qt
    wheel; the same library from the OS keeps its OS package's entry.
  - Licence policy (`build_desktop_policy.py`): an entry fails the build unless at least one
    alternative of its expression contains no GPL or AGPL licence, or its name is in
    `POLICY_EXEMPTIONS` (PyInstaller's bootloader exception and the GCC runtime library
    exception; the one table of exemptions). The expression is parsed: parentheses group, AND
    (and a bare comma) binds tighter than OR, Debian's ", and" / ", or" bind loosest (DEP-5: "A,
    and B or C" is "A and (B or C)"), WITH stays with its licence, "or later" and its variants
    ("or any later version", "or higher", "or greater", "or above", ...) belong to the licence
    name, and so does a version after a comma ("Apache License, Version 2.0"); the GPL is
    recognised by abbreviation (`GPL`, `AGPL`, never `LGPL`) and by its spelled-out name (also
    "GNU Public License"; but not the Lesser or Library General Public License); an alternative
    that names no free licence is never GPL-free (a bare version, as in "GPL v2 or v3" or "GPL
    v2 or version 3 of the License"; a commercial or proprietary licence); an expression that
    cannot be parsed passes only without any GPL, commercial or proprietary name. Several licence classifiers of a distribution are taken
    as all applying (AND; a bare "OSI Approved" names none), so a dual licence needs a
    `LICENCE_OVERRIDES` entry (python-dateutil: Apache-2.0 AND BSD-3-Clause). A
    Debian package whose copyright file states its licence only in free form fails unless
    `PACKAGE_LICENCES` names it; many Ubuntu packages of the GUI's libraries (cairo,
    fontconfig, krb5, libx11, libxcb, ...) are such, so a local GUI build on Debian or Ubuntu
    fails there until they are added (the CLI builds; the release builds on AlmaLinux).
  - OS packages: rpm in the manylinux container (version, `%{LICENSE}`, the `rpm -qL` files,
    else the licence-like `rpm -qd` documentation files that exist, else the `%license` files of
    an installed package built from the same source RPM (`%{SOURCERPM}`), the entry naming
    that package. The build step first reinstalls,
    as root, the packages of the image's shared libraries without `tsflags=nodocs`, so those
    files are on disk; it takes them from the regular repositories (CRB enabled) and the vault
    repositories of the image's own AlmaLinux release (the `--repofrompath` options that
    `scripts/build_desktop_almalinux.py dnf-vault` prints from `/etc/os-release`, checked with
    AlmaLinux's signing key and skipped while the vault has no folder for that release yet), so
    the reinstall still finds the installed versions after AlmaLinux has moved to its next
    minor release (a reinstall takes only the exact installed version); a failed reinstall only
    warns. Each entry names the source RPM with its AlmaLinux
    vault URL (the repository from `dnf repoquery` where it answers, a regular or a vault one,
    else the vault folders it is in). dpkg on a local Debian/Ubuntu build: the
    `Files: *` licence of the copyright file, the source package. A package that installs no
    licence file gets its committed upstream licence
    (`apps/desktop/packaging/licences/packages/<package>.txt`: libX11, libX11-xcb, libXau,
    libXext, libxcb, pcre2, lz4-libs, each of the upstream version `PACKAGE_TEXT_VERSIONS`
    records; a package of another version fails the build; libX11's COPYING is only a
    documentation file of libX11-common, which owns no library and is not reinstalled), else the committed standard texts
    of its licences when all are GPL-family texts without a project's notice (`licences/spdx/`:
    GPL-2.0, LGPL-2.1),
    said so in the entry; an MIT, BSD or zlib package without either fails the build, naming
    it, since its notice names its project. `PACKAGE_LICENCES` corrects a library package
    whose licence field is its source package's (rpm: lz4-libs, keyutils-libs, dbus-libs,
    libzstd; Debian: libblkid1, libmount1, libkeyutils1, libcom-err2, libuuid1, liblz4-1), and
    the entry says so. A failed package query's exit status and error output are part of the
    problem.
  - The committed texts are in `apps/desktop/packaging/licences/`. `qt-third-party.txt` is made
    by `scripts/build_qt_attributions.py <version> <qtbase> <qtsvg> <qtimageformats>` from the
    `qt_attribution.json` files of Qt's unpacked source packages (build-system, test, Android,
    WebAssembly and SQL components left out); run it again on a Qt minor upgrade and change
    `QT_ATTRIBUTIONS_VERSION`. A repeated licence text is printed once and referred to.
  - The GUI leaves out Qt Network (`--exclude-module PySide6.QtNetwork`): the app makes no
    connection through Qt, and its TLS plugins' OpenSSL backend made PyInstaller bundle
    whatever libssl the build machine had (on Windows Git for Windows' copy from `PATH`).
    `gui-bundle` fails on Qt Network's bindings or a TLS plugin (Qt's own Network library may stay:
  the VNC and TUIO platform plugins link it).
- The app icon: `apps/desktop/packaging/icon/transcribe-ui.svg` is the source (Q36);
  `uv run scripts/build_icon.py` renders it with Qt (`QSvgRenderer`) into the window icon's PNGs
  (`transcribe_ui/gui/icons/`, GUI package data, which only the GUI bundles) and writes the
  `.ico` and `.icns` (PNG entries; the `.icns` without the small `icp4`/`icp5` types) next to
  the SVG; `--check` exits 1 naming each committed file that differs from a fresh render (the
  images compared by their decoded pixels, at most 2 of 255 per channel apart, so a Qt upgrade
  that re-encodes the same pixels passes). Regenerate and commit them with every SVG change.
- `hook-transcribe_ui.py` collects every submodule of `transcribe_ui` (the GUI entry imports
  `gui.app` through `importlib`; the Alembic environment and revisions are analysed for their
  imports), leaving `transcribe_ui.gui` out of the CLI (`TRANSCRIBE_UI_BUNDLE_VARIANT`, set by
  the build script), and the data: `locale/**/*.mo` and `state/migrations` with its `.py` files.
- PyInstaller has no command-line option to leave out a shared library its analysis finds;
  `packaging/pyinstaller_main.py` (the build runs PyInstaller through it) adds `libstdc++` and
  `libgcc_s` to its exclude list on Linux, so the host's newer copies (which Mesa's LLVM needs)
  are never shadowed. `cli-bundle`/`gui-bundle` fail if one is bundled.
- `packaging/entry_gui.py` imports the app inside its guard and catches an exception that
  escapes the GUI (a failing import included): it prints it to stderr where there is one, logs
  it to the GUI log when the app's logging can still be imported, and exits 1: the windowed Windows bootloader would
  otherwise show a modal traceback dialog, and a smoke run would wait for its timeout.
- The smoke mode of the GUI (architecture §3.1) also fails on any record at ERROR or above in
  the app's loggers while it watches (an exception escaping a Qt slot, a critical message of Qt),
  and in a frozen build when the bundled ffmpeg or ffprobe does not answer `-version` from the
  bundle (`bundled_tool_problems`; no `PATH` fallback). So `gui-offscreen` and `gui-native`
  also prove that the GUI finds and runs its bundled tools (in the macOS `.app` from
  `Contents/Frameworks`), which `cli-probe` proves only for the one-file CLI.
- Linux build tools: PyInstaller runs `ldd`, `objdump` and `objcopy` (the manylinux image has
  them). Libraries the build container lacks (the X11/xcb, Wayland, GL and font stack) are not
  bundled; `linux-packages.txt` lists them for the host.
- Build locally (Linux, macOS or Windows; from the repo root, with
  `UV_PYTHON_PREFERENCE=only-managed` exported as in CI, else a pyenv or system Python may be
  used): first ffmpeg, once per platform, with
  `uv run --no-project scripts/build_ffmpeg.py build` (into `build/ffmpeg/dist`, which
  `build_desktop.py build` bundles by default; Linux needs a C compiler, `make`, `nasm` and
  `pkg-config`, macOS the Xcode command line tools (and `nasm` on Intel); on Windows
  cross-build it on Linux with `--platform windows-x64`), then
  `UV_PROJECT_ENVIRONMENT=<folder> uv sync --locked --no-dev --no-editable --package transcribe-ui --group packaging --reinstall-package transcribe-ui`
  (the reinstall picks up source changes: uv rebuilds a non-editable local package only when
  its `pyproject.toml` changes), then with the same variable
  `uv run --no-sync python scripts/build_desktop.py build --version "$(uv run --no-project scripts/build_desktop.py stamp | sed -n 's/^version=//p')"`
  and `uv run --no-sync python scripts/smoke_desktop_build.py dist/<cli> dist/<gui> --version <same> --skip linux-floor`
  (`--skip gui-native` without Xvfb; on macOS `<gui>` is the `.dmg`, which the smoke test
  attaches and detaches itself). The build needs the stamped version: the macOS app's
  `CFBundleVersion` is its date.

ffmpeg build notes (`scripts/build_ffmpeg.py`, `build_ffmpeg_pins.py`, `build_ffmpeg_fetch.py`,
`build_ffmpeg_steps.py`, `build_ffmpeg_checks.py`, and `build_platform.py`, which
`build_desktop.py` shares; standard library only, since the Linux build runs them with the
manylinux image's bare CPython):

- `build_ffmpeg_pins.py` holds the pinned FFmpeg and zlib sources (version, URL, SHA-256, the
  signing key's fingerprint, the licence file) and each platform's configure line; the notices
  (M8.3) and the release notes (M8.5) read them from there (`build_info`) or from
  `build_ffmpeg.py configuration` (JSON for all four platforms). A build also writes
  `ffmpeg-build.json` (the same description plus each source's `served_from`, the URL it was
  downloaded from) and the licence texts (`licences/`) next to the programs.
- A version bump: download the new tarball and its `.asc`, check the signature with the key
  of the pinned fingerprint, and change the version, URLs and SHA-256 together (plus
  `research/desktop-release.md`). The cache key hashes every `scripts/build_ffmpeg*.py` and
  `scripts/build_platform.py`, `build_ffmpeg_pins.py` among them with the inputs the workflow
  reads through `build_ffmpeg.py pins` (`CACHE_SALT`, the manylinux image,
  `BUILD_PACKAGES`), so any change there rebuilds all four platforms on the next run. The
  workflow's own commands are not hashed: a change to the `ffmpeg` job's install or build
  commands (the `apt`, `brew` or `dnf` flags, the docker `--env` list) needs a `CACHE_SALT`
  bump. Neither are the runners' own
  compilers and SDKs: a cached binary may predate the runner's current compiler, and bumping a
  pin or `CACHE_SALT` forces a rebuild.
- `build` runs only where it can (the Windows build on Linux, every other platform on itself)
  and refuses an `--out` folder that holds files but no `ffmpeg-build.json`, since it replaces
  that folder. It downloads each source from its pinned URLs in order (zlib: the GitHub release
  asset, then zlib.net, which served GitHub's runners other bytes) with `curl`: HTTPS only,
  also after redirects; at most 30 s to connect and 300 s per attempt, three retries within
  300 s, and a transfer under 1 KB/s for 60 s given up, so one stalled URL costs at most about
  ten minutes and the fallback still runs within the job's hour. A download that curl fails,
  that cannot be read or whose SHA-256 differs is deleted and the next URL tried; only when
  every URL failed does the build fail, naming each URL with the hash, size and first bytes it
  served or why it failed (curl also logs each download's HTTP status, content type and size).
  A verified tarball already in `build/ffmpeg/work/downloads` is reused, with the URL recorded
  next to it when that record names one of the pin's URLs (a record that cannot be read or
  names another URL leaves `served_from` unknown); one with another SHA-256 is downloaded
  afresh, its old record deleted first. It builds out of
  tree in `build/ffmpeg/work`, and points `PKG_CONFIG_LIBDIR` at the static zlib (an empty
  folder on macOS), so no library of the build machine is picked up. It fails on any configure
  result or linked library outside the allow-list; a check program that runs longer than 60 s
  is a failure, not a hang.

Desktop release (`scripts/release_desktop.py`, `release_desktop_notes.py`,
`release_desktop_classes.py`, `release_desktop_decide.py` (the decisions), `release_desktop_github.py` (the rounds),
`release_desktop_gh.py`; standard library only, run with `uv run --no-project`):

- Both commands release the checked-out commit: the version
  `<base>+<YYYYMMDD>.<HHMMSS>.<short sha>` and the tag `desktop-<YYYYMMDD>-<HHMMSS>-<short sha>`
  (`build_desktop.py stamp`; the committer time in UTC, so GitHub, which lists one day's releases
  by tag, shows them in time order; seconds, because two merges can land in one minute), the
  title `Transcribe-UI <version>`. They check that `--assets` holds exactly the files of a release,
  each a non-empty regular file: both files of Windows and of Linux, and both or neither of each
  macOS platform (a macOS leg may get no runner or fail; architect, 2026-11-30: "macOS:
  partial release"; the log then has a `::warning::` naming the missing platforms, "their
  builds did not finish or failed": a real macOS regression looks the same as a leg without
  a runner, so check the run's macOS legs), download the pinned FFmpeg source tarball from its
  first URL (`urls[0]`, A25) into `build/release/source` and check its SHA-256, and render the notes
  (`apps/desktop/packaging/release-notes.md`, `string.Template` placeholders; a missing value
  fails) into `build/release/notes.md`: the platforms the release lacks (a list under the
  downloads' introduction, "their builds did not finish or failed", that points to the
  releases page, where earlier releases have them; nothing for a full release), the files with their SHA-256, the minimum OS versions,
  the first start per OS, the Linux libraries of `apps/desktop/packaging/linux-packages.txt` (the
  list `linux-floor` installs), the known limits, the licence summary and why the FFmpeg
  tarball is attached, with the configure line of each platform the release has and the zlib
  source (`build_ffmpeg_pins.py`). `check` stops there (renders the notes locally, for example over
  dummy files); `publish --dry-run` also reads GitHub and says what it would do (a failed read
  is retried like a publication's). A preparation error (a missing file, git, the manifest, the
  template) is one message, not a traceback.
- `publish` uploads the files (nine for a full release: the eight and the tarball) with
  `gh release create --target <commit> --notes-file ... --latest` (a normal release, marked as
  the latest, so the README's `/releases/latest/download/` links of Windows and Linux serve it;
  the macOS rows point to the releases page, since the latest release may lack them). It
  converges on a re-run: each round reads the releases with the tag (drafts included) and the
  tag. A published release on a tag of the commit with every Windows, Linux and source file,
  nothing else but macOS files, all uploaded, where GitHub's SHA-256 of every file equals the
  one the notes' table states, ends the job unchanged (drafts with the tag are deleted). That
  holds also when it lacks files this run built (a re-run whose macOS leg now finished): a
  published release is never changed, the log gets a `::warning::` "This run built <files>;
  the published release is left unchanged", and the next commit's release is complete.
  Re-running only the failed jobs reuses the earlier legs' artifacts, so it works within 1 day;
  later, re-run the whole workflow on the same commit (a published release then stays
  unchanged, with a warning). No
  published release means every draft with the tag is deleted and the release created (a tag
  of the commit left without a release is reused). A published release without a Windows,
  Linux or source file, with another file, an unfinished upload, a SHA-256 that differs from
  the notes, notes that give a file's SHA-256 twice or not at all (only the downloads table counts, read line by line, so CRLF line ends
  from GitHub's web editor do not matter), or a tag on another commit, fails the job without a
  change, whichever run published it. A failed round (a GitHub error, a create that failed or
  ran past 10 minutes and was killed, or an uploaded file GitHub gives no SHA-256 of yet) is
  followed by a pause (10, 30, 60 s) and a new round that starts from what GitHub shows, so a
  create that succeeded but reported a failure is not repeated; three creates at most, and the
  job fails with the last round's error when that round fails too. A
  release an earlier run published keeps that run's files (a re-run builds new bytes), and the
  log says which of this run's files differ. Each `gh api` call may take 60 s: the worst case
  is about 40 minutes plus 60 s per draft deleted, inside the job's 75.
- The notes' golden file is `scripts/tests/golden/release-notes.md` (fake pins, so a version bump
  does not change it); regenerate it with `UPDATE_SNAPSHOTS=1`.

PyInstaller 6.10 or later:
the GUI's restart after a language change (architecture §3.1 "Settings") starts the one-file
executable again with `PYINSTALLER_RESET_ENVIRONMENT=1`, which earlier versions ignore (the
new process would reuse the unpacked files the exiting one removes). The macOS app runs the
main executable inside the bundle again (`sys.executable`), with the same variable, which
changes nothing for a onedir build; it does not go through `open`, so the new process keeps
the environment (credentials from environment variables, a test's state folders).

M8 manual acceptance (A24, architect): the architect runs the checklist of `plans/m8.md` §1
"Manual acceptance" on Windows only, after M8.6, with the files of the latest release
(downloaded through a browser from the releases page), and M8 is marked built after it.
Part of it: change the language in Settings, choose Restart now, and the new window opens in the new language and
comes to the foreground (Windows may only flash it in the task bar, since the starting process
has exited). Linux is not tested by hand (no VM installed), and macOS is not tested by hand; the
release notes' known limits say so. What CI cannot click there and stays untested:

- Linux: the double-click start, the desktop keyring, the language restart in front;
- macOS: the language restart from `/Applications` and from a translocated copy (the app
  opened from the quarantined download or image without moving it, so macOS runs it from a
  random read-only path), the new window coming to the front, "Open Anyway" in System Settings
  for the quarantined download, and keychain prompts after an update (an ad hoc signed build
  has a new code hash, so the keychain may ask again for access to the stored credentials).
