# Architecture

Status: **approved design**. Requirements and human decisions: `docs/human/requirements.md`.
Open questions: `questions-for-architect.md`, `questions-for-product.md` (open items here say
so). Research behind the decisions: `docs/ai/research/`.

## 1. System overview

```
 Desktop app (Windows / macOS / Linux, GUI + CLI executables)        Cloudflare R2 (S3 API)
 ┌──────────────────────────────────────────────┐            ┌──────────────────────────┐
 │ Frontends: GUI (PySide6) │ CLI (JSON) │ MCP* │            │ batch_metadata/<id>.json │
 │        ── Pydantic requests / responses ──   │  upload    │ <batch_id>/audio/...     │
 │ Backend: scan · filter · batches · ffmpeg ·  ├──────────► │ <batch_id>/results/...   │
 │          R2 · Runpod · placement · creds     │ ◄──────────┤ <batch_id>/_done.json    │
 │ Local state: SQLite in user data dir         │  download  └────────────▲─────────────┘
 └──────────────┬───────────────────────────────┘                         │ stream in/out
                │ REST v2: create pod (queue = deploy when available)     │
                ▼                                                         │
 Runpod pod (1 of 7 GPU types, Docker Hub image) ─────────────────────────┘
   supervisor (PID 1) ─► worker process: discover ready batches → transcribe → upload
   watchdog + always-terminate; backup copy of results on the Global Volume
 * MCP: out of scope unless the architect asks; the boundary is designed for it.
```

## 2. Repository layout (uv workspace)

```
pyproject.toml            workspace root: dev tools, ruff/mypy/pytest config (no runtime code)
.flake8, whitelist.txt    flake8 + plugins config, spellcheck whitelist
packages/contracts/       transcribe_contracts: models shared by desktop and worker
apps/desktop/             transcribe_ui: backend + frontends; packaging/: PyInstaller hooks,
                          entry scripts and runner, the Linux system library list, the app
                          icon (icon/) and the licence texts of the notices (licences/)
apps/worker/              transcribe_worker: Runpod worker, Dockerfile; also the pod reaper
scripts/                  dev tasks (parallel local checks, catalogs), the release builds and
                          smoke tests (worker image, desktop executables); tests/: their tests
docs/human/, docs/ai/     see CLAUDE.md
```

- Python **3.13** for every member. 3.14 is supported by PySide6/PyInstaller, but not yet
  by the whole worker stack (WhisperX requires `<3.14`); one version everywhere keeps the shared
  contracts package simple.
- Code layout, Django-like: each app and sub-package keeps its constants in
  `constants.py` (one short comment per constant), Pydantic models in `classes.py`, SQLAlchemy
  models in `models.py`; Alembic migrations live in `apps/desktop/.../migrations/`. Logic
  modules (`services.py` and similar) import from these.
- `transcribe_contracts` is the only code shared between the two apps. It holds the R2 object
  layout, the batch manifest, the result models, the schema version and the pod name
  convention. Both apps pin the same workspace version, so a contract change is one PR that
  touches both sides and their tests.

## 3. Desktop app

### 3.1 Backend / frontend boundary

- Two entry points (executables per platform, §8): the GUI executable `transcribe-ui-gui`
  (`[project.gui-scripts]`, `transcribe_ui.gui.main:run`; windowed, contains Qt, opens the GUI)
  and the CLI executable `transcribe-ui` (`[project.scripts]`, `transcribe_ui.cli.main:run`;
  console, no Qt: `run`, `schema`, `--version`, `credentials`; no `gui` command, and a bare
  call keeps answering `invalid_arguments`). Both call the same façade. The CLI entry and
  everything it imports must never import Qt (`PySide6`) or `transcribe_ui.gui`: a test imports
  the CLI module, the routes and every handler module in a subprocess, runs `schema`,
  `--version` and a request that needs no database, then checks `sys.modules`.
- The backend exposes one façade: `Backend.execute(request: Request, progress: ProgressSink,
  cancel: CancelToken) -> Response` (`execute_json` validates a JSON document first; an invalid
  one is answered with the error `invalid_request`). `Request` is a Pydantic discriminated union
  on `action` (for example `get_app_info`, `scan_tree`, `preview_selection`, `create_batch`,
  `review_batch`, `run_upload`, `launch_worker`, `refresh_status`, `plan_download`,
  `run_download`, `cleanup_cloud`, `export_custom_plan`, `import_custom_plan`). `Response` is a
  union discriminated on `status`:
  - `ok`: the request's own response model (discriminated on `action`);
  - `needs_confirmation`: nothing was changed; it lists the request fields to set, each with
    the value that confirms it (`set_to`: `true` for a flag, the plan's fingerprint for
    `confirm_fingerprint`), so every frontend confirms by re-sending the same request with each
    `field` set to its `set_to` (confirmations are data, so GUI, CLI and MCP behave the same).
    Every request that deletes or replaces something the user made asks this way, including
    `delete_batch` and `exclude_items` (`confirm`), and so does stopping a run (`cancel_worker`,
    `confirm`; Q34);
  - `error`: `{"status": "error", "action": ..., "error": {"code", "message", "details"}}`
    (§6). Handlers raise `DomainError(code, ...)`; an unexpected exception becomes
    `internal_error` with a generic message (the traceback goes to the log only).
- Models live in the desktop app (not in contracts: they are not shared with the worker): the
  unions in `transcribe_ui/api/classes.py`, each sub-package's request and response models in
  its own `classes.py`, built on `api/base.py` (`FrozenModel`, `LocalPath`, `PathFlavor`,
  `SetPath`, `ToolPath`, `WhisperLanguage`, `check_distinct`), so
  `api/classes.py` can import them without a cycle. A path on the user's computer is typed
  `LocalPath`, the host's path flavour `PathFlavor`; golden-file tests normalise exactly these
  fields (§7).
- The dispatch table (`api/routes.py`) maps each action to its handler and marks whether it
  needs the database; request types that do not (app info, settings, credentials, scans, cloud
  setup; their handlers are listed in `api/local_handlers.py`) never open it, so the CLI can run
  them while the GUI holds the writer lock.
- Cancellation: long requests check the `CancelToken` between items and stop with the error
  `cancelled` after persisting what is done; re-sending the request resumes.
- Frontends only build requests and render responses/progress events:
  - **CLI** (argparse): `transcribe-ui run request.json` validates the file into `Request`,
    prints the `Response` as indented JSON; progress events go to stderr as NDJSON; both UTF-8
    with `\n` line ends on every OS. Nothing else reaches stderr (apart from the guidance of
    `credentials`, below; log records and warnings go to
    the log file, §3.8), and stdout gets a JSON response whatever fails: an
    unexpected exception outside the backend gives `internal_error` (exit 1), a Ctrl+C before a
    request was read gives `cancelled` (exit 130); a failure or a Ctrl+C while the backend closes
    after the command answered is only logged. The one exception is `--help`/`-h`: argparse's
    usage text, exit 0. The request file must be UTF-8; a UTF-8 byte order mark is stripped,
    and a UTF-16 file (PowerShell 5.1 `>` / `Out-File`) is refused with `invalid_request`
    ("must be UTF-8"). Ctrl+C sets the cancel token, a second Ctrl+C stops at
    once (every step is idempotent, so the state is consistent either way). Exit codes: 0
    success, 1 error response, 2 request file (or command line) invalid, 3
    `needs_confirmation` (so `delete_batch` and `exclude_items` without `confirm` exit 3 since
    M6.1, and `cancel_worker` without `confirm` since M6.6: a script that stops a run must now
    send `"confirm": true`), 130 `cancelled`. `transcribe-ui schema` prints the JSON Schema of
    `Request` (`--response`: of `Response`) so requests can be written by hand or by an LLM;
    `--version` prints the app version.
  - **CLI ergonomics** (M6.7; no new semantics, `run` stays the way to every request):
    - `transcribe-ui run -` reads the request from stdin up to its end, with the same rules as
      a file (UTF-8, BOM stripped, UTF-16 refused) and the same response and exit code, so a
      script or an LLM can pipe it (a file named `-` is given as `./-`). Windows PowerShell
      5.1 pipes text to a native program in `$OutputEncoding`, ASCII by default, which turns
      every non-ASCII character (an accented path) into `?` before the app sees it; there,
      run `$OutputEncoding = [System.Text.UTF8Encoding]::new($false)` first, or use the file
      form, which is recommended on 5.1. PowerShell 7 pipes UTF-8.
    - `run --progress text` writes one readable line per progress event to stderr instead of
      NDJSON: `<stage> <completed>[/<total>][: <path>]` in the language of the texts (stage
      from the catalog, numbers in the language's format; a path's characters that are not
      printable, such as a line break or a terminal escape, shown escaped as Python writes
      them). The default stays `ndjson`.
    - `transcribe-ui credentials` asks for each credential in turn (R2 endpoint URL, bucket,
      access key ID, secret access key, Runpod API key), so no value sits in a file or in the
      shell history: the endpoint, the bucket and the access key ID with echo (read from
      stdin, the label on stderr), the secret access key and the Runpod API key without
      (`getpass`; `credentials/constants.py` `SHOWN_CREDENTIALS`, the GUI's rule too); Enter alone skips a field (the
      stored value stays). Each answer is checked at once by the request's own validation
      (a one-field `store_credentials` document); a refused one shows the field's rule (never
      the value) and is asked again, so a typo does not lose the answers after it. Guidance
      goes to stderr, nothing to stdout but the response. The answers form the
      `store_credentials` request a file would hold, so the response and exit code equal
      `run` with that file; nothing given answers `invalid_request` like an empty request.
      Refused with `invalid_arguments` (exit 2) when stdin is not a terminal (getpass would
      then read the pipe, with echo): use a request file there. Ctrl+C, or the end of input
      (Ctrl+D; Ctrl+Z on Windows, where `getpass` returns it as a character) while asking
      stores nothing (`cancelled`, 130). The prompt is an injected port (`cli/prompt.py`),
      scripted in tests.
    - Confirming: a request that needs a confirmation exits 3 with a `needs_confirmation`
      response listing each `field` and its `set_to`; add those fields with those values to
      the request file (or the piped document) and run it again. For example
      `{"action": "delete_batch", "batch_id": "...", "confirm": true}` (stopping a run likewise:
      `{"action": "cancel_worker", "run_id": "...", "confirm": true}`); a plan confirmation
      sets `confirm_fingerprint` to the fingerprint the response gave. Nothing changed
      before the second run.
  - **GUI** (PySide6, `transcribe_ui/gui/`): view-models translate widget state into the same
    request models; see "GUI" below.
  - **MCP (out of scope unless the architect explicitly asks)**: the boundary allows one
    FastMCP tool per request type; the tool signature would be the request model, so no new
    business logic would be needed.
- Determinism: clock, local time zone, ULID generator, filesystem root and external clients
  (R2, Runpod, ffmpeg) are injected ports. Given the same request and the same port fakes, the backend
  returns byte-identical JSON regardless of frontend. Flow tests assert this directly
  (section 7).
- Requests are validated only against machine-independent rules (for example the full Whisper
  language set, not the locally enabled languages), so the same request JSON is accepted or
  rejected identically everywhere. Local settings only shape what the GUI offers.
- Long operations (upload, download) are resumable commands: re-sending the same request
  continues from persisted state instead of starting over.
- **Language of the texts** (Q32; built in M6.14, code `transcribe_ui/i18n/`):
  - Catalogs: GNU gettext, as Django uses them: `transcribe_ui/locale/{en,hu}/LC_MESSAGES/
    transcribe_ui.po`, the compiled `.mo` next to them and the template `transcribe_ui.pot`
    (package data of the `transcribe_ui` package; `locale` is a plain folder, not a package),
    read with the standard library's `gettext` (`i18n/catalog.py`; no Qt, so the GUI, the CLI
    and a possible MCP share one catalog; not Qt's `.ts`/`.qm`). The msgids are the English texts;
    `en.po` leaves every msgstr empty (the msgid is shown) and exists so wording can change
    without a code change. Code marks texts with `tr()` and `ntr()` (plural forms), not `_`,
    which the linters reserve for unused names. A frontend activates its language once at
    start-up, before it builds a text, so no text is translated at import time: constants hold
    no texts, and texts several GUI modules show are functions (`gui/texts.py`). A catalog that
    cannot be read logs a warning and shows the English texts.
  - Language choice: the setting `language` (§3.8): `system` (default), `en` or `hu`. With
    `system` the OS user interface language decides, read through an injected port
    (`i18n/system.py`, `os_language`): Windows `GetUserDefaultUILanguage` (its LANGID's locale
    name); macOS the first entry of `/usr/bin/defaults read -g AppleLanguages` (5 s limit);
    Linux and other POSIX the first set variable of `LANGUAGE`, `LC_ALL`, `LC_MESSAGES`, `LANG`,
    taking the first entry of `LANGUAGE`'s `:`-separated list. Each value is cut at `_`, `.`,
    `@` or `-` and lower-cased (`C` and `POSIX` mean English); a read that fails gives no
    language. Hungarian when that language is `hu`, otherwise English (`i18n/language.py`).
    The frontends read the setting with `Backend.language_setting()` (no request, never
    fails: `SettingsStore.language` reads only that field, so a missing, unreadable or invalid
    file, or an invalid value, counts as `system`, while a broken other field does not change
    the language). Each frontend resolves it once at start-up: `run_gui` before it builds the
    window, and it also installs Qt's own translation (`qtbase_hu.qm` from Qt's translations
    folder) for the texts Qt shows itself (standard buttons such as Cancel, context menus);
    the CLI before it builds its parser (it builds its backend first, which opens nothing; it
    has no `--lang` flag, since its JSON is not translated). A change in Settings applies
    after a restart: the GUI asks "Restart now to change the language?" (Restart now / Later;
    a restart goes through the close handling of Q30; built with the settings page, M6.3, see
    "GUI" below).
    Switching live would need every page to re-render its texts on a signal, which costs
    every GUI part extra work and tests for a rare action.
  - The backend stays language-neutral: responses, codes, `details`, progress stages and the
    stored data do not depend on the language, so the same request gives the same response
    everywhere (parity unchanged; a test compares the backend's and the CLI's bytes under both
    languages). Every text the backend returns has a stable code and its values in `details`,
    next to an English `message` (the text of the log, the CLI JSON and an LLM reading it):
    - errors: `ErrorBody.code`;
    - confirmations: `Confirmation.code` (`delete_batch`, `exclude_items`,
      `existing_languages`, `launch_plan`, `cleanup_audio`, `cleanup_everything`,
      `cleanup_not_downloaded`, `cleanup_unknown_batch`, `overwrite_targets`,
      `terminate_pod`, `cancel_queued_pod`, `cancel_worker`, `delete_backup_volume`);
    - placement plan errors and download failures: their `code`, with `details` (`file`: the
      media file's name, `language`, and the values a message adds, such as `name`);
    - placement plan reasons (`renamed_by`), scan warnings, item problems, progress stages and
      the cost estimate's `price_source` (`fallback`): their codes;
    - `check_credentials`: `ServiceCheck.code` on every outcome (`r2_check_passed`,
      `runpod_check_passed`, else the error's code: `runpod_key_read_only` for a read-only
      key) and the error's `details`;
    - the desktop's own job failures: `JobView.result_error_code` (`result_unreadable`,
      `result_missing`; stored in the job payload, revision `result_error_code`; None for the
      worker's own errors, which are shown as they are);
    - the states the jobs pages show: batch phases, stages and labels, item phases, job
      statuses and job kinds; and the Cloud page's run stages (`RunProgress.stage`), end
      reasons and worker states (`WorkerProgress.state`, `unreadable` included) (their values
      are the codes; entries in `i18n/state_texts.py`, text kinds `run_stage`,
      `run_end_reason`, `worker_state`).
  - The frontends translate what they present: every GUI text; each of those backend texts is
    shown from the catalog entry of its code (`i18n/texts.py` `code_text(kind, code, details,
    fallback)`; the entries are in `i18n/error_texts.py` and `i18n/code_texts.py`), formatted
    with its `details` (each value a message shows is therefore also in `details`), with the
    English `message` only as the fallback for a code without an entry or an entry its details
    cannot fill (both logged; a test fills every entry from its code's details and every coded
    text of the golden files, in both languages). An entry is a template whose `{key}` fields
    name details, or a function of the details returning the template (plural forms, a
    sentence only for some values). An error code whose wording depends on one detail has
    variants `<code>.<value>` (`ERROR_VARIANTS`: the `source` of `media_tool_not_found`, the
    `operation` of `media_tool_failed` and `media_output_unwritable`, the `reason` of
    `choice_invalid` and `cloud_setup_interrupted`, the `part` of `cloud_unreachable`, the
    `keyring` of `credentials_missing`, the `http_status` of `launch_refused`: a `400` may be
    no free machine), and so has the plan error `custom_plan_invalid_name`
    (`PLAN_ERROR_VARIANTS`: its `problem`, a code such as `forbidden_characters` with its
    values, `characters` or `max_length`). Values are shown as the language writes them: numbers
    with its separators (`{cost:.2f}`), `{seconds:duration}` as a duration, lists joined with
    commas, booleans as yes or no. The GUI's texts call the backend's batches "jobs" and its
    jobs "transcriptions". The CLI's JSON (requests, responses, progress NDJSON) is a machine
    contract and is not translated; its human texts (the help texts the app passes to argparse
    for `--help`, `cli/parser.py`; the `--progress text` lines and the `credentials` prompts)
    are, through `tr()`; argparse's own fixed strings are not, nor the names of the arguments
    and their choices (argparse quotes them in its errors, which become the `invalid_arguments`
    JSON). The CLI writes `--help` as UTF-8 (a Windows pipe would use the ANSI code page).
    Numbers, dates and durations are
    formatted by one helper per language (`i18n/formats.py`; English `1,234.5`, `2026-11-27`;
    Hungarian `1 234,5` with a no-break space, `2026. 11. 27.`; both 24-hour time; durations
    `1 h 5 min` / `1 ó 5 p`).
  - Not translated: subtitle content and its language codes, Whisper language names in
    requests and responses (the GUI shows each language by its code in the language of the
    texts, `i18n/language_names.py`: Whisper's English names, Hungarian from Unicode CLDR,
    capitalised as list entries), file and folder names, log records, the worker's error texts, and
    the GUI entry's `display_unavailable` answer (written before Qt starts, like the CLI's
    JSON).

#### GUI

Built part by part in M6 (`plans/m6.md`); this subsection holds what is built. The last bullet
follows one job through the areas, as the GUI end-to-end flow (§7) does.

- **Entry** (`gui/main.py`, Qt-free): before Qt is imported it checks for a display
  (`gui/display.py`): Windows and macOS always have one. Elsewhere a forced `QT_QPA_PLATFORM`
  (a `;` list) needs one entry that can start: `offscreen`, `minimal` or `vnc` always, `xcb`
  with `DISPLAY`, `wayland*` with a compositor socket where libwayland looks for one
  (`WAYLAND_SOCKET`, `WAYLAND_DISPLAY`, else `wayland-0` in `XDG_RUNTIME_DIR`: Qt passes no
  name to `wl_display_connect`); device platforms (`eglfs`, `linuxfb`, ...)
  never count. Without `QT_QPA_PLATFORM`, `DISPLAY` or `WAYLAND_DISPLAY` must be set. Qt can
  still abort on what the check cannot see (a display variable naming a server that is gone,
  missing xcb libraries such as `libxcb-cursor0`); M8 documents those for Linux users and its
  smoke run starts the build offscreen (and natively on each OS). Without a display it logs the reason
  (`display_problem`: no display variable, or the forced platforms that cannot start), writes
  it as the JSON `ErrorResponse` with the code `display_unavailable` to stdout (when the
  process has one) and exits 1. Then it
  imports `gui/app.py` and runs `run_gui(make_backend)` (tests inject seeded ports) inside
  `log_to_file(transcribe-ui-gui.log)`. `run_gui` routes Qt's messages to the log
  (`qInstallMessageHandler`, logger `transcribe_ui.gui.qt`) and exceptions escaping a slot
  (`sys.excepthook`) there too, never to stderr; then it builds the backend and activates the
  language of the texts (`gui/language.py`: the `language` setting, the app's catalog and Qt's
  own translation; §3.1 "Language of the texts") before it builds the window. The
  `QApplication` gets the app icon as its window icon when it is created
  (`gui/application.py`, `gui/icon.py`: the PNGs of `gui/icons/`, package data made from the
  source SVG by `scripts/build_icon.py`, Q36), so every window shows it. When the event loop ends (normally through the
  close dialog, or without it, as when the session ends) it hides the window, runs the
  executor's `shutdown`, closes it (answers still on their way are dropped, no callback runs
  any more) and waits for the pool threads at most `SHUTDOWN_WAIT_MS` (15 s, one deadline for
  all pools); requests still running then end the process through "Quit now". It then deletes
  the window (`deleteLater` would never run without a loop) and closes the backend's R2
  clients and local state last (`Backend.close`). With `TRANSCRIBE_UI_SMOKE_TEST=1` (release builds' smoke test,
  §8) and no `on_window` of its own, `run_gui` hands `gui/smoke.py` the window: it logs every
  answer, waits until the last start-up step proceeded and nothing is in flight, closes the
  window through the normal close handling (the set-up wizard closes with it) and makes the
  exit code 1 when an answer was an error, a record at ERROR or above reached the app's
  loggers while it watched (an exception escaping a slot, a critical message of Qt),
  start-up did not finish within 120 s, the language is Hungarian and Qt's own translation
  did not load (`StartLanguages.qt_translated`), or, in a release build (`bundle_dir()` set),
  the bundled ffmpeg or ffprobe cannot be used: `media/invoke.py` `bundled_tool_problems`
  resolves each with the app's own `ToolLocator` (the bundle folder, no settings override, no
  `PATH` fallback) and runs `-version` through `ToolInvoker` and `SubprocessRunner` (30 s);
  a missing or unstartable tool, a non-zero exit or a path outside the bundle is a failure;
  else 0. Without the variable nothing changes. However the window is deleted, its executor closes with it
  (`build_shell` connects the window's `destroyed`), so an answer still on its way never
  reaches the window's deleted views. A view deleted while its window lives must call the
  function its view-model's `subscribe` returned (none is today: pages and the set-up wizard
  live as long as the window).
- **Appearance** (M8.7, `gui/appearance.py`, `gui/accent.py`, Qt-free `gui/colours.py`;
  facts in `research/qt-appearance.md`). The platform's style stays (`windows11` on Windows,
  the native one on macOS, Qt's default elsewhere); no style sheet, no proxy style. The
  `appearance` setting (`system`, `light`, `dark`) and `tinted_backgrounds` (an
  `AppearanceChoice`) are read at start-up like the language (`Backend.appearance_choice`, each
  its default when unreadable) and applied before the window is
  built (`application.use_appearance`), then after every load and save of the settings
  (`AreaHooks.on_appearance`, `GuiContext.apply_appearance`), live: `QStyleHints.setColorScheme`
  (`unsetColorScheme` for `system`). `Appearance.refresh` resets the application palette to the
  platform's, and when the platform did not switch to the requested scheme (the palette's
  window colour says which it shows; the offscreen platform and some Linux desktops) it uses
  `FALLBACK_PALETTES` (Windows 11's colours). It sets `Accent` to the accent colour (the
  platform's `Accent`, else its `Highlight`, else the icon's blue `FALLBACK_ACCENT`), and the
  selection (`Highlight`, `HighlightedText`) to it when the accent is not the platform's own;
  with the `tinted_backgrounds` setting (option B; on by default, the architect's choice; off
  is option A: only `Window` and `Base` return to the platform's, while the selected navigation
  item and the primary buttons keep the accent) it mixes the accent into `Window` (10 %) and
  `Base` (3 % light, 6 % dark), weakened step by step until, on each, its text keeps 7:1 (WCAG
  AAA) and placeholder and link text keep 4.5:1 (AA) (`gui/colours.py` `readable_tint`; the
  texts' transparency is taken into account; a text the platform itself shows below that, Qt's
  half-transparent placeholder at 4:1 on white, keeps 95 % of its own contrast). Buttons and
  fields keep the style's own fills (an application palette never counts as their own). The
  palette is built again in the next event loop pass after `colorSchemeChanged` (the OS
  switched while the setting is `system`), a change of the OS's contrast preference, and an
  `ApplicationPaletteChange` that `refresh` did not cause itself (`GuiApplication` in
  `gui/application.py` reports it; for example a new accent colour of the OS while the app
  runs); changes before that pass share one rebuild. A rebuild's own palette changes start no
  other only because Qt 6.12 delivers them synchronously (`sendEvent`); a Qt that posted them
  would make rebuilds loop, and `test_gui_appearance_wiring.py` (exactly one rebuild per
  platform change) would fail on that upgrade. Each rebuild requests the scheme again (so it
  returns after high contrast whichever signal the OS sends first). High contrast
  (`QAccessibilityHints` `contrastPreference`, which Qt's Windows theme reports whatever scheme
  the app requested, and on Windows also the scheme `Unknown`) is left alone: no scheme request, no palette, and the
  two accent details below paint natively; turning it off applies the setting again.
  - Next-step (primary) buttons (`PrimaryButton`): the one action that completes the task of
    its page, wizard step or dialog, or moves a job to its next step, stands out: Create job
    (New job), Upload (review), Start transcription (Cloud page; plain while Download
    subtitles... is offered, `PrimaryButton.mark_next_step`), Download subtitles... (Cloud page
    after a final run, M8.8), Start (start dialog),
    Save (Settings: preferences, accounts), Set up (Settings: cloud
    setup), Next / Finish (set-up wizard; its accounts page's Save is not primary there, Next
    stores), Restart now (language restart), and on each step page of a job the job flow's
    primary (`gui/steps/primaries.py`: Continue to review, Start upload, Start transcription...,
    Download, Next). Destructive actions
    (delete, clean up, stop) and secondary ones (Edit selection, Back, Cancel, Retry, Test,
    Browse, Details) stay plain. The style (one helper, `primary_palette`; the architect asked
    for "not such a strong turquoise, but at least a secondary style") is a soft accent: the
    button's own palette has `Button` = `Base` tinted with the accent (20 % light, 32 % dark;
    8 and 16 points more while hovered and pressed; weakened until the button's text keeps
    7:1), the style draws it as a default button (the windows11 style outlines that in the
    accent), and its text is bold. It does not depend on the background tint setting. A
    disabled one looks like any disabled button; high contrast keeps the native look (only the
    bold text stays); macOS's native style shows its default button.
  - Left navigation (`NavigationDelegate`): the selected page is drawn by the style as an
    unselected item with a background of `Base` tinted with the accent (22 % light, 35 % dark,
    weakened to keep 7:1 for the text) and a 3 px accent mark at its leading edge; the windows11
    style's own selection fill is a fixed grey.
- **Tables** (M8.8, `gui/tables.py`, used by every table and list of rows of the GUI except
  the New job page's file tree, whose name column has its own width (`NAME_COLUMN_WIDTH`); the
  architect's Windows test of the f58c463 build): `set_up_columns` gives each table one main
  column in `Stretch` mode (the job page's path, the review's folder, the download plan's
  folder, a machine's name, a run's outcome, the start dialog's job, a detail's value, ...), so
  the header reaches the right edge and no empty section trails the last column; the other
  columns are `Interactive`, sized to their contents once per fill (`size_columns`, at most
  `COLUMN_MAX_CHARS` = 32 average characters; wider text is elided).
  - Fitting (`gui/column_fit.py`, one `ColumnFitter` per view): those widths, and any width the
    user drags, are the columns' natural widths. A dragged width stays across refills
    (`size_columns` does not measure that column again) until the column is hidden at a fill (a
    button column without buttons; shown again, it is measured afresh) or the table is set up
    again. On every resize the main column keeps at least `STRETCH_MIN_CHARS` (16) and, when the
    others do not fit in the rest, the widest are narrowed first to one common cap, none below
    its floor: its title's text with the header's margins and one character, or its whole
    natural width for a column of buttons, tick boxes or icons (looked for in its first
    `FIT_SAMPLE_ROWS` rows). The floors are kept as measured: a dragged column, which
    `size_columns` leaves alone, keeps the floor of its last measure, so a drag below the floor
    lowers it only while that drag lasts; a dragged column never measured (dragged before its
    first fill) takes its width at the fill as its floor if it shows buttons, tick boxes or
    icons, else the smaller of that width and its title's width. The style decides a cell's
    width (the windows11 style pads every cell; the job page's 32 long paths overflowed a
    1000 px window on Windows CI with widths sized to contents), so only a view too narrow for the
    floors scrolls sideways. A fit never nests: a viewport resized by its own writes (a scroll
    bar appearing) makes the running fit fit again (at most `FIT_PASSES` times), and the
    fitter's own writes are never taken for drags; still unsettled after those passes, it fits
    once more in the next event loop pass (one pending at a time, none scheduled by that one: a
    layout that never settles keeps its sideways scroll bar). No fit runs while `size_columns`
    measures (the fit after it does).
  - Text: paths and file names are elided in the middle (`ElidingDelegate`); any cell whose
    text does not fit shows it in full as its tooltip (as plain text, so a name like
    `<b>x</b>.mp4` shows literally; tied to the cell's rectangle, so it hides when the mouse
    leaves the cell). A click on a row no longer draws the header bold
    (`setHighlightSections(False)`; the architect on the start dialog: "The top of the table is
    bold because I clicked into it"). A refill (`fill_table`) empties the table first, so no row
    button stays wired to an old row. Scrolling is per pixel in both directions (Qt's default on
    Windows is per item: the job page's scroll bar jumped a whole column, up to 577 px, per
    step: the "stuttering" scroll bar). Tab leaves a table (`setTabKeyNavigation(False)`; Qt's
    tables move cell by cell on Tab and wrap from the last cell to the first, trapping the
    keyboard); the arrow keys move between cells. A column of row buttons (Terminate, Worker log, Delete
    from cloud) is hidden while no row has a button.
  - Height: tables that are not the main content of their page or dialog (the Cloud page's
    machines, run history and other computers' jobs, the start dialog's jobs, the download's
    failures, the cloud setup's objects, the details of a dialog) fit their rows (`fit_rows`):
    as high as the header and the rows, at most `TABLE_MAX_ROWS` (8) before they scroll, one
    line while empty, where `RowTable` paints its empty text in the placeholder colour
    (machines: "No cloud machine of the app is running." once checked; history: "No run
    yet."). The main tables (jobs list, job page, review, download plan, languages) keep
    filling their space.
  - The start dialog hides its jobs table while nothing waits (the summary says so). Its jobs
    table is at least as wide as the fitter needs (`keep_columns_shown`: the columns' floors
    and the main column's room, so it never scrolls sideways) and asks for its natural widths
    (`RowTable.preferred_width`), so the dialog opens with the columns whole where the screen
    allows; its height does not depend on its width, and its minimum and size hint stay
    consistent (the architect's log showed `QWindowsWindow::setGeometry: Unable to set
    geometry` for it).
- **Progress bars keep their space**: the review page's upload box keeps the current file's
  line and bar in the layout (hidden, `keep_space`) while the upload runs, so its texts do not
  move as each file starts and ends; the Cloud page's run keeps its progress row while the run
  is not final (an empty bar until the progress is known).
- **Package**: Qt-free modules `executor.py` (the `Executor` port, call handles, channels,
  `SyncExecutor`), `viewmodel.py` (the view-model base: an injected `Executor` and change
  listeners), `activity.py` (the activity panel's view-model), `feedback.py` (error and
  confirmation display data), `writer_lock.py` (the lock notice's view-model), `display.py`,
  `main.py`, `constants.py`, `texts.py` (texts several modules show: page titles, fix labels,
  activity states), `colours.py`; Qt modules `bridge.py` (`QtExecutor`), `signals.py` (the bus and
  the start-up hooks), `shell.py` (main window, wiring), `pages.py` (navigation, pages, lock
  notice; the navigation list and the open job's entry in `navigation/`), `closing.py` (Q30), `dialogs.py`, `activity_view.py`, `messages.py`, `context.py`,
  `language.py`, `smoke.py` (the smoke mode), `appearance.py`, `accent.py`, `application.py`,
  `app.py`. A test imports the Qt-free modules in a subprocess and checks that PySide6 stays
  unloaded; another parses every module outside `gui/` and refuses any import of `PySide6`,
  `shiboken6` or `transcribe_ui.gui` at any nesting level. Areas (`settings/`, `selection/`, `jobs/`, `review/`, `cloud/`, `download/`,
  `cleanup/`) each get `viewmodel.py` and `view.py` in their part, and an install function that
  `gui/areas.py` calls (one line each): it registers the page, connects the signals the area
  handles and adds its start-up steps.
- **Bridge** (`QtExecutor`): the GUI thread never calls `Backend.execute`. Each request runs as
  a `QRunnable` (auto-deleted by its pool after `run` or on `clear()`; one taken off its queue
  is deleted by the bridge, so finished calls are freed; `run` first waits until `start` has
  returned, since PySide records the pool as parent only then, and is released even if
  `start` fails, in which case the call is forgotten and the error raised) on one of four `QThreadPool`s, by the
  presentation table `ACTION_POOLS` in `gui/constants.py`: `scan` (1 thread: `scan_tree`, sent
  on a `latest` channel, so a new file selection never waits behind uploads or downloads),
  `long` (3 threads: `review_batch`, `run_upload`, `run_download`, `import_custom_plan`,
  `create_retry_batch`, `cleanup_cloud`, `setup_cloud`), `poll` (1 reserved thread:
  `refresh_status`, `reconcile_cloud`) and `short` (3 threads: everything else, so Stop and
  lists never wait behind an upload). `pool_for` picks the pool by request: an
  `import_custom_plan` with `check_only` writes nothing and goes to `short`. The runnable calls `execute` with the call's `CancelFlag` and a sink;
  start, progress events and the response are emitted on a relay `QObject` living on the GUI
  thread through explicit queued connections, so every callback runs later on the GUI thread,
  in emission order, never inside the call that caused it. Requests, events and responses pass
  unchanged; views throttle repaints (`PROGRESS_REPAINT_MS` = 100). Observers see every
  response first, in the order added (the writer-lock notice; the smoke mode).
- **Handles and cancel** (`PooledCall`, thread-safe; state `queued`, `running`, `done`). A call
  that ran stays `running` until its answer is delivered on the GUI thread (marked before the
  sender's `on_done`), so channels free a key only once its answer arrived; a call that never
  ran (taken off, cleared, cancelled before it started) is `done` at once. `cancel` sets the
  flag; a queued call is taken off its pool with `QThreadPool.tryTake` and completes
  at once as `cancelled` (the backend's `ErrorResponse`); a call dequeued but not started sees
  its flag in `begin` and completes as `cancelled` without calling `execute`; a running one
  stops between steps. `shutdown` (close) calls `clear()` on every pool, completes every call
  still queued as `cancelled`, sets the flag of running ones, and later sends complete as
  `cancelled` without running.
- **Channels** (Qt-free, over any `Executor`): `ExclusiveChannel` (one call per key; a second
  send is refused with None), `LatestChannel` (a new send cancels the key's previous call and
  drops its stale answer by sequence number) and `SingleFlightChannel` (the poll: no tick while
  the previous one is `queued` or `running`; its `state` shows queued as "waiting" and running
  as "refreshing"; a cancelled queued tick frees it at once). Every channel numbers its sends
  per key, so the posted `cancelled` answer of a call taken off its queue never reaches a newer
  send; a key whose latest call answered is forgotten. The backend's locks still guard
  everything (§3.8).
- **Activity panel**: areas start long requests through `Activity.start` (exclusive per key,
  default the request's JSON); each row shows stage, `completed`/`total` and path (cut in the
  middle when too long, `gui/eliding.py`, so the file name stays; whole as tooltip), Cancel while
  queued or running, Resume (re-sends the same request) after `cancelled` ("Stopped; continue
  any time", never shown as a failure) or an error, Details for an error (its `app_busy` Retry
  resumes the entry), Dismiss once done.
  Each entry keeps its row: repaints update labels and button visibility in place, so a click
  during progress always reaches its button. An entry the visible step page shows itself (the
  job's upload on its step 3, its download on step 5's Download subtitles tab, not its Results
  tab; `ActivityFocus`, asked by the job page's step stack and told when the step or the tab
  changes) has its row hidden while that page shows it, so each view has one progress and one
  Stop (requirements Q46); the panel hides itself while no row shows. A finished entry can carry
  a note as its status (`ActivityEntry.note`, a download's files not placed) until dismissed.
- **Bus** (`gui/signals.py`, declared whole by M6.2): navigation (`open_job`, `open_step(batch_id,
  step)`, `open_jobs`, `open_new_job`, `open_cloud(section)`, `open_settings(section)`), job
  actions (`edit_selection`, `open_review`, `run_upload`, `start_transcription`,
  `retry_jobs(batch_id, jobs)`
  with the ticked jobs as a tuple of `RetryJob`,
  `clean_up(batch_id, scope)`), cloud actions (`delete_unknown_batch`, `plan_invalidated`) and
  changes (`batches_changed(batch_ids)`, `runs_changed`, `settings_changed`). The shell maps
  navigation to pages; an action signal without a handler (`MainWindow.connect_handler`) shows
  "Not available yet" in the status bar. `StartupHooks` runs registered steps after the window
  shows, by `StartupSlot` (settings, credentials, database, batches, runs, reconcile, refresh)
  then registration order; each step calls `proceed` once when its request answered.
- **Shell** (Q33): a left navigation of four pages (New job, Jobs, Cloud, Settings), each a
  placeholder until its part registers it (`PageArea.add_page` replaces it), the activity panel
  below, and the step bar at the very bottom. Pages are marked whether they need the database
  (Settings does not).
  - Small screens (M8.12; main session for the architect: the main window fits a 1280x720
    screen area): `PageArea` shows every page in a frameless scroll area (`pages.scrolled`; a
    page that is a scroll area itself, Cloud, as it is). A page fills the area while the window
    is large enough and scrolls when it is smaller, so no page sets the window's least size; no
    page's scroll area is a Tab stop (Cloud's own neither). Measured offscreen, the pages' own
    least size went from 950x650 (the New job page's width, the Settings page's height) to
    357x252, and 357x266 with Windows-like padded controls. The window's least size is then
    `MINIMUM_WINDOW_SIZE`, 800x560 (usable with the pages scrolling, inside 1280x720 with the
    frame and the taskbar); it opens at `DEFAULT_WINDOW_SIZE`, 1200x760, less on a smaller
    screen (its available area minus `WINDOW_FRAME_ROOM` for the frame), never below the least
    size (`shell.opening_size`, `show_on_screen` in `run_gui`). A test checks the least size with
    Qt's style and a padded one (with the frame inside 1280x720 less a 48 px taskbar) and that
    `show_on_screen` fits the window into such a screen, and writes the measured sizes and the
    screen's room to its output.
  - Stacked pages (requirements F50; `gui/stacks.py` `PageStack`): the Jobs page and the job
    page's step stack ask only for the room of the page they show. Qt's `QStackedWidget` asks
    for the largest of all its pages, the hidden ones too, and a scroll area takes a page's
    height for its width as its least height, so step 4's table scrolled inside a page that
    scrolled as well (sized for step 5's download page). Hidden pages get the size policy
    `Ignored` and the shown page `Preferred` (so a page of the stack must not set its own
    policy); the stack's height for a width (asked by the Jobs page's scroll area) is the shown
    page's, and a hidden step page answers no height for a width (`StepPage.heightForWidth`).
    At the least size, steps 1 to 4 need no page scroll bar: the job's table takes the height
    that is left (`test_gui_page_fit.py`).
  - The navigation (`gui/navigation/`; M8.12, M8.14; requirements Q37 b, T3, D7): below the
    Jobs entry, every unfinished job (a phase before `downloaded` and `cleaned`, not hidden) is
    an entry by its name, in the list's order (newest first), indented by the style's tree
    indentation (`PM_TreeViewIndentation`; `NavigationDelegate` paints it like any entry, the
    selected one's tint and mark moving in with it); the open job is listed too while it is
    finished or hidden, and has its five steps below it, indented once more
    (`navigation/job_steps.py`, rendered from the job page's flow, `gui/steps/flow.py`): a step
    that cannot be opened is disabled (no Tab or click reaches it), its tooltip the step and why.
    The entries stay while other pages show (D7), so a job's step is one click away from
    anywhere. A click, Enter or Space on a job opens it at its current step (and so expands it),
    on a step opens that step (`sub_entry_chosen`, once, emits `open_step`; a double click, or a
    style that activates on a single click, still chooses once: the click chooses, the
    activation of the same mouse gesture does not again, and Qt emits no `clicked` for the
    release that ends a double click; `sub_entry_chosen` carries the page's key and the
    entry's target, so each page reads only its own entries); the arrow keys only move
    the highlight (and show its page), so a keyboard pass opens no job and starts no check (a
    screen reader's action on an entry, Qt's "Toggle" of a list item, only selects it). A
    Space typed within the platform's keyboard input interval after a character goes on with
    the type-ahead search ("New j") instead of choosing; a held Space chooses once. A
    highlight moved and not chosen yet stays where it is when the entries are shown again (a
    run's poll, a job's load), so Enter opens the entry the user sees; it goes back to the
    selected entry once the list loses focus to another widget (not when the window is
    deactivated or a popup opens). The
    list's own changes (`select_page`, `show_sub_entries`) choose nothing, and only the user's moves
    count for the cleanup handlers (`moved_by_user`). Choosing Jobs itself (a click or Enter,
    `page_entry_chosen`; on macOS Cmd+O activates) shows the list and keeps the open job open.
    While the Jobs page shows the open job, its shown step is selected; on the list, Jobs is.
    The job page has no button of its own back to the list (the plan's "All jobs" and "Back to
    the job" are gone): the list is the Jobs entry, and Back on a step page is the step before.
  - Below the Cloud entry (`navigation/cloud_entries.py`; M8.15, requirements T11, Q43), always
    shown: Earlier runs, Other computers' jobs and Cloud machines, the Cloud page's sections
    other than the current run, which is Cloud's own entry. Choosing one emits
    `open_cloud(section)` (as the attention banner and the status bar's links do), which shows
    the Cloud page with that section; choosing Cloud itself shows the current run. While a
    section below Cloud shows, its entry is selected.
    The rows are rebuilt only when the entries change. Entries are never wider than the list (a
    longer text is elided in the middle); a job's entry has its name and id as tooltip (plain
    text, so a name with markup shows as typed) and "Job <name>" as its accessible name.
    `PageArea` maps entries to pages by key, not by row.
- **Step header** (`gui/steps/`; Qt-free `flow.py`, `primaries.py`, `colours.py`): the five
  steps 1 Files, 2 Check, 3 Extract audio and upload, 4 Transcription, 5 Download (T9),
  rendered from the job flow (steps before the current one done with a check mark, the current
  one bold, the step the page shows underlined; `done` is past every step; no job yet is step
  1). Each title is a flat button (`StepTitle`; the style paints the button without its text,
  so focus and hover look native, and the title paints its text itself in the room it measures,
  so a title as wide as its size hint is never cut, whatever margins a style puts around a
  button's text; a cut title keeps the button margins, clear of the focus frame, and is cut
  again when its font or style changes; the title is plain text, an `&` makes no mnemonic) that
  opens its step while the flow says it can be opened, else disabled with the reason as tooltip
  (a header whose titles open nothing gives no reasons); it has no Back or Next of its own
  (Q44: they are the step page's action row). A step that cannot be opened also says why to
  screen readers (its accessible description). The job page shows it for every step; New job
  shows step 1 (its titles open nothing and read as text: not greyed, no Tab stop); the start
  dialog shows none (it covers every uploaded job, D13).
  - Full width at the bottom (M8.12; the architect: "the stepper state / step should be visible
    at the bottom, filling the full width"): each step is a track (a 4 px bar) above its title.
    The steps share the header's width by need (`steps/widths.py`, placed by `StepsLayout`):
    equal shares while every title fits one; otherwise each step gets the width its title asks
    for and the steps with shorter titles share the rest equally; narrower than the titles ask
    in all, the widest steps give way first (their titles are cut), each down to its least
    width. The five titles ask for about 520 px in all, every one done and bold (English and
    Hungarian, measured with DejaVu Sans 9 pt, which is wider than Segoe UI 9 pt at 96 dpi), so
    with these fonts the step bar at the window's least width (800 px) shows them whole; a
    wider default font (CI's Windows runner reports "Sans Serif", whose metrics are wider) may
    cut the longest titles there first. The tests check whole titles at the opening size on a
    1280x720 screen and wider, on every platform. Right to left the steps are mirrored. The
    tracks of the done steps and the current one are the accent colour, mixed towards the
    window's text only as far as needed to keep 3:1 against the window (WCAG 1.4.11; the
    window's text colour in high contrast); an upcoming step's track is the window colour with
    25 % of its text colour. The titles carry the state too, so colour is never its only sign.
    A title too long for its share is cut with "…" and has its full text as tooltip, so the
    header never makes the window wider. Its least width is five times the width of "✓ 1. …"
    and the buttons' margins plus the gaps, well inside the 1280x720 the window must fit.
  - The window's step bar (`steps/dock.py` `StepDock`, `PageArea.step_bar`, which the shell
    places at the window's bottom): the pages keep their own header and set its flow;
    `gui/areas.py` hands the headers of New job and the job page (every step) to the bar, which sits below the page area and the activity panel across the window's full
    width and shows the header of the visible page (it watches the pages' show and hide events);
    on the jobs list, Cloud and Settings it shows an empty space of the same height, so the pages
    keep their height when the user switches pages. The step titles that open a step follow the
    page's own controls in the Tab order: Qt leaves a moved widget at its old place in the window's focus chain and
    appends the controls a page builds later (a job's buttons, the languages offered) at the
    chain's end, so `StepDock.order_tabs` chains the shown page's Tab stops (`gui/focus.py`
    `tab_stops`: Tab focus, no focus proxy, popups not entered; the Tab order test uses the same
    function) one after the other in the order of the page's widget tree (each widget before its
    children, children in `children()` order, which is the order they were created in, a tab
    widget's tab bar before its pages), which is the order the pages lay them out in, then the
    step titles, whenever the bar changes page and before every Tab
    (`MainWindow.focusNextPrevChild`); a chain with no other Tab stop between its widgets is left
    as it is. This chain overrides a page's own `setTabOrder` calls (no page has any). The test
    checks that Tab visits the stops in reading order (top to bottom, left to right within a
    line), on these pages and on the jobs list, Cloud and each Settings tab, which keep Qt's
    chain, and that Tab comes back round to the navigation. Their controls are made in the
    order they are laid out (`settings/form.py` `make_fields`; Accounts makes its groups, which
    take the fields, before its buttons), their scroll areas are no Tab stops, and Cloud chains
    the section another area adds after its banners (`CloudPage.add_section`). Each step
    page's action row ends its controls, its primary last.
- **Job flow** (M8.14, M8.15; requirements T2–T10, Q37–Q48): one Qt-free source, `gui/steps/flow.py`
  `job_flow(summary, WindowState)`, says per step whether it is done, current or upcoming and
  whether it can be opened (else why not), the current step's primary (`primaries.py`), and
  Back. The step bar, the navigation's steps and every step page's action row render it; it
  renders the backend's `stage`, `actions` and labels and what only the window knows (a live
  run, this window uploading the job, which puts the job at step 3 before its summary does).
  The state table ("r": opens read only):
  - no job yet: step 1, nothing else opens; New job's own Create job;
  - `composing` (stage `files`): 1; primary Continue to review (`start_review`, then the check);
  - `reviewing` (stage `check`): 1, 2; primary Start upload, Back to 1; step 1 has Edit
    selection while the backend allows `edit_batch` (until the upload starts, Q38: saving the
    edited selection moves the job back to step 1, and the GUI goes on to its check at once);
  - `uploading` with files back in review (stage `check`): 1r, 2; primary Resume upload;
  - `uploading` (stage `upload`): 1r, 2r, 3; Resume upload unless this window uploads the job
    (then none: Stop is on the left); Back to 2; step 2 (its check, after a stop or after files
    came back and were checked again) has Resume upload too, not Next;
  - `ready` (stage `transcription`): 1r to 3r, 4, and 5 while `subtitles_ready`; primary Start
    transcription... (the start dialog), or Open the run while a live run covers the job, or
    Start transcription... disabled with a hint while the job `waits_for_current_run`; Back to 3;
  - `transcribed` (stage `download`): every step; primary Download (step 5's page);
  - `downloaded`, `cleaned`, removed from the cloud (stage `done`): every step, landing on 5;
  - adopted: steps 2 and 3 happened on another computer and do not open; step 5 opens from the
    start (the user adopted the job with Download, so it lands there, also before the cloud
    check read its results); hidden: as its phase.
  - A step before the current one has Next (the next step that opens) as its primary, a step
    after it none; step 5, the download page, has Download whenever the job allows a download
    (`plan_download`: also a `ready` job's subtitles so far, and a finished job's again; Q45),
    enabled once the plan of the page's choices shows without errors (the hint line says what it
    waits for). Back is the nearest step before the shown one that opens. Checked against the
    code, the plan's table changed in three places: a composing job's step 2 does not open from
    the step bar (its primary does it, Q31: a navigation starts no request that changes the
    job); a retry job's step 2 opens read only like any other (the summary does not say that a
    job is a retry); results' maintenance buttons show on step 4 too (a `ready` retry job can
    only be cleaned up there, its step 5 not opening yet).
  - Q39: Create job (and Save selection of an edited job) sends `start_review` after the save
    and opens the job's step 2, which checks the files; a user who left the new job meanwhile
    is not taken there (the job stays at step 1).
  - `gui/jobs/navigator.py` (Qt-free): every way to a step is `open_step(batch_id, step)` (""
    for the current step; `open_job` is "", `open_review` is the check; the Cloud page's
    Download subtitles..., an adopted job and a job's plain Download open step 5): the step
    titles, the navigation, Back, Next, the primaries. A step asked for before the job's summary loaded, or
    one the summary shown so far cannot open (the job just moved on), opens once the next
    summary arrives, else the job's current step. Opening the step already shown changes
    nothing unless the user left the job page meanwhile: then it is an entry again, and entering
    the check checks the files again (T6; the probe cache makes unchanged files instant).
  - After `run_upload` answered, the page moves on by itself only while the user still looks at
    that job's step 3 (Q41): it loads the job and opens its current step by that summary (step 4
    when it is ready, 5 when it only extracted subtitles, 2 when files went back to review); a
    load that fails gives the request up. Another job's upload, the user on another step or
    page, or a deleted job move nothing. The upload's progress repaints step 3 only; the step
    header and the rows change when the upload starts or stops. No step moves on by itself after
    step 4 (results can take hours); its primary changes instead.
  - The action row (`gui/action_bar.py`; T2, T5): Back on the left, the page's own buttons, a
    gap, the destructive ones (Delete, the cleanups), a stretch, and at most one `PrimaryButton`,
    the rightmost widget; a line above says what a disabled primary waits for. A group's
    buttons are rebuilt only when their keys or texts change (a click during a reload lands).
- **Jobs** (`gui/jobs/`; Qt-free `constants.py`, `display.py`, `commands.py`, `viewmodel.py`,
  `navigator.py`; widgets `widgets.py`, `list_view.py`, `header.py`, `details.py`, `job_page.py`,
  `view.py`; `install.py`). The Jobs page is a list and a job page; the job stays open while the
  list shows (its entries stay in the navigation) and closes when it is deleted.
  - The list sends `list_batches` (backend order, newest first; "Show hidden jobs" sets
    `include_hidden`) at start-up (slot `batches`) and on every `batches_changed`; each row
    shows the creation time (local), name, id, stage, phase, file and transcription counts,
    languages and labels; Open or a double click emits `open_job`; Hide or Show for the selected job. The
    selection is kept by batch id across reloads (cleared once the job is no longer listed),
    and the table is rebuilt only when its rows changed.
  - The job page (`open_step`, `open_job`) is one job at one of its steps: the job's header,
    and the page of the step shown: the job's table for steps 1 and 4 (`JobDetailsView`; step 1
    the files and their state, step 4 the transcriptions' status), the check (`ReviewPage`)
    and the upload (`UploadPage`), which the review area adds, and the download
    (`DownloadStepPage`, whose Results tab is the same table with the Retry tick boxes), which
    the download area adds. It sends `get_batch` and reloads on `batches_changed` naming its job
    (or any job); it shows the job's name in a field with Rename (`NameLine`, M8.13: Rename or
    Enter sends `rename_batch` while the typed name differs from the shown one and makes a
    request, `commands.rename_request`; an empty name gives the default back; a reload keeps a
    name being typed until the backend stored it, also one typed while another was sent, and
    opening a job starts afresh; the answer emits `batches_changed`), the id and the creation
    time, the step header, the phase, counts, languages and labels, and one
    row per transcription: file, language, kind, status, the reason of a failure (the catalog
    text of `result_error_code`, else the worker's own `result_error`), the file's phase and
    problem, its path. A careful-advised transcription's reason is what repeats most ("“blah”
    repeats 8 times in a row at 12:34", "and 2 more places"; or "The text repeats itself"), its
    kind reads "Transcription (careful)" for a careful job, and the header adds a note when
    `careful_advised_jobs` is above 0 (how many, that it may be a transcription error or real
    speech; while `create_retry_batch` is allowed also to tick them for Retry ticked files, at
    about three times the GPU time, and to download the retry job with overwriting).
    Transcriptions marked `flagged` or `careful_advised` are bold; while `create_retry_batch` is
    allowed each has a Retry tick box: a failed or no-speech one starts ticked, a careful-advised
    one unticked, so a careful retry at about three times the cost is always a choice (a reload
    keeps the user's ticks).
  - The buttons come from `actions` (`ACTION_BUTTONS`): each step shows the flow's Back and
    primary (Continue to review, Download; §"Job flow") and the buttons of its step
    (`STEP_BUTTONS`; requirements Q48): steps 1 and 2 Delete (apart, destructive, on the left),
    step 1 also Edit selection; step 4 the results' and a plain Download (to step 5); step 5 the
    results' (Retry ticked files, Hide, Show, and apart, destructive, Delete audio / everything
    from the cloud and "Repeat cleanup" for the scope `cleanup_pending` names). The job page
    gives a step page another area adds its buttons (`StepPage.show_job_buttons`: the
    destructive ones, and on step 5 the others too). Edit selection, Download (`open_step` to
    step 5), Retry (`retry_jobs` with the ticked jobs; disabled while
    none is ticked) and the cleanups (`clean_up` with the scope) only emit their signal. Hide,
    Show, Delete and Continue to review are sent by `JobCommands` (one at a time per job):
    Delete asks the backend's confirmation and, confirmed, closes the job and opens the list;
    Continue to review sends `start_review` and emits `open_review`; each change emits
    `batches_changed`. A load error shows in the page with Retry; an action's error opens the
    error dialog. The list's Hide and Show are plain buttons.
- **New job** (`gui/selection/`, step 1 of a job; Qt-free `constants.py`, `tree.py`,
  `marks.py`, `changes.py`, `choices.py`, `scanning.py`, `ticks.py`, `filters.py`, `targets.py`,
  `saving.py`, `editing.py`, `display.py`, `rows.py`, `viewmodel.py`; Qt `models.py`,
  `widgets.py`, `view.py`, `install.py`).
  - Settings: its own `get_settings` at start-up (slot `settings`, after the Settings area's
    load: read-only and without the database; the Settings area owns the form, New job only
    reads the scan options and the languages) and on `settings_changed`; a scan
    takes its extensions and `include_hidden` from them (the request's defaults until they
    answered), the language choosers offer the enabled languages in the user's order (plus a
    reopened job's other languages). A failed load shows in the page with Retry.
  - Folder: Choose folder (the system dialog, native separators) opens at the folder shown,
    else at the folder last chosen (`get_recent_folder`, requirements T1; a folder that is gone
    answers null and the dialog opens where it opens by default; asked off the UI thread, and the
    picker opens only while New job still shows; `discovery/recent.py` writes the file in the
    data folder atomically and durably); the chosen folder is sent as `scan_tree` with
    `remember` (the backend keeps it once the scan succeeded, a failed write only logged) on the scan
    pool on a `latest` channel; the page shows "Scanning… N media files found so far" from the
    progress events, Stop scan cancels it (shown as stopped, not failed), Scan again repeats
    it with the same options and keeps the selection; another folder starts an empty one.
  - Tree: `SelectionTreeModel`, a lazy `QAbstractItemModel` over `ScanIndex` (one pass over
    the flat response: each folder's child folders, its first file and file count; a node is a
    folder's index, files follow the folders), so rows, parents and cells are looked up only
    for what the view shows (`QTreeView` with uniform row heights). The top row is the scan
    root (its whole path), folders before files, in the scan's order. Columns: name with the
    tick box, the subtitles the file already has (its sidecars' languages, forced ones marked,
    "unknown language"; the tooltip lists the subtitle files), kind, size, and the languages a
    selected file is transcribed into. A new scan resets the model. After a preview, a match or
    a language change the model compares a snapshot of what its cells show (`changes.py`: the
    preview's marks, the clicks waiting for an answer, the matches, the languages) and emits one
    `dataChanged` range per folder holding a changed row (a language change only the target
    column of the selected files), so a click costs what it changed, not the tree's size;
    turning the filters on or off, which can dim any row, emits one `layoutChanged`.
  - Selection: each click on a tick box appends one operation and sends `preview_selection`
    with every operation and the scan's `scan_id` on the short pool, on a `latest` channel.
    Tick boxes, partial folders and totals come only from the latest answer; until it arrives,
    the clicked row shows what the click asked for, so a quick second click undoes the first.
    Whether a click includes or excludes: a click still waiting for its answer decides by what
    it asked for; under active filters whose own matches on this scan have answered, a folder
    click looks at the files below it the filters match (`ScanIndex.files_below`, a contiguous
    range): `exclude` when all of them are selected, else `include`, since the operation only
    reaches those files; otherwise a row with nothing selected is included and any other (ticked or partly)
    excluded. Another folder (or a reopened job) drops a preview still on its way. A folder's
    operation carries the filters active then; a file's carries none (an explicit file click
    always selects that file). Clear selection drops every operation. The warnings listed are
    the latest preview's (which start with the scan's), the scan's before it answered.
  - Filters (media kind; subtitle languages with all / any / missing one; name starts with,
    ends with, contains, regular expression, applied 300 ms after the last keystroke) become
    the request's `SelectionFilter`; its own validation refuses a bad regular expression,
    which is shown, and folder ticks wait until it is fixed. While a filter is active, a
    preview of one `include` of the scan root with it (its own `latest` key) tells which files
    match: the others, and folders without a match, are dimmed. Matches belong to their filters
    and their scan: another folder is not dimmed until its own answer arrives (a new scan of
    the same folder keeps the dimming meanwhile).
  - Languages: the job's target languages (none ticked at first; the spoken language is the
    user's choice); a file selected in the tree can have its own ("Same as the job" unticked),
    sent as `item_languages` only for files the latest preview selected (kept for the others
    in case they are ticked again). Unticking "Same as the job" with no job language leaves the
    box unticked until the file's own language is ticked.
  - Careful mode: "Careful transcription for every file" under the job's languages
    (`careful`), and "Careful transcription" in the selected file's panel (`careful_paths`,
    only files the latest preview selected; ticked and fixed while every file is careful). Both
    carry a tooltip on when it is worth it (hard audio: music, noise, long silences, or files a
    finished job's page advises; about three times the GPU time and cost; normal mode for most
    files). The target column shows ", careful" for such a file; `targets.py` `CarefulChoice`
    keeps the choices (a file's own one is kept while it is unticked), and Edit selection
    restores them from the stored composition, which keeps `careful_paths` and `item_languages`
    as the scan spells the files.
  - Create job sends `create_batch`, then `start_review`, and opens the job's check (Q39; one
    at a time; enabled once a folder is scanned, a file is selected, the preview has answered
    without an error and a language is chosen, otherwise a hint says what is missing or
    "Updating the selection…"); the
    `existing_languages` confirmation goes through the generic dialog; a created job emits
    `batches_changed`, the page starts a new job on the same folder with the same languages,
    and `start_review` follows on the same channel; its answer emits `batches_changed` and
    `open_step(batch_id, "check")`, unless the user left the new job meanwhile (chose a folder,
    started a new job, edits another one). A failed `start_review` opens the job at step 1
    (`open_step(batch_id, "files")`, unless the user left) under the error dialog (Retry sends
    it again and goes on to the check). A create or save answered after the user left sends no
    `start_review`: that job stays at step 1.
  - Edit selection (`edit_selection`, the shell's handler): the page shows itself and sends
    `get_batch`; the stored composition gives the scan (its own options), the operations, the
    languages and each file's own languages; a job without one starts from an empty selection
    on its scan root with the settings' options and the job's languages. The step header shows
    the job's stage; "Save selection" sends `edit_batch` (also for a job in review, Q38: the
    backend moves it back to `composing` and keeps the choices of files still selected), then
    `start_review` as Create job does, and opens the job's check. A check of the job the user
    left still holds its lock until it answers, so the save waits for it
    (`GuiContext.after_release`, the check page's `SerialSender.after_release`, which counts
    every request of the page that names the job and runs its callbacks even when an answer's
    handler or another callback fails). "Start a new job instead", `open_new_job` and choosing
    a folder go back to a new job (on that folder, with an empty selection). Leaving the edit
    (or a new job's folder) drops a load of the job still on its way, and a create or save sent
    before (also its retry from the error dialog) and answered later only emits
    `batches_changed`. A Save still waiting for the check was never sent: when the user drops
    the selection (Start a new job instead, choosing another folder, Edit selection of a job)
    it is dropped with it, so the page is free at once. Choosing the folder already shown keeps
    the selection and a create in flight for it. Scans run on the scan pool and previews on the
    short pool, so New job works while uploads fill the long pool.
- **Cloud** (`gui/cloud/`; Qt-free `constants.py`, `ports.py` (the `Timer` and clock ports,
  the outlet, the run panel's links), `display.py`, `clock.py`, `plan_display.py`, `gpu_display.py`, `commands.py`,
  `runs.py`, `poll.py`, `run_actions.py`, `machines.py`, `start_form.py`, `start_planning.py`, `start.py`,
  `status.py`, `area.py`; Qt `startup.py`, `timers.py`, `run_panel.py`, `download_step.py`, `sections.py`,
  `plan_section.py`, `start_options.py`, `start_view.py`, `status_view.py`,
  `view.py`, `outlet.py`, `install.py`). The Cloud page shows the check and key banners above
  one of its sections (M8.15, requirements T11, Q43): the current run (Cloud's own navigation
  entry), Earlier runs, Other computers' jobs (the download area's) and Cloud machines (entries
  below Cloud; `open_cloud(section)` shows one, `CloudPage.show_section`); the status bar line
  and the start dialog belong to the area too.
  - What the page shows is the run list (`list_runs`, database only, latest-wins channel, so
    only the last load sent is shown): the run that is not final, else the last run with its
    outcome; it loads at start-up (slot `runs`), after every check and every action that
    changes a run, and on `runs_changed` from another part. The current run shows its stage,
    Runpod's pod status, the worker's state, the file and job it transcribes (the job a link
    to its page), done/total, a progress bar (`progress_fraction`), the remaining time counted
    down each second to `estimated_finish_at` ("Finishing" at 0, never negative; "about …
    left (estimate)" while `remaining_measured` is false, T13), elapsed time
    and cost so far counted on each second from the pod's creation while the run is not final
    (M8.8, `clock_texts`: the backend's rule in `runs/elapsed.py` over the response's
    `pod_created_at` and `price_per_hour_usd`, never below the stored values; to the end once
    final; `clock.py` `RunClock` keeps, per run, the largest value shown, so the values do not step back
    once when the run turns final with an `ended_at` before the last tick, while the history
    shows the stored ones), the deadline, the last check's time,
    the outcome, the worker's error and a deadline stop's `stop_error`; a kept worker log opens
    with the system's viewer. The GPUs (plans/secure-gpus.md §5a, §7): the GPU the machine got
    with its price per hour ("RTX A5000, 0.27 USD per hour"; `gpu_name`,
    `price_per_hour_usd`), while waiting on several GPU types the stage reads "Waiting for a
    machine: queued on 3 GPU types (…)" (`queued_gpu_names`, `i18n/queued_texts.py`), and one
    line per GPU that failed before any machine took the run ("RTX PRO 4500 failed its GPU
    self-test."; `failed_gpus`). A final run shows nothing live (the backend leaves out its pod
    status and current job, and a worker that had not reported its end shows "Stopped before its
    end"). When it lists `downloadable_batches`, **Download subtitles...** (`download_step.py`,
    the next step; Start transcription is plain meanwhile) opens the job's step 5, its download
    (`open_step(batch_id, "download")`: the same `plan_download`/`run_download`), one
    job at a click, several from a menu naming each by its creation time (local), files and languages
    (their names in the language of the texts)
    (`download_display.py`; M8.8; the architect: "after this, there should be a download
    step"). A stop that succeeded is followed by a plain check (`refresh_now(full=False)`: as a
    timed check, no `recheck`, the interval unchanged): only a check records the results written
    before the stop, which the step needs. A `batches_changed` naming a job the current
    run offers (a download placed it) reloads the run list, so the step goes once nothing is
    left to place (a final run's reload emits nothing, so it cannot loop).
  - The poll (`poll.py`): while the list holds a run that is not final, right after a
    launch, or while the last check said that results are awaited (`awaiting_results`),
    `refresh_status` every `REFRESH_INTERVAL_S` (300 s) on the `poll` pool and a
    single-flight channel; a tick is skipped while one is queued or running ("Waiting to check
    the cloud" / "Checking the cloud"); the timer stops once a load holds only final runs and
    no results are awaited.
    "Refresh now" checks at once and restarts the interval. The start-up check and "Refresh
    now" send `recheck` (§3.9 "A batch removed from the cloud"); the timer's checks do
    not. A check's `runs_busy`,
    `state_busy` or `cloud_unreachable` shows as "Last updated <time>; retrying at the next
    check", another error in the page's banner with its fix and as a status bar link, never as
    a dialog. Each check
    reloads the run list (even a failed one) and emits `runs_changed`, and `batches_changed`
    for the batches it reported. A run that turns final flashes the window in the task bar
    (`QApplication.alert`) and emits `batches_changed` for its covered batches. The timer is a
    port (`QtTimer`; tests fire a manual one), so no test sleeps.
  - Start-up (`startup.py`): `credentials_status` tells whether a Runpod key is set
    (`key.py`, `RunpodKey`, from the response's `runpod_key_set`; asked again each time the
    page is shown; a check in flight, such as the page's, answers for the start-up step too,
    which waits for it); with one (or when that is not known, or the keyring failed while
    reading) `reconcile_cloud` runs (slot
    `reconcile`); `refresh_status` (slot `refresh`) runs with or without it (§3.9 "Roles").
    Without the key (R2-only) the page shows a banner with the reason and "Open accounts";
    Start transcription, Stop and Cancel and the machines check are disabled with the hint
    "Needs a Runpod API key on this computer.". With a key, the slot `reconcile` also sends
    `check_runpod_key` without waiting for it (`gui/runpod_access.py` `RunpodAccess`, shared
    through `GuiContext.runpod_access` with Settings, and probed again after a Runpod key is
    stored): a read-only key is watch-only mode, where the banner says what the key allows (the
    state, the machines, progress, elapsed time and cost) and that start and stop need a key
    with write permission, and Start, Stop, Cancel and the machines' stops are disabled with
    "Needs a Runpod API key with write permission; this computer's key is read-only." (the
    machines check stays; a machine needing attention says that a computer with such a key can
    stop it, never to stop it). Until the probe answers, or when it fails, nothing is disabled
    (the backend refuses a write itself), and each showing of the page probes again while the
    access is not known; a machines check's error is not shown while
    the key is known to be missing (`CloudModels.machines_error`). The poll also runs while the last check's
    `awaiting_results` is true, without a run of this computer; `batches_changed` (an upload,
    an adoption) starts a stopped poll and owes it a check, so until a check answers a load of
    the run list does not stop it (a check answers for the changes made before it was sent, by
    success or by an error the next tick would only repeat; a retrying error or a cancel settles
    nothing) (the Cloud area's own signals for its runs, launched, stopped
    or ended, owe none: `gui/cloud/runs.py` `emit_ended`); Refresh now during a check checks once more
    after it. The settings area registers first, so in the slot `reconcile` its `cloud_setup_status` comes
    before the machines check. The cloud area asks `credentials_status` itself (a local read)
    instead of reading the settings area's view-model, so the areas stay independent.
  - Stop and Cancel (Q34; `run_actions.py`): "Stop waiting" (Q34's Cancel, named apart from
    the confirmation dialog's own Cancel) while the stage is one of `WAITING_RUN_STAGES`
    (`launching`, `waiting`; `runs/constants.py`, shared with the question's text), "Stop"
    afterwards; both send `cancel_worker`, whose backend confirmation the generic dialog shows
    without its details table (`confirmation_view(..., with_details=False)`; the question
    names what it stops; the same for the machines' stops and the adoption); Stop runs on the
    `short` pool, so a full `long` pool never delays it. Every answer of a stop except a
    declined question and `cancelled` reloads the run list, a failed one too (it may have
    changed the run before it failed). Start transcription is disabled while
    the shown run is not final. Closing the window never stops a run: the shell reads
    `GuiContext.run_active` (the run list's) when asked, so the close question adds its cloud
    note.
  - The start dialog (`start_planning.py`, `start.py`, `start_view.py`, `plan_section.py`,
    `start_options.py`; no step header, D13; as large as its plan asks, `gui/fitting.py`):
    Start transcription... on the Cloud page and step 4's primary (`start_transcription`) open
    it; opening it reads the GPUs checked at the last start (`get_recent_gpus`; a failed read
    is logged and plans with the cheapest only), then plans with them (`plan_launch`; both on
    one latest-wins channel); it shows the transcriptions, jobs, audio length, the cost range
    across the checked GPUs ("Estimated cost with the checked GPUs: …"; the fallback price's
    note once), the time limit, one row per job (this computer's or another computer's; the
    latter with "Delete from cloud", which only emits `delete_unknown_batch`;
    `plan_invalidated` plans again while it is open), and the objects the machine skips.
  - The start dialog's GPUs (plans/secure-gpus.md §7, part A4; display data Qt-free in
    `gpu_display.py`): a grid with one row per `gpu_options` entry in the plan's order (the
    cheapest per 100 h of audio first): a box with the GPU's name (its accessible name too),
    its memory, its price per hour, "100 h of audio ≈ …" with the speed's mark (none for
    `measured`, "*" for `article`, "(rough)" for `derived`) and "These jobs: … to …" (the
    option's `cost`). Below the grid, a line for each mark shown, then "Ordered by the cost of
    100 h of audio; the cheapest is always used." and "The machine starts on the first free GPU
    from the top; if none is free, it waits for all the checked GPUs and takes the first that
    frees up.". The `required` row (the cheapest) is checked and disabled ("The cheapest GPU is
    always used."). A box's click plans again with the checked ids in the plan's order
    (`gpu_types`); the grid is rebuilt only when the GPUs or the required one change, so a
    click keeps its box. The boxes, the wait and test mode are disabled while launching.
  - The wait for a machine is a spin box of whole hours within the plan's `WaitBounds` (1 to
    24; the default 1 h; architect, 2026-11-30; the backend keeps seconds); test mode is under
    "Advanced" and plans again (its fingerprint differs). Start sends `launch_worker` with the
    wait, test mode, the checked GPUs (the cheapest included), `remember` and the plan's
    fingerprint; a changed plan comes back as `needs_confirmation`, whose plan (details) the
    dialog shows with "The work or the GPUs changed since you saw it" and whose `set_to` the
    next Start confirms. A `needs_confirmation` whose only confirmation is the cost question
    (`launch_gpu_cost`, a checked GPU more than 30% above the cheapest) opens a question box
    over the dialog with its text: "Start anyway" sends the same launch again with
    `confirm_gpu_cost` (its `set_to`); "Back" (the default) and Escape keep the dialog;
    closing the dialog closes it, starting nothing. A new plan meanwhile closes the question
    unanswered. Nothing remembers the answer; the next Start asks again. A box keeps the
    user's tick while its plan is on its way, and Start waits after a failed plan until Retry
    planned again. Errors
    (`cleanup_pending` with "Open the job", `run_active`, cloud errors) show in the dialog with
    their fix and Retry, which sends the failed request again (the plan or the launch); a fix
    that opens a page closes the dialog first. Start is disabled while the plan has nothing to
    transcribe, while a Start is in flight, and while a listed run is not final (with a hint;
    `plan_launch` has no run check, and the backend would refuse the launch with
    `run_active`). The dialog may be closed while the machine starts: the launch's answer
    still reaches the run list (and starts the poll); a changed plan answered then reopens the
    dialog by itself with that plan (the model's `reopened`; nothing started, and the user
    meant to start; there Start is not the default button and Close has the focus, so a stray
    Enter closes the dialog and starts nothing), an error opens the error dialog; a dialog
    closed again after that is reopened the same way. A dialog the user opened again shows a
    note while an earlier opening's Start is in flight, and when it answers (started: "the
    Cloud page shows it", and it plans again; a changed plan: it plans again); that answer
    never closes it. "Delete from cloud"
    emits its signal after the click returns, and the table is rebuilt only when a row
    changed.
  - Cloud machines (`machines.py`, its own section): `reconcile_cloud` at start-up and on Check; each entry's
    kind, name, Runpod status, run and role (current run's, or left over; past its time
    limit). A straggler or an overdue entry has Terminate (`terminate_pod`) or Cancel
    (`cancel_queued_pod`, labelled "Stop waiting"), each asked through the backend's
    confirmation, then checked again, also after a failed stop. A check asked for while one is
    in flight is sent again once that one answered.
    `attention` shows a banner with "Show cloud machines" (`open_cloud("machines")`; not shown
    over the machines themselves) and a status bar link; a failed check shows the page's banner
    with Retry.
  - Earlier runs (the run history, its own section): the listed runs with start, run id, stage, outcome (with
    a line per GPU that failed), elapsed time and cost (to the end, else the last check), test mode, and the
    row's buttons in one action cell: **Worker log** (the kept worker log) and **GPU report** (Q49: the
    run's kept GPU reports, `gpu_reports`, each opened with the system's viewer). The action column shows
    while a listed run has either.
  - Status bar line (`status.py`, `status_view.py`; a permanent widget of the window's status
    bar): the run that is not final (stage and countdown; to the Cloud page), a machine needing
    attention (to the cloud machines), a failed cloud check (of the machines, or of the runs
    unless it is retrying), as links; run and machine changes repaint it at once. The jobs' long
    steps are not listed there (requirements Q46: they show in the activity panel and on their
    step pages).
  - Decisions: the GUI's tables share `gui/tables.py` (§3.1 "Tables"); the start dialog is
    reached from the Cloud page and from step 4 of a job (a launch covers every uploaded job,
    so it is the same dialog).
- **Download** (`gui/download/`; Qt-free `constants.py`, `form.py`, `display.py`,
  `loading.py`, `export.py`, `long_paths.py`, `running.py`, `viewmodel.py`, `state.py`; widgets `panels.py`,
  `results.py`, `widgets.py`, `job_view.py`, `view.py`; file dialogs behind the `FileChooser`
  port in `chooser.py`; `outlet.py` with the Qt `Deferral`; `install.py`). The download is the
  job page's step 5 (`DownloadStepPage`, M8.15, requirements Q45; the dialog of earlier
  versions is gone): `open_step(batch_id, "download")` shows it. Two tabs: Download subtitles
  (one view per job, `job_view.py`, kept with its view-model while the window lives, so a job's
  choices stay when the user comes back; a deleted job's view goes, `StepPage.forget_job`; a
  view made for the step loads at once, also when the step was not entered) and Results (the
  job's transcriptions with the Retry tick boxes). The action row has Back, Retry ticked files
  and Hide or Show, apart the cleanups, and the primary Download, enabled only for a plan of
  the current choices without errors (its hint line says what it waits for: a choice, the plan,
  a running download).
  - Jobs of other computers (`others.py`, `others_display.py`, `others_table.py`,
    `others_view.py`; §3.9 "Adoption"): the Cloud page's section Other computers' jobs (an
    entry below Cloud), added by the download area through `CloudPage.add_section` (Tab reaches
    it after the banners). "Look in the cloud" sends `list_cloud_batches` (latest wins; only
    when asked) and lists the jobs with `known` false (files, audio length, state) in a table
    view over a Qt
    model (`others_table.py`; nothing is built per row, and a new list keeps the selected job
    selected). One Download (or a double-click on a row) acts on the selected job; it is
    disabled with a hint while no job is selected or the selected one is being adopted. It sends
    `adopt_cloud_batch` (exclusive per job), whose confirmation the generic dialog shows without
    its details table. Once adopted, the jobs reload (`batches_changed`), its step 5 opens
    (`open_step`), the Cloud page checks the cloud (`check_now`) and the list loads
    again; until a list succeeds, the adopted job's row counts as adopting (its Download stays
    disabled, so a second click cannot hit `batch_exists`). An error opens the error dialog
    (Retry re-sends) and also reloads the list.
  - The first opening loads `get_settings` and `get_batch` side by side and, once both
    answered, pre-fills the choices from the placement defaults (strategy, output folder,
    folder count, overwrite), with `mirror` for an adopted job (`BatchSummary.adopted`; its
    originals are on another computer, so `next_to_media` is refused); only then does it plan.
    If that `get_batch` failed, the first batch summary that loads later (a plan's, or Retry's
    `get_batch`) still sets `mirror` for an adopted job; a strategy the user chose meanwhile
    stays, also the one already shown (the box's `activated`). A batch that loads clears the
    error of a failed batch load; a plan's error stays until a plan loads or the choices make
    none (a hint instead). A reload stays consistent with an executor that answers at once (a
    batch or plan answer that changes the choices reloads them; no second plan is sent). Every
    later opening loads `get_batch` (the stage) and the plan. A settings answer that arrives
    after the user changed a choice pre-fills nothing (the job's `mirror` still applies unless
    the user chose a strategy); a `batches_changed` for the job before the pre-fill is
    remembered (so is a reopening then, since a hidden dialog hears no change), and the pre-fill
    then loads `get_batch` again with its plan. Each change of a choice sends the plan again on
    a `latest` channel: `plan_download` for a strategy, the `check_only` import for a custom
    plan (on the `short` pool: the bridge picks a pool by request, `pool_for`); folder count
    steps and level ticks wait `PLAN_DELAY_MS` (250 ms) for the next one. A plan of choices
    changed since is cancelled (`plan_download` and a checked import stop at their next file
    system question) and its answer ignored. A choice the request needs but lacks (an output
    folder, an imported plan, a folder level) shows a hint instead of the table and sends
    nothing; `next_to_media` sends no output folder. A plan's rows, errors and summary are built
    once, when it arrives; a hidden page does not repaint and refreshes when shown.
  - The folders kept in the name: the closest ones (`folder_count`) or chosen levels
    (`folder_levels`), offered from `PlanDownloadResponse.folder_levels` (§3.5), each with
    some of its folder names. With levels chosen but none ticked the plan is still asked
    for, only to list the levels.
  - The plan table shows each job's file, language, target name and folder, what happens
    (planned outcome; `not_finished` is "Not finished yet", `skip_folder_missing` "the
    original folder was not found") and the rename reasons; a summary line counts them (the
    placed count always, the others when there are some). Plan
    errors are listed from the catalog; Download is enabled only for a plan of the current
    choices without errors. Next to them, Windows' long paths (`long_paths.py`, §3.5 "Long
    paths"): "Enable long paths" while the plan's `path_too_long` errors report them off, a
    restart note once they are on; the view holds the request's switch (`LongPathsSwitch`).
  - Download runs `run_download` (or `import_custom_plan` without `check_only`) as an
    activity keyed by the job (`running.py`), so it shows on the page with Cancel, Resume (the
    same request) and Details, and in the activity panel while the page does not show it (Q46).
    A `needs_confirmation` answer (files would be replaced) removes the entry and asks; Confirm
    starts the confirmed request; Details opens the error dialog.
    Any answer of a download emits `batches_changed` (outcomes may have been recorded) and
    reloads the job's view once (it ignores its own signal), which then shows the last download's
    counts and its `failures`, each with the catalog text of its code; a download with
    failures also says so in the status bar, and its activity row says "Finished, N not
    placed" (naming the step that lists them) until dismissed, so a user who was elsewhere
    still learns it; the page's own status stays "Finished" above its list of failures. No
    button is a default button, so Enter in the output folder only ends the typing.
  - Custom: Export plan (save-file dialog → `export_custom_plan` with `path`), Import plan
    (open-file dialog → the `check_only` import; its problems listed per plan error), Check
    again after more edits, then Download. A load error shows above the plan with a Retry
    that loads again; an export error shows with the custom plan, with a Retry that exports
    to the same file, and is forgotten when a new export starts or the strategy changes.
- **Retry and cleanup** (`gui/cleanup/`; Qt-free `constants.py`, `display.py`, `panel.py`,
  `retry.py`, `viewmodel.py`, `area.py`; Qt `view.py`, `install.py`; no page of its own): the
  handlers of `retry_jobs`, `clean_up` and `delete_unknown_batch`. `install.py` gives them to a
  `CleanupHub` (a `QObject` child of the window) and connects the hub's methods, so the
  window owns them and PySide drops the connections with it; the outlet holds the window only
  weakly, so nothing keeps a closed window and its context alive.
  - Each request runs in the activity panel under one key per job (`("cleanup", batch_id)`), so
    a retry and a cleanup of one job never run at once; a second one is refused with a status
    bar note.
  - Retry: `create_retry_batch` with the ticked jobs; the panel shows the copy (`upload_item`
    progress), Cancel and Resume (re-sending resumes the same retry job). Its answer emits
    `batches_changed` with the source and the retry job and opens the retry job. An error stays
    in the panel with the catalog text (`audio_deleted`: the audio was deleted since the page
    showed Retry) and reloads every job (`batches_changed(())`).
  - Cleanup (audio only, everything, the repeat of a `cleanup_pending` one, another computer's
    job): `cleanup_cloud` is sent first without a confirmation, titled "Checking the cleanup of
    job …" in the panel; its `needs_confirmation` opens the cleanup question (`CleanupDialog`): a
    heading naming the job and what is deleted, each confirmation's catalog text (the codes of
    `WARNING_CONFIRMATIONS`, today `cleanup_not_downloaded`, in bold), "This cannot be undone.",
    an accept button that names the deletion (Delete audio, Delete everything, Delete from the
    cloud) and Cancel as the default button with the focus, so Enter never deletes. What is
    deleted (heading, button, the panel title once confirmed, and `plan_invalidated` instead of
    `batches_changed`) comes from the confirmation codes (`cleanup_unknown_batch`,
    `cleanup_everything`, `cleanup_audio`); a later round without such a code keeps the earlier
    round's, and the signal decides only without any. When the codes and the signal disagree,
    the deletes emit both `plan_invalidated` and `batches_changed`. The question opens over
    the modal dialog in use (the start dialog), else over the window, and is deleted once
    closed. The checking entry leaves the panel (nothing was deleted). Confirm re-sends the
    request with each `set_to`; the deletes ("Deleting …") run in the panel with progress,
    Cancel and Resume. Every answer of the confirmed request (a stopped or failed one may have
    deleted some, or left `cleanup_pending`) emits `batches_changed` with the job, or for
    another computer's job `plan_invalidated`, so the start dialog plans again. A refusal of the
    unconfirmed request opens the error dialog over the dialog in use, like the question (its
    `app_busy` Retry re-sends it); `retry_copying` gets "Open the retry job" (its
    `retry_batch_id`). A refusal of the confirmed one stays in the panel, the same fix under
    Details.
  - Late answers: the handlers count the user's moves: the navigation signals
    (`NAVIGATION_SIGNALS` in `gui/signals.py`, next to `ACTION_SIGNALS`; a new one goes there),
    the navigation list's row, the Jobs page's stack (choosing the Jobs entry switches it without a signal)
    and the start dialog opened (by the program; a restored minimized window is not a move) or
    closed. A question or a refusal that answers after a move
    opens nothing (a note: nothing was deleted); a retry that answers after one does not open
    its job (a note says it is on the Jobs page). A re-send from the error dialog keeps the
    count of the original request.
  - Decisions: the cleanup has its own question instead of the generic confirmation dialog (that
    one makes Confirm the default button and lists the raw details); the unconfirmed request
    runs in the panel too, so it shows (and can be cancelled) while the long pool is full.
- **Check** (`gui/review/`, step 2 of a job; Qt-free `constants.py`, `options.py`,
  `draft.py`, `folders.py`, `sender.py`, `loading.py`, `index.py`, `editing.py`, `commands.py`,
  `uploads.py`, `viewmodel.py`, `display.py`, `status.py`; Qt `table.py`, `widgets.py`,
  `header.py`, `view.py`, `install.py`). The page is step 2 of the job page (`open_review` and
  `open_step(batch_id, "check")` show it; every entry into it checks the files again, T6; a
  job's header names the job). `run_upload` (the bus signal) starts the upload without leaving
  the page it came from. The tables show only while they have rows (the status line above sums
  the check up: "49 files in review; every one is ready to upload").
  - Loads: `get_batch` (the step, the allowed actions, the folders), then `review_batch` only
    while the job allows it (else "No file of this job waits for review"), then `get_batch`
    again, since a probe can change what the job allows. The page shows the probe's progress
    with Stop checking (shown as stopped, not failed; Check again continues with the files not
    checked yet), "waiting" while the review is queued behind other calls, and a load error
    with Retry. A review still queued on its pool does not hold the job (a decision of the main
    session, not a product answer): choices stay open; Apply and Remove pre-empt it (it is taken
    off its queue, the action runs at once on the short pool, and the same review is queued again
    after it; actions always go before reviews still waiting); Upload drops it first (it would
    run first or meet the upload's lock) and shows the wait, and the end of the upload loads the
    review again. Whether a review started is read from its call's state, not only from its
    start signal. Apply's answer is shown at once (it is newer than nothing; a review still
    waiting replaces it later); files removed meanwhile show "Removed from the job" with no tick
    or choice, and the counts and hints leave them out until the next review.
  - One at a time: `review_batch`, `resolve_review` and `exclude_items` hold the job's lock
    (`batch_busy` is never waited for), so `SerialSender` sends them one after the other: a new
    review replaces a waiting one and cancels a running one (its answer is dropped), an action
    waits. A review is not sent while the job's upload runs (shown as waiting for it). Each open
    of a job and each filter change starts a new generation; answers of an older one, or about
    another job, are dropped (an Apply's still emits `batches_changed`), and a retry from the
    error dialog keeps its first send's generation. A hidden page cancels its review and sends
    nothing: a load asked for while it is hidden (`batches_changed`, the answer of an Apply or a
    Remove sent before) only marks it stale, and it loads once when shown again; only a call
    already in flight when it hid can still answer. Leaving it with choices not applied says so
    in the status bar (the job page's Upload ignores them).
  - Views: the filters (the job's languages as tick boxes, shared with New job; "All folders"
    or a folder below the job's folder that holds a file in review) go into the request's
    `filters`. Three tables: Embedded subtitles, Audio tracks (a row per file and language)
    and Needs attention (a row per file: its problem's catalog text, or the languages without a
    choice, or nothing to transcribe or extract). A row's combo box lists the choices of the
    transcription: transcribe each probed audio track (one "Transcribe" for an audio file or a
    single track) and extract each text subtitle stream; picture-based streams are only listed
    in the details ("transcribe only"). "Transcribe all shown" and "Extract all shown" choose
    for every row of the embedded-subtitle view the filters show, from the backend's
    `suggestions` (§3.3 "Views"), so a choice can be made per folder or per language.
  - Scale (tens of thousands of files): what a row shows that only a new review changes
    (`index.py`: file, folder, language, the choices with their labels, the stored choice,
    details; where each transcription and file is; each transcription's choices computed once
    and shared by the tables) is built once per review, the folder filter's choices only when the
    job's files change. Each table is a `QTableView` over a `QAbstractTableModel` (`table.py`) that reads a row's state (choice shown, status, tick)
    only when the view paints it, is reset only by a new review, and gets `dataChanged` only for
    the rows an edit changed (`EditSignal`); rows have a fixed height. The choice column has no
    widget per row: a delegate creates a combo box when a cell is edited (a click) and hands the
    chosen `ReviewChoice` itself to the view-model, so the mouse wheel cannot change a choice it
    passes over (the editor ignores the wheel; the folder filter's combo box takes it only while
    focused). An open editor is closed once choices cannot change, and a pick refused then is
    said in the status bar, never lost silently. A new review keeps the current row (by
    transcription) and the scroll position; the columns are sized to their contents only on a
    job's first load. Progress repaints touch only the status line, the buttons and the upload
    box.
  - Choices wait in a draft (per file and language, in the order made; choosing the stored
    choice again drops the change) until Apply choices (`resolve_review`); Discard changes drops
    them. Choices change only while nothing holds the job (a check, a save, its upload), so what
    is shown is the latest review (a review only queued does not hold it: the new review drops
    the choices it no longer lists or its files no longer allow, and files removed meanwhile
    cannot be chosen for); the filters are locked while choices wait ("Apply or discard
    your changes before changing the filters or uploading"), and a review that no longer lists a
    transcription (its file uploaded or removed meanwhile), or views that go away, drop its
    choice and tick, so Apply never sends a stale one. Removed files lose theirs at once. The views come from the answer when it is the page's current, unfiltered view, else
    they are loaded again (`resolve_review` answers unfiltered). Remove ticked files from the
    job sends `exclude_items` through its backend confirmation; Remove tick boxes are per file.
  - The action row (§"Job flow"): Back (step 1); Apply choices and Discard changes while
    choices wait, Remove ticked files while `exclude_items` is listed; the primary Start upload
    ("Resume upload" once the upload started and sent files back). The buttons are disabled
    while a check, a save or the job's upload runs, while choices wait for Apply, or while files
    need attention; the hint line says why. No button is a default or auto-default button, so a
    stray Enter starts nothing. The primary's precondition (`upload_ready`: the upload allowed,
    nothing waiting for Apply, nothing holding the job, no file needing attention, and this
    entry's check finished: `Loaded.checked`, cleared by each entry and each new check, set when
    it answered or when nothing can be checked; a queued or stopped check keeps the upload
    waiting, T6) is checked again when clicked (a refusal is said in the status bar); started, the job page shows step 3.
    Check again too. "Transcribe all shown" and "Extract all shown" are disabled while the
    embedded-subtitle view is empty.
  - Upload (`UploadTracker`): `run_upload` in the activity panel, one per job (a second start
    says "already running" in the status bar). The tracker follows its entries in the panel
    (each progress event comes with a change of the panel's view-model) and keeps, tagged with
    the call it came from (so a Resume shows only its own progress), the file being uploaded
    (`upload_file`), its phase (the latest of `extract_subtitle`, `convert_audio`, `copy_audio`
    and `upload_bytes`; a file's start or end ends it) and the files done (`upload_item`). The
    files back in review are named in the status bar. Every end (also a stop or a failure) emits
    `batches_changed`, which reloads the job page and the check (the files the upload sent back
    to review are probed again there; their choices stay when they probe the same).
  - Repaints: at most every `PROGRESS_REPAINT_MS`, only while the page is visible (repainted
    once when it shows again); the tracker tells only about the job that changed.
- **Upload** (`gui/upload/`, step 3 of a job, requirements T7, Q42; Qt-free `constants.py`,
  `display.py`; Qt `view.py`): line 1 "File 23 of 49: <name>" with a bar by files; line 2 the
  file's phase, "Extracting audio…", "Extracting subtitles…" or "Copying in the cloud…" with a
  busy bar, or "Uploading: 12 MB of 40 MB" with its bar; the lines keep their space while the
  upload runs. Once it ended: the outcome (ready, extracted only, files back to the check), a
  stop ("Stopped; continue any time.") or the error; without an upload in this session, that it
  can be resumed, or, for a job whose summary is past the upload, that the upload is complete. Stop and Details (an error) on the left; the flow's primary Resume upload on
  the right whenever the upload does not run. The conversion's progress measured from ffmpeg is
  a later backend change (Q42). Repaints at most every `PROGRESS_REPAINT_MS` while visible.
- **Writer lock**: the `database` start-up step sends `list_batches` (read-only) to take the
  lock. While another process holds it (`app_busy` from any response), a page that needs the
  database is replaced by a notice with Retry; Settings stays usable. A Retry that gets the
  lock emits `batches_changed(())` and `runs_changed` so pages reload.
- **Dialog sizes** (`gui/fitting.py`, requirements T12): the error and confirmation dialogs,
  the start dialog and the set-up wizard grow to their content's size hint on showing and after
  each layout change, within 90 % of the screen's available area and never below their least
  size, until the user resizes them by hand (a size the window system answers within
  `FIT_ANSWER_S` of an ask, no larger than the one asked in either side and within the screen,
  is its clamp, not the user's; the clock is injected); so they never ask the window system for a size
  below their minimum (Windows corrected that with `setGeometry` warnings).
- **Errors and confirmations**: one error dialog for every code (the catalog text of the code,
  the backend's message only for a code without an entry; collapsed Details with
  the code, the details as a key/value table and one table per detail that lists objects, "Open
  log folder"; `internal_error` adds "see the log"). `ERROR_FIXES` adds a button: credentials
  codes → Settings accounts, cloud setup codes → Settings cloud setup, `cleanup_pending` → the
  first batch in `batch_ids`, `app_busy` → Retry (re-sends the failed action, if any, and
  probes the writer lock, so the notice clears too); unknown codes render generically. One
  confirmation dialog for every `needs_confirmation` (each confirmation's catalog text);
  Confirm re-sends the same request with
  each `field` set to its `set_to` (`feedback.confirmed_request`, validated as a `Request`).
- **Closing** (Q30): with calls pending or a run not final (`GuiContext.run_active`, set by the
  cloud page), the window asks "Stop and close?" (with the cloud-machine note while a run is not
  final). On Stop and close it runs `shutdown` and, while calls are still running (queued ones
  are cancelled at once), a modal "Finishing the
  current step" dialog (Esc does not close it) whose "Quit now" kills the running
  ffmpeg/ffprobe processes (`media.runner.kill_running_tools`; on Windows their job object ends
  them with the process), flushes and closes the root log handlers and ends the process with
  `os._exit(0)` (`sys.exit` would wait for pool threads; every step is idempotent). The window
  closes once every call has delivered its answer.
- **Settings** (M6.3, `gui/settings/`; needs no database, so it stays usable under the
  writer-lock notice). Qt-free: `viewmodel.py` (preferences), `accounts.py`, `cloud_setup.py`,
  `about.py`, `startup.py` (first start), `draft.py`, `problems.py`, `status.py`, `models.py`,
  `hooks.py`, `restart.py`, `texts.py`, `account_texts.py`; Qt: `view.py` (the page: tabs
  Preferences, Accounts, Cloud setup, About; `open_settings(section)` selects one), its section
  views, `wizard.py`, `notice_view.py`, `install.py` (`install_settings(window)`, one line in
  `gui/areas.py`).
  - Preferences (the tab "General" in Hungarian, "Általános"): one form over the whole
    `Settings`, in this order: video and audio extensions typed on one line, split at spaces,
    commas and semicolons, sent as typed; hidden entries; ffmpeg/ffprobe and the output folder
    as text fields with Browse (native dialogs, the OS's separators; empty or blank means none;
    each at least as wide as its placeholder); the placement defaults, all fields always
    editable; the appearance (Same as the system, Light, Dark) and "Tint the backgrounds with the
    accent colour" (both applied when saved, without a restart); the
    language: System language, English, Magyar, the last two in their own language; last the
    transcription languages with on/off and a word timing mark (names in the language of the
    texts; the filter also finds Whisper's English name and the code), the stored order kept
    and a newly enabled language added last. Save sends `update_settings` with the whole document; Undo changes
    restores the stored settings. The form's document is validated as the backend validates
    a request document (`api.schema.parse_request`), so a refused one gets exactly the
    `invalid_request` the backend and the CLI give for it, without a round trip; each refused
    field shows a translated hint under it (the problem's English text is not shown), a
    problem of no field (the extension overlap) shows above Save, and editing a field clears
    its hint. A refused save (local or from the backend) never changes what was typed; a
    backend error other than `invalid_request` opens the error dialog. A failed load shows its
    error with Retry and Restore defaults (`reset_settings`, §3.8). A save emits
    `settings_changed`.
  - Language restart (Q32): after a save that changed the stored language to one that
    resolves to another language than the one shown, "Restart now to change the language?"
    (Restart now / Later); a later save that keeps the language does not ask again. `system`
    resolves with the OS language read once at start-up (`gui/language.py` `use_language`
    returns `StartLanguages`; `GuiContext.system_language`), never again on the GUI thread. Restart now sets `GuiContext.restart` and closes the window through the
    close handling (Q30); keeping the window open there withdraws it
    (`CloseGuard.when_kept_open`), "Quit now" quits without a restart. `run_gui` starts the GUI
    again only after the backend is closed, so the new process can take the writer lock: a
    build runs its own executable again, `sys.executable` (a one-file build with
    `PYINSTALLER_RESET_ENVIRONMENT=1`, so it unpacks its own files; on macOS the main executable
    inside `Transcribe-UI.app`, which unpacks nothing), keeping this process's environment; from source the interpreter runs `transcribe_ui.gui.main.run`; a start
    that fails is logged.
  - Accounts: a field per credential (labels, refusal hints, examples and the scope
    explanations in `i18n/credential_texts.py`, shared with the CLI): the endpoint, the bucket
    and the access key ID in plain text, the secret access key and the Runpod API key hidden
    with a trailing eye (`gui/settings/credential_widgets.py` `RevealAction`: a painted icon,
    reachable with Tab, "Show"/"Hide"; it starts hidden) to check a pasted value's white space;
    the rule is `SHOWN_CREDENTIALS`, as the CLI's echo. Each field is empty with a placeholder:
    its own example while the credential is not set (`e.g. https://<account-id>.r2.cloudflarestorage.com`,
    `e.g. transcribe-ui`, a fake 32-hex key ID, "64 hexadecimal characters", `e.g. rpa_...`),
    else "Type a new value to replace it". Under the R2 fields one line says the token needs
    Object Read & Write on the bucket; under the Runpod key a collapsed "Required permissions"
    section (`PermissionsSection`, keyboard reachable) lists `runpod/constants.py`
    `REQUIRED_SCOPES` grouped by resource, each with what the app does with it, and that
    templates, secrets and volumes serve the first cloud setup (a test fails on a scope
    without an explanation); where each is set (keyring, environment variable, not set) from
    `credentials_status`; the keyring's state when it is not usable; the note that the Runpod
    key is optional (§3.9). Save sends `store_credentials` with only the fields typed into,
    validated like the preferences (a refused value keeps what was typed and shows a hint);
    after a store the fields are emptied and the status is read again. The fields are disabled
    while a store is in flight, and a store drops only the values it sent. Typed values stay in
    the view-model as `SecretStr` until then (the wizard forgets those not stored when it opens
    and closes, so no value outlives its field); display data name credentials and sources,
    never values. Test sends `check_credentials` with the values typed and not saved yet (so it
    works before Save; a refused one is marked as on Save; typing or discarding clears the
    results, and a test answering for values changed meanwhile is dropped) and shows one line
    per service (the
    catalog text of its code; a missing credential is named by its field label, with "fill
    them in above", since the fields are on the same page in the wizard and in Accounts).
    A typed Runpod key is probed before Save stores it (`check_runpod_key` with the typed key;
    the fields wait meanwhile); a read-only one, found by that probe or by Test, raises a
    window-modal question (`gui/settings/read_only_key.py`, `ReadOnlyQuestion`): what the key
    allows and what not, "Keep read-only key" (Save then stores it) and "Enter another key"
    (the default: the typed key is dropped, nothing is stored, the stored key stays, and the
    focus returns to the field). A key kept, or found writing (or not probed: a failed probe
    stores as typed), is not asked about again; such keys are remembered only as salted hashes
    (`gui/settings/key_hashes.py`, HMAC-SHA-256 with a random salt per window). The probe runs on
    a latest channel (the long pool): a key changed or discarded ("Set up later") while it runs
    cancels it and drops its answer, a cancelled probe (the window closing) stores nothing, and
    Test waits for it. A key Runpod rejects (401) is stored as typed, and the message of a store
    that wrote that key says so (every rejected key is remembered as a salted hash too, so the
    warning follows the key stored), until a Test that Runpod answers for that key forgets it (a
    rejected key is not probed again, so only a Test notices that it was let in later). A
    question that arrives while the section is hidden is asked once it is shown; the dialogs are
    deleted when closed. After a Runpod key is stored, the shared
    `RunpodAccess` forgets the access (unknown: nothing disabled) and probes the new key
    (`recheck`), so a failed probe never keeps an earlier key's lock-out.
  - Cloud setup: Check (`cloud_setup_status`: a row per object with its state, outdated
    fields named), Set up / Update (`setup_cloud` in the activity panel under the key
    `setup_cloud`, then a new check; the summary of what was created, updated or left, until
    the next check), the error of a check or setup in the page with Details. A check asked
    for while one runs waits for it; a setup that ends while a check runs gets a check of its
    own (the earlier one's answer is dropped, never shown), and the callers wait for that one. Without a Runpod key the page is
    unavailable and says that another computer with the key starts the transcription.
    "Delete backup volume..." (settings page only, not the wizard;
    `gui/settings/volume_delete.py`): `delete_backup_volume` without `confirm_volume_ids` first;
    its question in `DestructiveConfirmation` (`gui/dialogs.py`: the message, Cancel as the
    default button with the focus, and a red bold Delete, `gui/accent.py` `DestructiveButton`,
    never the default, painted natively when disabled, in high contrast and under a style that
    ignores the palette's face, `NATIVE_FACE_STYLES`: macOS); confirmed, the delete with the ids
    the question listed, then a new check (the volume shows Missing; "Run
    Set up before the next transcription"); no volume: "There is no backup volume to delete.";
    an error in the page with Details. With a read-only key Set up and the delete are disabled
    with one line ("Needs a Runpod API key with write permission; this computer's key is
    read-only."); Check stays.
  - About: the app and data format versions (`get_app_info`; the window title gets the app's
    version; a release build's version is its stamp, `api/info.py` `app_version()`, §8), the
    log folder with "Open log folder", and "Third-party licences": a window-modal, read-only
    text dialog (fixed-pitch, no wrapping) with the notices the executable bundles (§8). They
    come through the request `get_third_party_notices` (no database), not by the GUI reading
    a file: the backend locates its package data (as `app_version()` does the stamp), the read
    runs on the executor's pool, and every frontend gets the same answer (the CLI serves it
    through `run` like every request; it has no notices command, A20). `notices` is None from
    source, and the dialog then says the licences are included only in release builds. The
    request is sent when the dialog opens and its answer kept; a failed load (an error, or an
    answer of another kind, shown as an internal error) shows its error in the dialog with
    Details, and the next opening asks again.
  - Start-up steps: `get_settings` and `get_app_info` (slot settings), `credentials_status`
    (slot credentials), and with a Runpod key `cloud_setup_status` (slot reconcile, after the
    database steps). The set-up wizard (a dialog over the Accounts and Cloud setup sections:
    new widgets on the same view-models) opens once per session: at accounts while an R2
    credential is missing, else at the cloud setup when an object is missing or outdated
    (`duplicated` alone is left to the page). It can be closed ("Set up later"); without a
    Runpod key accounts is its last step. On accounts, Next / Finish first stores what was
    typed and moves on once it is stored; a refused value keeps the step open with its hint. It
    opens at its size hint at least, and its minimum height is what its wrapped lines need at its
    minimum width (`dialogs.keep_wrapped_lines`, again whenever the accounts or the cloud setup
    change: Qt's own minimum ignores that a wrapped line needs more height when narrower, so
    the R2 permission line was drawn over "Not set"; M8.8). A notice above the pages stays while the cause
    lasts: R2 incomplete (with the Runpod note; Open accounts), the cloud setup missing or
    outdated (Open cloud setup), or a failed cloud check (its text; Retry), each with Hide (for
    the session).
- **A job through the window** (M6.11; the GUI end-to-end flow, §7). Settings pre-fill New job:
  the scan options, and the languages in the user's order (the job's `languages` follow
  `enabled_languages`, not the order of the ticks; a user who wants English first unticks
  and ticks Hungarian again in Preferences, which puts it last). New job scans (`scan_tree` draws the scan id), previews on the kept
  scan and creates the job on it (`scan_id`, so no second scan), confirming
  `existing_languages` through the generic dialog; the job page opens. Continue to review
  opens the review page, which checks the files (`review_batch` once, as long as the job
  allows it); Upload runs in the activity panel. The Cloud page's Start transcription plans
  and launches; the poll follows the run on its timer until the run is final, and each check
  reloads the run list and the job pages. On the job page, Download opens its dialog (mirror
  into a typed folder), Retry creates the retry job from the ticked transcriptions and opens
  it, and the cleanup buttons ask the cleanup question before deleting. Between these steps
  the GUI sends only requests that change nothing the steps depend on (loads, previews,
  plans, the credential and setup checks, a start-up cloud check that finds nothing) and asks the backend's confirmation where the CLI flow confirms at
  once; the steps' requests give the CLI flow's responses byte for byte.

### 3.2 Discovery and selection

- Two requests in `discovery/`, both without the database: `scan_tree` (the media tree below a
  root) and `preview_selection` (resolves a selection on a scan).
- Scan cache: each scan gets a `scan_id` (from the injected id source), and the backend keeps
  the latest 4 scans in process (`discovery/cache.py`, `Ports.scan_cache`) with the options
  they were made with. `preview_selection` takes an optional `scan_id`: when that scan is kept
  and was made with the same options, it is used as it is (the GUI previews on every click,
  and the preview stays consistent with the tree on screen); otherwise the request scans again
  and keeps the new scan. The response names the scan it used. A one-shot CLI process starts
  empty, so its previews always scan; the answer differs only if the disk changed in between.
- Scan options are request fields with defaults (`discovery/constants.py`): the video and audio
  extension lists (lower case, no dot, compared case-insensitively; the two lists are disjoint
  and never contain a subtitle extension) and `include_hidden`. The GUI fills them from the
  settings; request handling never reads the settings file.
- The root must be an absolute path of an existing, listable folder (`root_not_absolute`,
  `root_not_found`, `root_not_a_folder`, `root_unreadable`); it is reported after
  `os.path.normpath`. A symlinked
  root is followed (the user chose it).
- Walk: `os.scandir` without following links, iterative (an explicit stack, so no recursion
  limit). Symlinks and Windows junctions are reported (`link_skipped`) and skipped, so loops
  cannot occur; folders deeper than 256 levels give `too_deep`. Entries are classified by
  their directory-entry type and name first; `stat` runs only for media files (size, mtime)
  and, where the OS keeps hidden flags there, for each entry (free on Windows; macOS/BSD
  `st_flags`). Hidden entries (a name starting with `.`, the Windows hidden attribute alone or
  with system, the macOS `UF_HIDDEN` flag) are skipped unless `include_hidden`; a system-only
  entry stays visible. macOS AppleDouble files (`._` prefix) are never media or sidecars, even
  with `include_hidden`. An unreadable folder or entry gives `unreadable`; an entry that
  vanishes during the scan is skipped silently. A name that is not valid Unicode (undecodable
  bytes on POSIX, lone surrogates on Windows) cannot be shown or stored: it is reported as
  `invalid_name` with U+FFFD in its place and skipped. Warnings never stop the scan. The cancel
  token is checked per folder; a progress event goes out every 1000 media files.
- No ffprobe during the scan: tens of thousands of files must list in seconds. ffprobe runs
  only on selected files, in the review step (§3.3). Probe results are cached in SQLite by
  path + size + mtime; the scan reports size and `mtime_ns` of each file.
- Response shape: flat lists, so deep trees do not nest JSON deeply and the GUI's lazy model
  indexes them directly. `folders` in depth-first order (index 0 is the root, each with its
  parent's index), `files` grouped by folder in that order, each with its folder's index;
  folders without media at any depth are left out. Siblings are ordered by their composed
  (NFC), case-folded name, then the exact name: the same order on every OS.
- Sidecar subtitles (`srt`, `vtt`, `ass`, `ssa`, `sub`; not configurable): a subtitle file
  belongs to the media files whose stem is the longest `.`-bounded prefix of its name
  (`Movie.part2.en.srt` belongs to `Movie.part2.mkv`, not `Movie.mkv`); media files sharing
  that stem (`Movie.mkv`, `Movie.mp4`) all get it. When the stem is shorter than the name, the
  next token must be a language, `forced` or a known tag (`sdh`, `cc`, `hi`, `default`,
  `full`, `cd1`, `cd2`, ...); otherwise the subtitle belongs to no media file
  (`Show.S01E02.en.srt` is not `Show.mkv`'s). A subtitle of no media file is ignored, and a
  dot-prefixed one never matches. The remaining name tokens give the language (the first token
  that names one) and the `forced` flag (a `forced` token anywhere); other tokens are ignored. Languages recognised: Whisper's codes and
  English names, ISO 639-2/B and /T codes (and the 639-3 codes `cmn`, `fil`, `nob`, `nno`,
  `yue`), a few other spellings (`iw`, `jv`, `nb`, `farsi`, ...) and a code with a region or
  script suffix (`pt-BR`, `en_US`, `zh-Hans`). Anything else, including real languages Whisper
  does not support, is "unknown language" (`language: null`). Embedded subtitles are handled in
  the review step.
- Path-flavour rule (`discovery/rules.py`, injected as `Ports.path_rules`, so the Windows and
  macOS rules are tested on Linux): Windows compares names case-insensitively by simple
  one-to-one upper-casing per character, as NTFS does (`ß` stays `ß`), and splits paths on
  `\` and `/`; macOS compares with full Unicode case folding and normalisation-insensitively
  (APFS and HFS+ defaults); other POSIX systems compare exactly. The rule shapes comparisons
  only (sidecar stems, selection paths); reported names and paths stay as the OS returned them.
  The response's `path_flavor` is the rule's flavour. Limitation: the rule is per OS, not per
  volume, so a case-sensitive macOS volume or a Windows folder with per-directory case
  sensitivity (WSL) can match two files that differ only in case as one.
- Languages: the global settings list every Whisper language with an on/off switch (`hu`, `en`
  on by default); GUI choosers and filters offer only enabled languages. Languages
  without a WhisperX alignment model are marked there.
- Selection is an ordered list of operations, each `include` or `exclude` with a path (folder
  or file) and the filters active when it was made; it applies to the media files at or below
  the path that match those filters, and later operations override earlier ones. This gives
  the GUI's tri-state folder selection: selecting a folder selects only the descendants that
  match the active filters. Filters (all given parts must match): media kind (any, audio,
  video); subtitle languages with the rule all / any / `missing_one` (lacks at least one),
  counting only sidecars that are not forced; name of the file without its extension
  (`starts_with`, `ends_with`, `contains`, compared NFC and case-folded; `regex`, searched in the
  NFC name ignoring case). Requests are validated machine-independently (languages against the
  full Whisper set, the regex compiled and at most 200 characters). The cancel token is checked
  per file while filters run; a single regex match cannot be interrupted (relevant for the MCP
  frontend, whose requests come from a model). An operation path that is relative, contains
  `..` or is outside the root is `path_outside_root` with the operation's index in the details
  (not the path: details are not path-normalised, and the request holds it); one with no media
  file at or below it gives the warning `no_media_at_path`. Paths are matched by binary search
  over the sorted file keys.
- `preview_selection` returns the selected files in scan order (with their sidecar languages,
  forced ones and unknown-language count), each folder with a selected file below it as `all`
  or `partial`, and totals (files, video, audio, bytes).
- The GUI uses a lazy `QAbstractItemModel` over the scan result (virtual rows: an index carries
  its node number, folders by index), which scales to tens of thousands of nodes. Its check
  states are never derived from children in the GUI: every tick box, folder state and total
  comes from the latest `preview_selection` answer (§3.1 "GUI", "New job").

### 3.3 Batches

- **Batch id**: `batch_YYYYMMDD_HHmmss` (local time of creation; on collision a `_2`, `_3`
  suffix). It is also the R2 prefix.
- **Names** (M8.13; requirements "Batches": an editable display name, by default the folder's
  name after the date): `BatchSummary.name` is shown instead of the id. The default
  (`batches/names.py`) is the batch's local creation date from its id, `_`, and the name of its
  scan folder (`20261127_Videos`); a drive or share root gives its letter or share name, `/` the
  date alone. The default always passes the name checks, so a frontend can send it back as it
  is: a character a name may not hold becomes a space, and a long folder's name is cut to keep
  the name within 80 characters. A summary reads the scan folder from the stored payload without
  validating the whole payload (`actions.stored_name`), so a payload of an odd shape still lists,
  with the date alone. The name the user gave is the column `batches.name` (null: the default),
  set by `create_batch` (`name`, default empty) and `rename_batch` (`batches/naming.py`), a
  request allowed in every phase; a retry batch (`create_retry_batch`) copies its source's as it
  is when the retry batch is created (null stays null). A name is one line without control
  characters or line and paragraph separators (`BATCH_NAME_REFUSED_CATEGORIES`) and without
  bidirectional controls (directional marks, embedding, override and isolate controls:
  `BATCH_NAME_REFUSED_CHARACTERS`); other format characters stay allowed (the zero-width joiners
  of Persian, Indic scripts and emoji sequences, the soft hyphen, variation selectors). It has
  at most 80 characters (`BATCH_NAME_LENGTH`, in code points; the GUI's field sets no length of
  its own, since Qt counts UTF-16 units), the spaces around it dropped (`BatchName`,
  `invalid_request` otherwise); an empty name stores null, so the default follows the batch
  again (also after `edit_batch` changes its scan folder). Names need not be unique: the id
  stays the key, also in R2, and only this computer knows the name (a batch adopted from another
  computer shows its default name). A rename is one conditional `UPDATE` of its own column and
  takes no batch lock, so a batch is renamed while its upload runs; no other request writes the
  column.
- **One batch per selection**: each item carries its target languages; its audio is
  converted and uploaded once and transcribed once per language. The worker orders the work by
  language so each per-language alignment model is loaded once (§5.3).
- **Item id**: each source file gets a ULID; its audio object is stored under that name. An
  item has one or more **jobs**. A job has a target language and a kind: `transcribe` (mode
  `normal|careful`, pointing to the audio track it uses) or `extract` (the embedded text
  subtitle stream with a given index is converted to SRT locally; nothing is uploaded).
  An item has at most one job per language, whatever its kind. `extract` jobs are local only:
  they never appear in the manifest, and their SRT (small) is stored in SQLite until placement.
  Usually all transcribe jobs share one track and one object; a file whose languages need different tracks (e.g.
  Hungarian dub + English original) gets one object per track (`<ulid>.a<track>.<ext>`).
- **Review step** (after selection, before upload): the selected files are probed with
  ffprobe, then the user resolves two summary views, each with the main view's language and
  folder filters: (1) files with embedded subtitles: transcribe or extract, per file and
  language (bitmap subtitles such as PGS/VobSub can only be transcribed); (2) files with more
  than one audio track: which track per file and language (pre-selected: the track tagged with
  the job's language, otherwise the default-flagged track, otherwise the first).
- **Phases** (persisted per batch and per item; every transition is idempotent, so any step can
  be interrupted and resumed):

  | Phase | Meaning | Exit condition |
  |---|---|---|
  | `composing` | selection being edited locally | user creates the batch |
  | `reviewing` | probe selected files; embedded-subtitle and track choices (review step) | every choice resolved |
  | `uploading` | per item: check source unchanged (size + mtime, else back to `reviewing` for that item) → run `extract` jobs → convert to temp → upload → verify (HEAD size) → delete temp | all audio objects uploaded and verified, all extractions stored |
  | `ready` | manifest uploaded to `batch_metadata/<id>.json` | worker writes `_done.json` |
  | `transcribed` | results available in R2 | user downloads |
  | `downloaded` | subtitles (and extracted subtitles) placed locally | user cleans up the cloud (optional) |
  | `cleaned` | all R2 data of the batch deleted | terminal |

  Extracted subtitles are placed together with the transcribed ones. A batch with only
  `extract` jobs goes from `uploading` straight to placement (`transcribed` without a manifest).
  The phases are not a strict line (planned on the requirements "Subtitle download options" and "Runpod control", `plans/m5.md` §1):
  a batch in `composing` or `reviewing` can be deleted, and its selection edited (a `reviewing`
  batch goes back to `composing`, requirements Q38); finished subtitles can already be
  downloaded in `ready` and again in `downloaded` (extracted ones even in `cleaned`); a batch
  reaches `downloaded` once it has `_done.json` (or is extract-only) and every job has a placement
  outcome (placed, or skipped as an existing file, a missing folder or an empty result), in one
  download or several; an item whose source changed during `uploading` goes back to review on its
  own (or is excluded) while the batch stays `uploading` (excluding the last item is refused); a
  batch whose upload completes while a run is active is published at once but is not in that
  run's lease, so the worker never gets work its deadline and estimate did not include: it
  waits for the next start (`waits_for_current_run`, §3.9 "Run scope"); cloud cleanup is
  possible from `uploading` on (below). `audio` cleanup sets an "audio deleted" flag without changing the phase;
  `everything` ends in `cleaned`.

  Items that failed or produced no speech are flagged in `transcribed`/`downloaded`, and finished
  normal transcriptions careful mode may help are advised ("Careful advice" below); both can be
  sent to a new retry batch whose jobs use mode `careful` and the same language. The retry
  batch copies the existing audio objects server-side (S3 `CopyObject`) instead of
  re-uploading; it is created in `uploading`, idempotent by source batch and job set, and
  finished through the resumable upload path. Their (empty) subtitles are not placed unless
  the download request asks for empty files.
- **Existing languages**: a job for a language the file already has a subtitle in is allowed;
  `create_batch` returns a warning listing such files. Folder selection with the filter
  "missing <language>" does not select them in the first place.
- **Cloud cleanup**: `cleanup_cloud` with scope `audio` or `everything` and an explicit
  confirmation flag; a maintenance action on the batch page, available at any time (offered
  after download). Deleting what is already gone is not an error.
  - Both scopes are refused while a live run lease lists the batch (§3.9 "Run scope": that run
    may be working on it; `run_active` names the lease), so no worker writes after a cleanup.
    The check reads R2 alone, so it works without the Runpod key. A batch no lease lists (one
    published after the run started, or still in `uploading`) can be cleaned up during a run;
    an `uploading` batch's cleanup (`everything` only, requirements "Cloud cleanup") also aborts
    open multipart uploads.
  - `everything` order (resumable): manifest first (so no worker can pick the batch up again),
    then `_done.json` and results, then audio; a crash in between leaves only objects under the
    batch prefix, which the next attempt removes. If results were not downloaded yet, the
    response asks for a second confirmation (only the Global Volume backup would remain).
  - `audio` is refused while the batch has jobs without a result (the worker would fail them);
    after a crashed run, `everything` is the way out. Without audio, Retry is no longer
    possible (a retry request is refused); the UI says so before confirming.
  - Both scopes are refused on a batch while one of its retry batches is still `uploading`
    with copies pending (the error names the retry batch).
  - A batch this database does not know (Q28) can be deleted with `everything` once its
    manifest reads; its deletes put the manifest last (below).
- **Readiness marker**: the manifest is uploaded last, after every audio object is verified.
  A manifest present in `batch_metadata/` therefore always means "ready"; the worker never sees
  half-uploaded batches.
- **Local state**: SQLite (WAL mode, single file) in the user data dir through SQLAlchemy 2.0
  ORM, one writer process at a time; rows store Pydantic models as JSON plus indexed status
  columns. Temp audio goes to `user_cache_dir`, one file at a time. History is kept; finished
  batches can be hidden. Details: §3.8.
- **Implementation** (`transcribe_ui/batches/`; requests `create_batch`, `edit_batch`,
  `delete_batch`, `start_review`, `review_batch`, `resolve_review`, `exclude_items`,
  `list_batches`, `get_batch`, `set_batch_hidden`; all open the database). Models: `classes.py`
  (requests), `responses.py`, `payloads.py` (the JSON payloads of the `batches`, `items` and
  `jobs` rows; the M5.2 tables are used as they are).
  - **Composition.** `create_batch` and `edit_batch` carry the scan options, an optional
    `scan_id` (the kept scan is reused as in `preview_selection`), the selection operations
    and the batch's target languages, plus optional `item_languages` (other languages for
    single files, matched with the path-flavour rule; an entry naming a file outside the
    selection is `path_not_selected`, details `field` and `index`), and the modes (M8.9):
    `careful` (every selected file) and `careful_paths` (single files, matched the same way,
    also checked when `careful` is set); a careful file's jobs get mode `careful`, every other
    job `normal`, and the review's pre-selection and choices keep a job's mode. The backend resolves the selection itself, so the
    request alone decides (§3.1); an empty selection is `nothing_selected`. A job for a
    language the file already has a sidecar subtitle in (forced ones do not count) needs
    `confirm_existing_languages`; the confirmation lists the files by their `/`-separated path
    below the scan root (details are not path-normalised). Items are listed in scan order.
    Both keep the selection in the batch payload (`StoredComposition`: the scan options and the
    operations as their JSON, `languages`, `item_languages`, `careful`, `careful_paths`; not
    `scan_id` or the confirmation). The paths of `item_languages` (one entry per file, the
    later of two spellings winning) and `careful_paths` are stored as the scan spells the files,
    so a reopened job finds them whatever the request's case and separators (the GUI keys a
    file's own languages and mode by the scanned path); the scan options and the operations stay
    as sent, since the backend repeats the scan from its options and matches the operations by
    the path rule.
    Stored payloads use their own plain models (strings, JSON values, unknown keys ignored, no
    request validators), so a later change of the request models never makes a stored batch
    unreadable. `BatchDetail.composition` (`BatchSelection`, the request models) maps it at the
    edge: a frontend reopens "Edit selection" by sending it back as an `edit_batch`; a stored
    selection those models no longer accept (a language dropped, say) is shown as `null`
    (logged), and nothing else of the batch fails. A retry batch (and a batch stored before the
    Alembic revision `composition_and_run_report`) has none (`null`). The summary reads
    `cleanup_pending` straight from the payload, without validating the rest of it.
  - **Editing in review** (requirements Q38). `edit_batch` is accepted in `composing` and
    `reviewing` (`EDITABLE_PHASES`), never once the upload started. A `reviewing` batch moves
    back to `composing` (stage `files`), so the frontend sends `start_review` and the check
    (`review_batch`) runs again. What the user decided is kept (`batches/kept_items.py`): a file
    still selected (matched by path with the path-flavour rule) keeps its item id and stored
    payload (the probe, a problem; the scan's fields such as position, size, mtime and sidecar
    languages are refreshed), and per target language it still has, its job with the resolved
    choice (kind, track or stream) in the mode the request now asks for. A new language of a kept
    item gets a job pre-selected from the stored probe, as the review would pre-select it; a
    dropped language loses its job; files no longer selected are deleted with their jobs; newly
    selected files become new items. Every item ends in `composing`. Since the review keeps the
    choices of a file that probes the same as before (Probing below), a kept file that did not
    change keeps every choice through the next check; one that changed is pre-selected again.
    Files excluded in the check are still in the stored composition, so re-sending it (Edit
    selection shows them ticked again) brings them back as new items. The batch lock, held from
    the first phase check to the write, is what protects the edit: the check and the upload hold
    the same lock, so an edit while they run gets `batch_busy` and nothing changes (the GUI stops
    a running check before it saves). The scan runs outside any transaction; the write
    transaction checks the phase again and moves it by compare-and-set with the selection and the
    item and job changes, as defence in depth (`wrong_phase`, nothing changed).
    `existing_languages` is asked as for a composing batch.
  - **Ids and locks.** The batch id comes from the injected clock in `Ports.local_zone` (None:
    this computer's zone, read at each use, so DST applies); the free id is picked inside the
    transaction that inserts the batch (`BEGIN IMMEDIATE` serialises two creations in one
    second), so `create_batch` takes no batch lock: nobody can know the id before it commits.
    Every other changing request holds the batch lock and changes the batch conditionally:
    phase moves by compare-and-set, other changes by `touch_batch` (`UPDATE ... WHERE phase
    IN (...)`). A request in the wrong phase gets `wrong_phase` (details: phase, allowed);
    `phase_conflict` stays the error of a lost race. `start_review` on a batch already in
    `reviewing` is a no-op.
  - **Item phases**: `composing`, `reviewing`, `reviewed` (probed, every job resolved),
    `uploaded` (written by the upload, M5.10). An item in `reviewing` or `reviewed` is "in
    review": its choices can change. The review is complete when no item in review is
    unresolved; the upload moves the batch on from there.
  - **Probing.** `review_batch` stat-s and probes every item in `reviewing` (also on a later
    call, so a file that changed is caught; the probe cache makes this cheap): one transaction
    per item, ffprobe outside it, progress per item, the cancel token between items, so an
    interrupted review continues with the rest. The probe cache (`probe_cache.py`) keeps one
    row per path; a row it cannot read (another payload shape) is a miss and is overwritten.
    The file is stat-ed again after ffprobe: when its size or mtime changed meanwhile, the
    result is neither cached nor used and the file is probed once more; changing again makes
    it an item problem (`source_changing`). The item's recorded size and mtime become the
    probed ones (the upload's source-unchanged check compares against them). A missing file
    (`source_missing`), a failed or timed-out probe (`probe_failed`) or a file that keeps
    changing is an item problem, not a failed request; a missing tool, broken settings or
    cancel fail the request.
  - **Pre-selection** (`choices.py`): a job transcribes by default (the user asked for a
    transcription); extracting an embedded subtitle is chosen in the review. Track: the one
    tagged with the job's language (tags read like sidecar names, `hun` = `hu`), else the
    default-flagged one, else the first. An audio file has no track choice (uploaded as it is,
    the manifest's audio item has no track); it is not in the track view. A file without audio
    extracts a text subtitle tagged with the job's language when it has one, else the job stays
    unresolved. Choices made earlier are kept when a file probes the same as before.
  - **Views.** `review_batch` returns `subtitle_view` (files with embedded subtitles),
    `track_view` (video files with more than one audio track) and `unresolved` (files with a
    problem or an unresolved job), narrowed by the request's `filters` (job languages, a folder
    compared with the path-flavour rule), plus totals over all items in review. Each probed file
    lists, per job shown, the pre-selection's `suggestions` (the track a transcription uses, the
    text subtitle tagged with the job's language), so a frontend can offer them again (the
    GUI's "Transcribe all shown" and "Extract all shown"); a response field only, no stored
    payload changes.
    `resolve_review` applies its choices all or none (`choice_invalid` with the choice's index
    and a reason: unknown item or job, item not in review, `upload_started` (in an `uploading`
    batch, an item with `audio_objects` or `extracted_subtitles` rows: only items sent back to
    review, whose rows are gone, or items not uploaded at all can change), not probed, track or
    stream out of range, a track for an audio file, a picture subtitle to extract) and returns
    the unfiltered views.
  - **Leaving the upload.** The database forgets an item's upload before R2 does, so no
    interruption leaves a manifest of this database that lists deleted audio. `exclude_items` (batch in
    `reviewing` or `uploading`, never the last item: `last_item`; after these checks, without
    `confirm` it answers `needs_confirmation` with the item count and whether audio recorded as
    uploaded for the items is deleted, and changes nothing) opens the object store first
    when the batch is `uploading` (a credentials error changes nothing; a batch in review needs
    no credentials), then in one transaction records a pending withdrawal (if any) and deletes the excluded
    items with their `audio_objects` and `extracted_subtitles` rows, so the exclusion itself
    cannot be lost. Then, per item, it aborts the open multipart uploads under the item's
    audio prefix and deletes every object there (the listing also finds objects that were
    uploaded but not recorded). Objects an interruption leaves behind belong to no item: the
    batch's cloud cleanup, or the orphan sweep at the start of the next `run_upload` (M5.10),
    removes them. `deleted_objects` counts the objects the request found and deleted.
    `batches/rereview.py` `return_item_to_review` is the upload's way to send an item whose
    source changed back to review (caller holds the batch lock; the item must belong to the
    batch): one transaction sets the item `reviewing`, deletes its audio and
    extracted-subtitle rows and sets its jobs pending; then its open
    multipart uploads are aborted and its objects deleted. Objects an interruption leaves
    behind stay under the item's prefix, where a later exclusion, re-upload (M5.10) or
    cleanup removes them. A batch with only `extract` jobs left shows `extract_only` in its
    summary; the upload takes it to `transcribed` without a manifest.
  - **Listing.** `list_batches` lists newest first, hidden batches only with `include_hidden`;
    `set_batch_hidden` hides only `downloaded` or `cleaned` batches and shows any batch again.
    `delete_batch` removes the rows of a batch in `composing` or `reviewing` (cascade; without
    `confirm` it answers `needs_confirmation` with the item count and changes nothing). Every job
    in `get_batch` (and the other batch details) shows its `status` and, for a failed job, its
    `result_error` (the result's error, `unreadable result` or `missing result`): the "failed: …"
    reason of the job view (requirements "Failure handling").
  - **Allowed actions** (`batches/actions.py`, table `ACTION_RULES` in `batches/constants.py`).
    Every `BatchSummary` lists in `actions` the batch requests that the batch allows now and
    that would change something, so frontends build their buttons from the list alone, without
    reading state fields. Per action the table names:
    - the phases its handler accepts and the guard conditions on the batch (more than one item
      for `exclude_items`; every item `reviewed` for `run_upload` from `reviewing`; no pending
      result for `cleanup_audio`; a failed, no-speech or careful-advised job and audio kept for
      `create_retry_batch`; no retry batch still copying for both cleanups);
    - no-op conditions, leaving out what the handler accepts but that would change nothing:
      `start_review` once in `reviewing`; `review_batch` and `resolve_review` with no item in
      review; `hide_batch` on a hidden batch and `show_batch` on a shown one; `cleanup_audio`
      after the audio is gone unless that cleanup is pending; `cleanup_everything` on a
      `cleaned` batch unless that cleanup is pending; the downloads on a `cleaned` batch without
      extracted subtitles. The handlers keep accepting these (re-sending stays harmless).

    `cleanup_cloud` is listed per scope (`cleanup_audio`, `cleanup_everything`),
    `set_batch_hidden` per direction (`hide_batch`, `show_batch`); a pending cleanup is repeated
    with the action of its scope, which is listed while `cleanup_pending` is set. The table
    restates the handlers' guards, which stay where they are. A drift test sends every action to
    seeded batches in every phase and state and checks each outcome against a closed list: a
    listed action, and an unlisted one the table leaves out only as a no-op, must give an
    outcome expected after its guard (a success, a confirmation, missing credentials, ...); any
    other unlisted action must be refused by a guard. One difference is kept and tested: a
    retry whose job set already has its retry batch returns that batch even after the source's
    audio was deleted (it creates nothing, so `create_retry_batch` is not listed then).
    Conditions outside the batch (a run active, a lock busy, the cloud unreachable, the
    request's own fields) are not in the table: a listed action can still be refused. A
    frontend then shows the error and reloads the batch; after a request that changes other
    batches too (a retry, a launch, a refresh), it reloads the list.
  - **Stage and labels** (same module, from the same facts; computed in every summary, not
    stored). `BatchSummary.stage` is the step of the guided flow (§3.1 "Job flow"): `files`
    (`composing`), `check` (`reviewing`, and `uploading` while the upload sent a file back to
    review: an item in `reviewing`, `ItemCounts.unresolved`), `upload` (the rest of `uploading`),
    `transcription` (`ready`),
    `download` (`transcribed`), `done` (`downloaded`, `cleaned`, and a batch removed from the
    cloud by another computer; table `PHASE_STAGES`). `BatchSummary.labels` lists, in this
    order, the notes that apply: `cleanup_pending` (an interrupted cleanup), `upload_unfinished`
    (`uploading`), `waits_for_current_run` (§3.9 "Run scope"), `removed_from_cloud` (§3.9),
    `subtitles_ready` (`ready` or `transcribed`, not removed, with a job `ok` or `extracted`
    that has no recorded placement outcome), `flagged_jobs` (a transcription failed or found no
    speech), `careful_advised` (careful mode may help a finished transcription), `audio_deleted`
    (until `cleaned`), `adopted` (another computer's batch, §3.9), `hidden`.
    Frontends show both from the catalog; a new label is a code in `BatchLabel` and its entry,
    nothing else. Each `JobView` says whether it is `flagged` (a `transcribe` job `failed` or
    `no_speech`, which a retry batch can take) and `careful_advised` (below), so no frontend
    restates those rules. The batch list reads each job's mode and stored checks from the raw
    payload (`advice.stored_advised`), without validating the rest of it and only for a
    finished normal transcription; unreadable checks advise nothing.
  - **Careful advice** (`batches/advice.py`, thresholds in `batches/constants.py`; careful mode
    is only ever the user's choice, the worker never re-runs a job on its own).
    `refresh_status` stores each result's `checks` (§4) in the job payload (`result_checks`).
    The thresholds: one word 8 or more times in a row (emphatic speech reaches about 6, "No,
    no, no, no, no, no"), a phrase of 2-6 words 5 or more times (a phrase said 4 times can be
    speech), 4 or more identical segments in a row (3 are already collapsed in the subtitle),
    or a compression ratio over 2.4 (Whisper's own loop limit). A repeat of a kind this app
    does not know (the contract's kinds are an open set) is never notable.
    `JobView.repeats` lists the repeats over them, sorted here (most repetitions first; kind,
    text, words, count, start; the worker promises no order), and `compression_ratio` the
    ratio when over the limit. A finished `ok` transcription in normal mode with either is
    `careful_advised`, unless a retry batch that is not `cleaned` already retries it (read
    from the retry batches' `retry_of`, once per request; an unreadable one is skipped and
    logged): `create_retry_batch` takes it like a failed or
    no-speech job (a careful retry batch, its audio copied in R2; another retry set naming an
    advised job already retried gets `retry_job_invalid` with the reason `already_retried`, which
    has its own text), the batch gets the label
    `careful_advised`, and `BatchDetail.careful_advised_jobs` counts them. The thresholds live
    only in the desktop, so a later change applies to stored results too; a result of a worker
    older than 1.2 has no checks and is never advised.
    - Versions: an older desktop with the new worker image (`schema-1` follows the newest
      worker) loses the old automatic careful re-run and shows no advice; accepted (the
      architect's decision for M8.9, no tag bump). A new desktop with an older worker gets no
      checks (nothing advised) while that worker still re-runs on its own.
- **Manifest step** (`transcribe_ui/upload/`: `manifest.py`, `publish.py`; no request of its
  own: `run_upload` and `create_retry_batch` call `manifest_step`). The manifest is published
  as soon as the upload is verified, without an activity check: a run processes only the
  batches its lease lists (A21, §3.9 "Run scope").
  - **Manifest from the database.** `build_manifest` lists every item with `transcribe` jobs,
    in selection order, with the audio objects its jobs use (by key) and its jobs by language;
    `scan_root` and `path_flavor` are the batch's (the flavour of the OS that scanned it). It is
    built only for a complete upload: every item `uploaded` and every audio object a job uses
    has a `verified` `audio_objects` row, whose payload (`upload/payloads.py`) holds the
    manifest's audio entry (track, extension, codec, duration, size); otherwise
    `upload_incomplete` (details: the item ids). A batch without `transcribe` jobs gets
    `nothing_to_transcribe` (the extract-only path). `created_at` is the batch's creation time
    and `uploaded_by` this installation's id (§3.9 "Downloading twice"), so the same database
    state always gives the same bytes and a manifest written again after an interruption is the
    same object.
  - **`manifest_step`** (caller holds the batch lock and not the runs lock, else
    `LockOrderError`): checks that the batch is `uploading` and builds the manifest; a pending
    withdrawal of a leftover manifest is finished first, under the runs lock (taken through its
    bounded wait: `runs_busy` with nothing changed) and only while no live lease lists the batch
    (else `run_active`); then the manifest is written to `batch_metadata/<id>.json` and the batch
    moves `uploading` → `ready` by compare-and-set. A failed write (an `r2_*` error) leaves the
    batch `uploading`; re-sending resumes.
  - **Order and interruption.** The manifest object is written before the phase change. A crash
    in between leaves a complete manifest for an `uploading` batch (the worker may process it,
    which is correct); the next step writes the same bytes and moves the batch.
  - **Withdrawing a leftover manifest** (`upload/withdraw.py`, `upload/leftover.py`,
    `upload/steps.py`). Exclusion and re-review change the batch such a manifest describes, so
    they withdraw it first:
    - **Ours only.** The object at `batch_metadata/<id>.json` is ours when its bytes have the
      SHA-256 a pending withdrawal recorded, or when it reads as a manifest with the batch's
      own `created_at` and `scan_root` (the batch as this database built it, from any state). Anything
      else, such as another computer's batch with the same id (another creation time), is left
      alone with its `_done.json` and results.
    - **No run lists it.** With a leftover manifest of ours, the request takes the runs lock
      through the bounded wait (it holds the batch lock; the guard refuses to run with the runs
      lock already held) and checks the live leases before changing anything (R2 alone, §3.9
      "Run scope"): a lease that lists the batch gives `run_active` (details: the run ids and
      the lease), an R2 failure its `r2_*` error, a long wait `runs_busy`, and nothing changes.
    - **Recorded, then carried out.** The change's own transaction records a
      `PendingWithdrawal` (the digest of the object found and the affected item ids,
      accumulated over changes) in the batch's `pending_withdrawal` column. Then, still under
      the runs lock: the results of the affected items (the excluded ones, or the one sent back
      to review) are deleted, then `_done.json`, then the manifest, and the record is cleared.
      Results of the other items stay, so the worker redoes only the jobs whose result is gone;
      `_done.json` must go, or the worker would skip the batch once it is published again.
    - **Who finishes a pending withdrawal.** An R2 failure after the change was saved does not
      fail the request: it is logged and the response says `withdrawal_pending: true`. The
      record is then finished, always under the runs lock while no live lease lists the batch
      and before anything else is written for the batch, by: the next exclusion or re-review of
      the batch; its `manifest_step`, before the new manifest is written; the start of every
      `run_upload` (before its orphan sweep); and the extract-only transition to `transcribed`
      (below). The launch scope counts a leftover whose digest a pending withdrawal recorded as
      absent, so no lease of this computer lists it.
    - **Remaining window.** This app cannot launch during a withdrawal: its launch holds the
      runs lock from its scope through its lease, and the scope leaves the leftover out once
      the withdrawal is recorded. Another computer's launch may read the leftover in the
      seconds between this check and the manifest delete (its lease then lists the batch); its
      worker could still write `_done.json` or a result after their deletion, and the batch
      would be skipped or keep a stale subtitle until its results are deleted again. This needs a
      crash in the manifest step, a later exclusion or re-review, and a launch on another
      computer at that moment, and is accepted.

- **Upload** (`transcribe_ui/upload/`: `services.py` (`run_upload`), `start.py`, `sweep.py`,
  `items.py`, `tracks.py`, `transfer.py`, `rows.py`, `temp.py`, `finish.py`; request
  `run_upload`, opens the database). Under the batch's lock (never waited for); R2 is opened
  once with the R2 credentials (no Runpod key is needed), so a credentials error changes
  nothing. No R2 or ffmpeg call runs inside a transaction,
  and the runs lock is taken only through its bounded wait.
  - **Start.** A batch in `reviewing` needs every item `reviewed` (else `review_incomplete`,
    details: the item ids). Batch ids are unique only in this database, so before the first
    upload `batch_metadata/<id>.json`, every object under `<id>/` and every open multipart
    upload there (`ObjectStore.count_uploads`; an error fails closed) must be absent (else
    `batch_id_taken`: another computer's batch of the same second, or one of a deleted
    database; nothing changes, the user deletes the batch and creates it again, which gives a
    new id); then the batch moves `reviewing` → `uploading` by compare-and-set. From then on
    objects under the prefix are taken as the batch's own. Remaining window: another computer
    creating the same id in the same second and checking before this one has started an upload
    shares the prefix; the sweep and the stale-upload abort below could then remove its
    objects. Accepted (two computers, same second, both uploading at once).
  - **Leftovers of an interruption.** Each batch has its own temp folder
    (`<cache>/upload/<batch_id>/`); `run_upload` empties it first (finished and partial files
    a kill left), then aborts every open multipart upload under `<id>/`. The orphan sweep
    lists `<id>/audio/` and deletes every object that is not a verified `audio_objects` row of
    the batch: objects of excluded or re-reviewed items whose deletion was interrupted, objects
    uploaded but never recorded, another extension of a track (one rule covers the plan's
    "orphans" and "what is left under a re-uploaded item's prefix"). A pending withdrawal is
    finished first, whether or not there are orphans (under the runs lock, while no live lease lists the batch),
    since its leftover manifest may list those objects; while a live lease lists the batch or
    the runs lock stays busy, the withdrawal and the sweep are put off (`sweep_skipped: true`)
    and the upload goes on: the objects are in no manifest this
    database builds, and the withdrawal is finished before any new manifest is written.
  - **Per item** (resolved items in selection order; `uploaded` ones are skipped, items in
    review are reported), each step in its own transaction, so a resume continues after the
    last recorded step:
    - the source-unchanged check (size and mtime as probed; a missing file counts as changed),
      before the item and again after every read of the file before its outcome is recorded;
      a changed file sends the item back to review (`return_item_to_review`: its rows and
      objects go). A file that cannot be stat-ed or read for another reason (an unreachable
      network share) is not a change: the request fails with `source_unreadable` (details: the
      item id) and re-sending resumes; a converted temp file that cannot be read gives
      `media_output_unwritable`. An object that does not verify is also checked against the
      source first. Media tool errors during the upload carry the item id in their details;
    - each `extract` job without a stored SRT: extracted, stored in `extracted_subtitles`
      (payload: the stream index), the job status becomes `extracted`;
    - each audio track a `transcribe` job uses without a verified object: an audio file is
      uploaded as it is (extension lower-cased; one the R2 layout's rule `[a-z0-9]{1,10}` does
      not allow, or an empty file, gives `audio_unusable`; codec: the probed first track's); a
      video track is converted into the temp folder (`<item>.a<track>`, `.mka` or `.flac`;
      codec: the track's, or `flac` after the fallback) and the temp file is deleted after the
      upload; duration: the probed container duration (0 when unknown). The target key is
      deleted first, so a HEAD after an ambiguous failure (a retried complete that gets
      `NoSuchUpload`, a lost response) can only see this request's object: such a failure
      counts as success when HEAD finds the object with the local size. The object is verified
      by HEAD size (`upload_unverified` otherwise) and recorded as a `verified` row;
    - the item moves to `uploaded`.
  - **Copy variant** (retry batches, M5.14): an item whose payload has `copy_sources` (the
    source batch's key and its `AudioObjectPayload` per track) copies each object server side
    (`CopyObject`) to `<id>/audio/<item>[.a<track>].<ext>`, verifies the size and records the
    source's payload; it has no source-unchanged check, since its audio is never read from the
    file. `CopySource.source_key` must be the layout's audio key of its track and extension
    (validated when the payload is built). A missing source object gives `r2_object_missing`;
    a track without a copy source gives `copy_source_missing` (details: item id, track).
  - **End.** Items still in review: outcome `items_in_review` (their ids), no manifest. A batch
    with `transcribe` jobs goes through the manifest step (outcome `ready`). A batch with only
    `extract` jobs moves `uploading` → `transcribed` without a manifest; a pending withdrawal is
    finished first under the runs lock, and while a live lease lists the batch it is refused
    with `run_active` (nothing more changes; re-sending resumes).
  - **Response**: the batch summary, the outcome, the items in review, the objects uploaded or
    copied and the subtitles extracted by this request, the objects the sweep deleted,
    and `sweep_skipped`. Progress per item: `upload_file` when it starts (the items done before
    it, the total, its path), `extract_subtitle` before each extraction, `convert_audio` before
    each conversion (no total yet), `copy_audio` before a retry's server-side copy,
    `upload_bytes` per part (bytes of the current object) and `upload_item` when it is done. `run_upload` on a batch past
    `uploading` is `wrong_phase`.
  - **Interruptions.** A kill or a cancel at any point leaves recorded steps only for objects
    that were verified; re-sending empties the temp folder, aborts open multipart uploads,
    sweeps unrecorded objects and continues, so the bucket ends with exactly the objects of an
    uninterrupted upload (tested by interrupting before and after every R2 and ffmpeg call).

- **Retry and cleanup** (`transcribe_ui/cleanup/`: `services.py` (the two handlers),
  `origins.py`, `planning.py`, `rows.py`, `retry.py`, `targets.py`, `known.py`, `unknown.py`,
  `manifests.py`, `stages.py`; requests `create_retry_batch` and `cleanup_cloud`, both open the
  database). No R2 or Runpod call runs inside a transaction.
  - **Retry request.** `create_retry_batch` names the source batch and its jobs (item id and
    language, at least one, each once). Under the source's batch lock (never waited for, so a
    cleanup of the source cannot run meanwhile) it looks for the retry batch of this source and
    job set: the batch payload's `retry_of` holds the source id and the sorted jobs, found with
    `json_extract`. A retry batch in `cleaned` no longer counts (its jobs can be retried
    again). An existing one past `uploading` is returned as it is (`created: false`, outcome
    `past_upload`, nothing done).
  - **New retry batch.** The source must not have `audio_deleted` (`audio_deleted`), must be
    `transcribed` or `downloaded` (`wrong_phase`), and every job must be a `transcribe` job of
    the source (`retry_job_invalid`, reason `no_such_job`) with status `failed` or `no_speech`
    (or an `ok` normal one that is careful advised, "Careful advice" above; else reason
    `not_flagged`; details: the job's index); each job's track needs a verified audio object of
    the source (`copy_source_missing`). The batch gets the source's scan root and
    path flavour, the jobs' languages and `retry_of`; each source item with chosen jobs becomes
    a new item (new ULID, so its own audio key) in phase `reviewed`, its payload copied with
    `copy_sources` set (the source's object key and `AudioObjectPayload` per track), its jobs
    `careful` on the same track, pending. Its id is the next free batch id of the clock (as
    `create_batch`) that R2 holds nothing under (`upload/start.py` `id_in_use`: the start check
    of `run_upload`, which never runs for a batch created in `uploading`); an id taken in R2 is
    skipped for the next one (up to 10, then `batch_id_taken`). The batch is committed in
    `uploading` before anything is copied.
  - **Copy and publish.** Under the retry batch's lock the handler reads its phase again: one
    that moved on meanwhile gives `past_upload`, one cleaned up meanwhile `wrong_phase`
    (nothing is copied into a cleaned prefix). Otherwise it runs `run_upload`'s resumable path (`upload/services.py` `continue_upload`: temp folder, stale multipart
    uploads, orphan sweep, the copy variant per item, then the manifest step). The response carries the retry batch's summary, `created`, the
    outcome (`ready`) and the objects copied. A kill or a cancel at any point is resumed by repeating the
    request (it finds the batch by `retry_of`) or by `run_upload` on the retry batch; no second
    retry batch is made.
  - **Cleanup order of locks.** `cleanup_cloud` takes the runs lock (bounded wait), then the
    batch lock of the id (never waited for). For a known batch the runs lock is held through
    the checks, the lease check and the transaction that records the cleanup, then released
    before the deletes: the recorded marker keeps every launch out, and the batch lock and the
    phase keep the manifest step out, so a long delete never
    blocks `refresh_status` (the deadline stop) or `cancel_worker`. The batch lock is held to
    the end. An unknown batch keeps both locks to the end (nothing local blocks a launch).
  - **Known batch.** Phases: `everything` from `uploading` on, again in `cleaned` (to finish an
    interrupted cleanup); `audio` in `ready`, `transcribed` and `downloaded`, refused while a
    transcribe job is `pending` (`results_pending`, details: the count). Both are refused while
    a retry batch of the batch is `uploading` with an item not `uploaded` (`retry_copying`,
    details: the retry batch). Neither is possible for a batch another computer removed from
    the cloud (`batch_removed_from_cloud`), and `audio` not for an adopted batch
    (`adopted_batch`; §3.9). Confirmations: `confirm` (the plain or the stronger form of
    "delete everything", §3.9 "Downloading twice"), and for `everything` on a `ready` or
    `transcribed` batch also `confirm_not_downloaded` while a transcribe job that did not fail
    has no recorded placement outcome (the rule that moves a batch to `downloaded`, §3.5;
    a `downloaded` batch never asks; both listed at once). The per-batch lease check (§3.9 "Run scope") refuses while a live lease lists the batch
    (`run_active`). Then one transaction records the
    intent: `audio_deleted` for both scopes (no retry can start from audio being deleted), the
    batch payload's `cleanup_pending` (the scope; shown in `BatchSummary`), and for
    `everything` the phase `cleaned` with `pending_withdrawal` cleared
    (nothing publishes the batch again). A last transaction after the last delete clears
    `cleanup_pending`. While any batch has it (a kill or an R2 failure in between: its manifest
    or audio may still be in R2), `plan_launch` and `launch_worker` refuse with
    `cleanup_pending` (details: `batches`, each `{batch_id, name}`, whose names the message
    lists), so nothing half deleted is transcribed;
    repeating the cleanup clears it. The rows stay (history; extracted subtitles stay
    downloadable).
  - **Deletes** (`stages.py`; each object checked before its delete, so what is gone is not
    counted; the cancel token before each delete; progress `delete_objects` per object). Known
    `everything`: abort multipart uploads under `<id>/`, the manifest, `_done.json`, the results,
    then everything left under `<id>/`; the batch's temp folder is emptied. `audio`: abort the
    uploads under `<id>/audio/`, delete its objects. Repeating an interrupted cleanup finishes
    it.
  - **Unknown batch** (Q28): only `everything` (`audio` gives `batch_not_found`). The id is a
    `BatchId` (else `invalid_request`); `batch_metadata/<id>.json` must exist
    (`batch_not_found`) and read through `reading.read_manifest` (`manifest_unreadable`) before
    anything is deleted; one confirmation (details: the file count, `known: false`); refused
    while a live lease lists it. It aborts the open multipart uploads, writes the marker
    `<id>/_deleting.json` (`layout.deleting_key`; not counted as a deleted object), deletes
    the manifest right after (the batch disappears for listings, adoptions and launches),
    `_done.json` (so no refresh moves a half-deleted batch to `transcribed`), the results and
    everything else under `<id>/`, and the marker last. A cancel before the manifest delete
    removes the marker again (best effort) only while the manifest is still there, so the
    batch stays as it was; with the manifest gone (another computer's cleanup of the same
    batch passed its point of no return) the shared marker is kept. The marker is shared and
    anonymous, so one race remains: another computer's cancelled cleanup may remove it in
    the short window between this cleanup's marker and its manifest delete, and if this
    cleanup then fails, its record is kept with objects but no marker (logged once, below).
    This is rare and accepted. The uploading computer deletes the marker whenever it reclaims its prefix
    (`finish_withdrawal`, before its own deletes, and `clear_leftovers`), so a stale marker
    cannot purge a withdrawn job or a new upload.
    The cleanup is also recorded locally (table `pending_cleanups`: the bucket, as the
    identity of the store it runs on, the batch id and when it started; written before the marker,
    dropped after it; `cleanup/pending.py`), since the batch is gone from every listing once
    its manifest is: `refresh_status` with `recheck` (start-up, Refresh now) settles every
    record of the configured bucket (another bucket's records wait until it is configured
    again), under the batch's lock (only tried) and unless a live lease lists it. An R2 error
    about one object keeps that record (logged) and the others go on; one about R2 itself
    (unreachable, the credentials, the bucket: `SETTLE_STOPPING_CODES`) stops the settling,
    logged once, and the refresh goes on. A store's identity (`storage/client.py`
    `bucket_identity`, `ObjectStore.identity`) is a SHA-256 of the normalised endpoint (scheme
    and host lowercased, default port and trailing slash dropped) and the bucket name, taken
    from the credentials the store was opened with: no second keyring read, and the endpoint,
    which carries the account id, is never stored. Manifest gone, marker there: the deletion passed its point
    of no return and was confirmed, so the rest is deleted without a question; manifest still
    there: the marker is deleted and the batch stays as it was; neither: nothing to do, once
    the bucket is proven to exist (`check_access`, once per refresh) and nothing is left under
    the prefix. Neither the manifest nor the marker while objects are left under the prefix
    cannot be told from an upload in progress (an uploader reclaiming its prefix, or two
    computers cleaning the same job, one of them deleting the shared marker): the record is
    kept and nothing is deleted, until the uploader publishes its manifest again (the record is
    then dropped) or the prefix becomes empty; repeating `cleanup_cloud` then gives
    `batch_not_found`, as below. This may last for good (an abandoned reclaim); it is
    accepted, and only the first refresh that keeps a record warns (the record's `noted`; later
    ones log at debug level). The
    record is then dropped, and the response lists the finished ones (`finished_cleanups`; the
    Cloud page notes them). A marker without a manifest is the proof that an interrupted cleanup left the
    rest, transcribed or not: repeating the request asks `cleanup_unknown_leftover` (details:
    `batch_id`, `known: false`) and deletes what the listing still shows. A prefix with
    neither a manifest nor the marker (perhaps another computer's upload in progress; an
    uploader never writes the marker) is never touched: `batch_not_found`. The known batch's
    cleanup keeps its order (manifest first); the local `cleanup_pending` marker resumes it.
  - **Another batch under a known id** (the known rule, §3.9 "Known batches"): the cleanup of
    the known batch, after its own confirmations, is diverted to the unknown path, which asks
    its own question on the request field `confirm_unknown` (`cleanup_unknown_batch` or its
    stronger form); the known batch's confirmations never cover it.
  - **Response**: the batch id, the scope, the batch summary (None for an unknown batch), the
    objects deleted and the multipart uploads aborted by this request.

### 3.4 Conversion

- Audio files are uploaded as-is (no re-encoding, original extension kept in the manifest).
- Video files: the audio stream is stream-copied, never re-encoded:
  `ffmpeg -nostdin -i <in> -map 0:a:<n> -c copy -vn -sn -dn -map_metadata -1 <tmp>.mka`.
  Matroska audio accepts practically every codec, which fixes STTCLI's hard-coded `.m4a`
  (that only worked for AAC). If the muxer rejects a codec, fall back to lossless FLAC.
- Audio track choice for multi-track videos comes from the review step. Distinct tracks
  become distinct audio objects.
- Embedded subtitle extraction:
  `ffmpeg -nostdin [-copyts] -i <in> -map 0:s:<n> -c:s srt -f srt pipe:1` for text codecs
  (`subrip`, `ass`, `ssa`, `mov_text`, `webvtt`, `text`); the SRT is read from stdout (no temp
  file). The file is probed first for its container start time. Up to 0.5 s (audio priming
  gives tens of milliseconds) `-copyts` keeps the cue times as stored, which without it would
  run late by that start; a later start (MPEG-TS and M2TS often begin at a second or more) is
  subtracted (ffmpeg's default without `-copyts`), since players count from the start of the
  file. Bitmap codecs (`hdmv_pgs_subtitle`, `dvd_subtitle`, `dvb_subtitle`, `xsub`) and unknown
  ones are transcribe-only.
- ffmpeg/ffprobe: bundled static LGPL builds inside each executable (GUI and CLI; the CLI needs
  them for `review_batch` and `run_upload`), at the root of the one-file archive. They are
  FFmpeg 9.1 built from the pinned upstream source by `scripts/build_ffmpeg.py` with the same
  component selection on all four platforms (§8): no GPL, nonfree or version 3 part,
  `--disable-autodetect`, every native decoder, demuxer, parser, muxer, encoder and filter,
  the `lavfi` input as the only device, no network; zlib is the only external library (static
  from its pinned source on Linux and Windows, the system's `libz` on macOS; Matroska needs it
  for zlib-compressed tracks) and the platform's thread library the only other one. Opus is
  encoded (only by the test media generator) with FFmpeg's native, experimental encoder, since
  `libopus` is not in the build. Resolution order: the
  path set in the settings, then the bundled build (`sys._MEIPASS` of a PyInstaller build),
  then `PATH` (development runs without a bundle), so a `PATH` ffmpeg of unknown version never
  silently replaces the tested one. A settings path that is not absolute on this computer or
  not a file is an error (`media_tool_not_found`, source `settings`), never skipped or looked
  up on `PATH`. The `PATH` search is the app's own: only absolute
  entries, never the current folder (Windows' `shutil.which` searches it first), `PATHEXT` on
  Windows. The tools are resolved when first used, so requests that need no media work without
  them. The composition root (`api/wiring.py`) gives `ToolLocator` a `load_overrides` that
  reads the two path fields of the settings file at every lookup (`SettingsStore.tool_paths`;
  other fields are not checked): a changed path applies to the next tool call, and a broken
  file or path field gives `settings_invalid` only to requests that run a tool (the warning is
  logged once per process).
- Media adapter (`transcribe_ui/media/`): the `MediaTools` port (`probe`, `convert`,
  `extract`), its ffmpeg adapter and a deterministic fake for golden flows. Processes run
  through an injectable `ProcessRunner`:
  - every ffmpeg/ffprobe process starts in its own process group, so the terminal's Ctrl+C
    reaches only the app; the runner polls the cancel token and the timeout every 0.1 s and
    kills the process itself, also when anything else interrupts the wait (a second Ctrl+C),
    together with everything it started (a package-manager shim such as Chocolatey's
    `ffmpeg.exe` runs the real ffmpeg as its own child):
    - POSIX: a new session (`start_new_session`; no `preexec_fn`, which is not thread-safe);
      the kill is `killpg(SIGKILL)`. The runner tracks every running tool, so the GUI's "Quit
      now" kills them before `os._exit` (`kill_running_tools`). A tool killed that way, or one
      that ends while the cancel token is set, gives `cancelled`, never a result (so no
      `media_tool_failed` is stored). If the app itself dies otherwise, a running ffmpeg is
      orphaned and runs to its end; this is accepted, since it writes only its own uniquely
      named partial file, which the next `run_upload` of its batch removes when it empties the
      batch's temp folder (§3.3 "Upload");
    - Windows: `CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW`, created suspended, put into a
      job object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, then resumed (ctypes, no
      dependency); the kill is `TerminateJobObject`, and when the app dies the OS closes the
      job and kills the tree;
  - timeouts (hang guards, not performance limits): probe 2 min; each conversion attempt and
    an extraction 1 h or, for a large file, as long as reading it at 2 MB/s takes;
  - a conversion writes `<name>.<ext>.<random>.part` (unique per attempt, so an orphaned ffmpeg
    can never write into a file a later attempt renames) and renames it into place on success
    (retried for up to 2 s on a Windows sharing violation); the partial file is removed on
    failure, timeout and cancel, so a finished name always means a complete file. The FLAC
    fallback runs whenever the stream copy exits non-zero (not after a timeout or cancel),
    since ffmpeg's wording of a muxer refusal is not stable across versions;
  - errors: `media_tool_not_found` (details `source`: `settings`, `search` or `start`),
    `media_tool_failed` (details: tool, operation, exit code and the last 500 characters of
    stderr), `media_tool_timeout`, `media_output_unwritable` (the output folder or file cannot
    be written), `media_index_invalid` (a negative track or stream index; nothing runs),
    `cancelled`.

### 3.5 Download and placement

Placement strategies (all produce a validated plan first, then execute it; conflicts are
reported before anything is written):

1. next to the original media file;
2. into a target folder mirroring the original tree (relative to the batch's `scan_root`,
   which the manifest stores);
3. into one flat folder;
4. into one flat folder, with chosen folder names joined by `_`: by default the X folders
   closest to the file (X = 1 initially; `C:\A\B\C\D\e.mkv`, X = 2 → `C_D_e.hu.srt`), or an
   explicit choice of folder levels;
5. custom: export a JSON plan (`source path`, `original folder`, `output folder`,
   `output file name`) for the user to fill in with an LLM, then import it. Import validation:
   schema, every item present exactly once, no unknown items, valid file names on the current
   OS (reserved names, forbidden characters, no `name:stream` alternate data streams), no
   duplicate targets, extension `.srt`, and every target, after resolving `..` and
   symlinks, inside the chosen output root.

Default output name `<stem>.<lang>.srt`. Existing target files are listed and skipped
unless the request says overwrite. Flat-mode name collisions are shown before download:
every colliding file gets its parent folder name as prefix (`A_movie.hu.srt`,
`B_movie.hu.srt`), adding levels until the names are unique. When no folder level separates
them (same folder, e.g. `movie.mkv` and `movie.mp4`, which also collide next to the media), the
source extension is added to the stem (`movie_mp4.hu.srt`) and the plan lists it.

Name rules for every strategy: X larger than the folder depth keeps every folder; characters
invalid on the target OS become `_`; a file name over 255 bytes is a plan error shown before
anything is written. Each subtitle is written to a temp file in the target folder and moved
into place, so an interrupted download never leaves a partial file.

Planner (`placement/`: `planner.py`, `custom.py`, `drafts.py`, `naming.py`, `probe.py`; the
download requests below wire it to the batches):

- Pure: `plan_placement(jobs, scan_root, options, rules, probe)` and
  `import_custom_plan(document, jobs, options, rules, probe)` (with `export_custom_plan` and
  `folder_levels`; `rules` is the target's `PathRules`, or a `TargetNames` that also carries the
  batch's own `path_flavor` in which the sources and the scan root are split, §3.9) return a `PlacementPlan` (one
  entry per job: source, target, outcome, rename reasons; and plan errors). The input is the
  planner's own models (item id, language, source path, subtitle state `available`, `empty`,
  `failed` or `pending`), not the batch model. The only I/O is the injected
  `PlacementProbe` (original folder exists, what is at a target, link resolution;
  `OsPlacementProbe` in production); the target-OS rules are the injected path-flavour rule
  (§3.2), so the Windows rules are tested on Linux. A plan with errors is never carried out.
- Strategy names: `next_to_media`, `mirror`, `flat`, `flat_with_folders` (the same names as
  the placement settings). `flat_with_folders` takes `folder_count` (X) or explicit
  `folder_levels` counted from the scan root (1 = the first folder below it; levels a file
  does not have are skipped), not both (levels with a `folder_count` other than 1 are
  refused). `mirror` and both flat strategies need an absolute `output_folder`
  (`output_not_absolute`); `next_to_media` ignores one, so settings pre-filled with an output
  folder still apply. The scan root and every source path must be absolute without `..`
  parts (`scan_root_invalid`, `source_path_invalid`), and every part of a source below the scan
  root a single name in the batch's flavour (not empty, `.` or `..`, no separator, drive or
  anchor: `source_path_invalid`), so no target leaves its folder. Another computer's batch
  cannot be placed next to its media (`no_local_sources`, §3.9). A
  source outside the scan root is `outside_scan_root` for `mirror` and `flat_with_folders`
  (`flat` places it without folder names).
- Names are worked out for every job, whatever its subtitle state, so a partial download (requirements "Subtitle download options")
  names files as a later one does. Collisions compare under the path-flavour rule
  (case-insensitive on Windows and macOS). In both flat strategies the colliding files get the
  names of their closest folders added (on top of the strategy's chosen ones), one level at a
  time until files of different folders differ; files that still collide (same folder) all get
  their source extension (`movie_mkv.hu.srt` and `movie_mp4.hu.srt`, also next to the media and
  in `mirror`). The steps repeat in rounds (at most 64) while a new name meets another file's
  (`movie_mkv.hu.srt` and a source `movie_mkv.avi`; `A_movie.hu.srt` and a root file
  `A_movie.mp4`). The entry lists the reasons (`folders`, `source_extension`). What still
  collides when no step changes a name is `duplicate_target` for every job on that target,
  whatever its outcome (names are fixed per job, so the collision is real before both
  subtitles exist). By then each name holds all its folders below the scan root, its stem and
  its extension, so this needs a `_` inside one of those names (from the source or a replaced
  character): `A_B/m.mkv` and `A/B/m.mkv`, or a root `A_movie.mkv` and `A/movie.mkv`.
- Generated names are made valid: forbidden characters (Windows `<>:"/\|?*` and control
  characters; POSIX `/` and NUL) become `_`; on Windows trailing dots and spaces become `_`
  and a reserved device name (`CON`, `PRN`, `AUX`, `NUL`, `COM0`-`COM9`, `LPT0`-`LPT9`, the
  superscript-digit forms, `CONIN$`, `CONOUT$`; also with an extension) gets `_` after its base
  (`CON_.hu.srt`). Name length is counted as the file system does: UTF-8 bytes on POSIX, UTF-16
  units on Windows. A name over 255 is `name_too_long`; on Windows a target path over 259
  UTF-16 units (MAX_PATH) or a target folder path over 247 (the 248 that folder creation
  allows, minus the NUL) is `path_too_long`, unless this process can use long paths (below,
  "Long paths"). The limits count only the target: the temp file the subtitle is first
  written to (`~<token>.tmp`, `TEMP_NAME_LENGTH` 11 ASCII characters, below) fits whenever the
  folder does (247 + 1 + 11 = 259). These name errors are reported for every job, whatever its
  outcome.
- Outcomes: `pending` → `not_finished` (requirements "Subtitle download options"), `failed` → `skip_failed`, `empty` →
  `skip_empty` unless `include_empty`; next to the media a missing original folder gives
  `skip_folder_missing` for that file while the others are placed (requirements "Subtitle download options"); an
  existing file → `skip_existing`, or `overwrite` when asked; a folder in the way is skipped,
  and asking to overwrite it is `target_not_a_file`; a target that cannot be checked (no
  permission) is `target_unreadable`, never a skip. These target errors are reported only for
  entries that would write. `PlanError.code` is a `Literal` of every code. Error messages name files by file name and language only (no folders), so
  golden files need no normalisation of messages.
- Custom plan: the export (`CustomPlan`, `version` 1) lists every job with `item_id`,
  `language`, `source_path`, `original_folder`, and `output_folder` (relative to the output
  folder chosen at import; pre-filled with the `mirror` folders) and `output_file_name`
  (pre-filled with the default name). A source `mirror` cannot place (outside the scan root,
  or not absolute without `..`) gets an empty `output_folder` (the output folder itself) for
  the user to fill in. Import errors, each with a message naming what is wrong:
  `custom_plan_schema` (invalid JSON, unknown fields, wrong version; locations and messages
  only, never input values), `custom_plan_duplicate_job`, `custom_plan_unknown_job`,
  `custom_plan_missing_job`, `custom_plan_source_changed` (`source_path` or
  `original_folder` edited), `custom_plan_invalid_name` (each folder part and the file name
  checked, not repaired: forbidden characters, `name:stream`, trailing dot or space, reserved
  names, length), `custom_plan_not_srt`, `custom_plan_outside_root` (the target, after
  resolving `..` lexically and links through the probe, must be below the resolved output
  folder) and `duplicate_target` (compared after resolving). Jobs are keyed by item id and
  language.

Long paths (`long_paths/`; requirements "Subtitle download options"):

- **State.** `Ports.long_paths` (`LongPathsPort`; tests inject a fake, so no test reaches the
  administrator prompt) answers this computer's `LongPathState`, read at every plan:
  `enabled` when `RtlAreLongPathsEnabled` (ntdll) is true, that is Windows' switch
  (`HKLM\SYSTEM\CurrentControlSet\Control\FileSystem` `LongPathsEnabled`) is on and the
  executable's manifest declares `longPathAware` (PyInstaller's default manifest and python.exe's
  do; the Windows smoke check `exe-long-paths` reads both release executables' manifests);
  `needs_restart` when the switch is on but this process does not use it (Windows reads it at
  process start); `disabled` when it is off; `not_applicable` off Windows (`NoLongPaths`). The
  real port (`long_paths/windows.py`) exists only on Windows. `needs_restart` assumes a
  long-path-aware executable (else a restart would not help), which `exe-long-paths` guarantees
  for the release builds. `test_long_paths_windows.py` reads the real switch and, with long
  paths in use, writes past MAX_PATH; ci switches them on for its Windows desktop leg and sets
  `REQUIRE_LONG_PATHS=1`, so there the switch must be `enabled` and the write must run.
- **Limits.** The download requests pass the state to the planner (`TargetNames.long_paths`):
  only `enabled` lifts the 259/247 limits of a Windows target; the 255 per-name limit stays. A
  `path_too_long` error carries `details.long_paths` (the state), and its message says what
  lifts it: `disabled` names the `enable_long_paths` request and the restart, `needs_restart`
  the restart. The writer, the cleanup glob and the target checks use plain paths: a
  long-path-aware process passes them through (no `\\?\` prefix).
- **Enabling.** `enable_long_paths` (no database) does nothing unless the state is `disabled`
  (response `state`, `changed` false). Otherwise it runs the system folder's `reg.exe add ...
  /v LongPathsEnabled /t REG_DWORD /d 1 /f` with the `runas` verb (`ShellExecuteExW`, hidden,
  COM initialised on the calling thread), so Windows asks for administrator rights, and waits
  up to 30 s for it: a declined prompt is `long_paths_declined`, a Windows error, a non-zero
  exit, a timeout or a switch still off afterwards `long_paths_failed` (`details.reason`). On
  success the state is `needs_restart`; the app is not restarted for the user.
- **GUI.** When the plan's `path_too_long` errors report `disabled`, the download page shows a
  note next to the plan's errors with "Enable long paths", which sends the request (disabled
  while it runs); once the answer (or a later plan) says `needs_restart`, the note asks for a
  restart and the button goes. A declined or failed request is shown in the note, and the
  button stays. After the restart the plan has no such errors. The CLI has no command of its
  own: the request runs through `run`, and the plan error's message names it.

Download (`placement/`: `services.py`, `sources.py`, `download.py`, `writer.py`, `recording.py`;
requests `plan_download`, `run_download`, `export_custom_plan`, `import_custom_plan`; all open the
database):

- **Phases.** Allowed in `ready` (the jobs whose results the last `refresh_status` recorded; the
  others are `not_finished`, requirements "Subtitle download options"), `transcribed`, `downloaded` (again, any number of times, with
  any strategy, requirements "Subtitle download options") and `cleaned` (only the extract jobs are planned: their SRT is in SQLite, the
  transcribed results are gone); any other phase is `wrong_phase`. A job's subtitle state comes
  from the database: a transcribe job's status (`ok` → `available`, `no_speech` → `empty`,
  `failed` → `failed`, `pending` → `pending`), an extract job's stored SRT. Sources are the items'
  paths, the scan root the batch's, the name rules this computer's (`Ports.path_rules`, with its
  long-path state `Ports.long_paths`), and the planner asks the real file system (`OsPlacementProbe`).
- **Requests.** `plan_download` (batch, `placement`: the strategy options with their defaults)
  returns the batch summary, the plan and the batch's folder levels below its scan root
  (`folder_levels`: each level with up to three of its folder names, sorted, and how many it
  has; `placement/levels.py`, split like the planner splits, names equal under the target's
  rule counted once), so a frontend offers `folder_levels` without splitting paths, and
  writes nothing. It and a `check_only` import check the cancel token before each file system
  question (`CancelCheckProbe`), so a plan replaced by a newer one stops early. `run_download` (the same, plus
  `confirm_overwrite`) carries it out. `export_custom_plan` returns the batch's custom plan and,
  with an absolute `path`, also writes it there as JSON (through a temp file, below;
  `custom_plan_unwritable` with the exception type). `import_custom_plan` reads the edited plan
  from an absolute `plan_path` (at most 32 MiB; `custom_plan_unreadable` with the exception
  type), validates it against the batch's jobs and `placement` (output folder, `overwrite`,
  `include_empty`) and carries it out; with `check_only` it only returns the validated plan, errors
  included. Plan, export and a checked import take no lock; `run_download` and
  `import_custom_plan` hold the batch lock (never waited for).
- **Carrying out** (`download.py`). A plan with errors is refused as `download_plan_invalid`
  (details: the plan errors) before anything is written. A plan that would overwrite files is
  answered with `needs_confirmation` (`confirm_overwrite`; details: the target file names) and
  nothing changes. Then job by job, in plan order, with the cancel token between jobs: the target
  is checked again first, before anything is read (next to the media the folder must still exist
  and is never created: else `skip_folder_missing`; a target that appeared since the plan is
  `skip_existing` unless overwriting); then the subtitle is read (an extracted one from SQLite, a
  transcribed one from `<batch>/results/<item>.<lang>.srt` in R2, opened on first use so a
  download of extracted subtitles needs no R2 credentials, an empty result as an empty file),
  written into place (`writer.py`, below) and the job's outcome (the planned skip, or what was
  done) recorded in its own transaction as a `placements` row (`not_finished` is no outcome).
  No R2 call and no file write happens inside a transaction.
- **Per-job failures.** A job that cannot be placed does not stop the others: a finished job
  whose SRT is gone from R2 (`subtitle_missing`) or a write the OS refuses
  (`download_write_failed`, with the exception type as `reason`: a target held open on Windows, a
  read-only folder, a link planted at the temp name) gets no outcome row and is listed in the
  response's `failures` (item, language, target, code, message naming the file by name only); the
  request still succeeds, and sending it again tries those jobs again. Failures that concern every
  job (R2 or its credentials, the database) fail the request. The response lists the jobs carried
  out with the outcome as carried out, the failures, and counts the files written, the skips and
  the jobs not finished; progress: one `download` event per job with its target.
- **Writing a file** (`writer.py`). The bytes go to a new temp file next to the target,
  `~<token>.tmp` with 6 random lowercase hex characters (a short fixed-length name, so a target
  that fits MAX_PATH never fails on its temp file's path), opened with `O_CREAT | O_EXCL` plus
  `O_NOFOLLOW` (POSIX) and `O_BINARY` (Windows), so a planted link or hard link at that name is
  never written through (the job fails instead) and two downloads never share a temp file; it is
  flushed to disk. A new file is moved without replacing anything: a hard link
  plus removing the temp file on POSIX, `os.rename` on Windows; a target created in between makes
  the move fail and the job `skip_existing`. On a file system without hard links the target is
  checked and replaced (a target created in that moment is replaced: accepted). An overwrite uses
  `os.replace` (which replaces an existing file on Windows too). On Windows a move refused for a
  sharing violation is retried for about 2 s (`state/files.py` `with_sharing_retries`). On POSIX
  the folder is synced after the move (`sync_folder`). A failed write removes its temp file.
  `export_custom_plan` writes its file the same way, replacing an existing one.
- **Interruptions.** A cancel, a failure or a kill keeps the outcomes recorded so far. Sending the
  request again plans anew: files placed before are existing targets (skipped unless overwriting,
  so their jobs get their outcome then). A temp file a hard kill left behind is removed by the
  next subtitle placement into that folder that writes a file, once it is 10 minutes old
  (`STALE_TEMP_S`; a younger one may be another download's): regular files named `~` + 6
  lowercase hex + `.tmp` (case-sensitively, also on Windows), and the target's
  `<name>.<token>.tmp` that earlier versions wrote.
- **Custom plan files.** `import_custom_plan` opens `plan_path` without waiting (`O_NONBLOCK`) and
  reads it only when it is a regular file (else `custom_plan_unreadable`, reason `not_a_file`: a
  FIFO would block under the batch lock), at most 32 MiB (reason `too_large`); a leading UTF-8
  byte order mark is ignored. With `check_only` it takes no lock, like `plan_download`.
- **The `downloaded` rule** (`recording.py`). A batch moves `transcribed` → `downloaded` (compare
  and set) when every job has a recorded outcome (placed, overwritten, or skipped as an existing
  file, a missing folder, an empty or a failed result) or its result failed. A failed job never
  blocks the batch: it can fail at `_done.json` after the last download (missing or unreadable
  result), and retry batches take failed jobs (requirements "Subtitle download options"). A batch whose
  every job failed therefore goes straight on to `downloaded`. `run_download` and
  `import_custom_plan` apply the rule after each download; `refresh_status` applies it in the
  transaction that moves a `ready` batch to `transcribed` (a batch downloaded in full while
  `ready` goes straight on), and to every `transcribed` batch whose lock is free (a download killed
  after its last outcome). Downloading again only adds rows; the phase never moves back, and
  `cleaned` stays `cleaned`.

### 3.6 Credentials

- R2 access key/secret, R2 endpoint/bucket and the Runpod API key are stored with `keyring`
  (Windows Credential Manager, macOS Keychain, Linux Secret Service) under the service
  `transcribe-ui`, one entry per credential (`r2_endpoint_url`, `r2_bucket`,
  `r2_access_key_id`, `r2_secret_access_key`, `runpod_api_key`). Storing a credential first
  deletes every entry it has (`delete_password` until none is left, at most
  `KEYRING_CLEAR_ROUNDS`): keyring's Windows backend keeps a credential under the bare service
  name, or under `<name>@transcribe-ui` once another credential took the bare target, and
  `set_password` copies the bare entry's old value to its compound target before overwriting
  it, which left a stale second Runpod key in the Credential Manager. Every store therefore
  ends with exactly one entry per credential (a stale compound copy is removed or overwritten by
  the next store of any credential). One lock serialises the stores and the keyring reads, so a
  read never sees a credential between its delete and its new write. The value in use is read
  first (best effort); if a delete or the write of the new value fails and the keyring no longer
  answers the old value, it is written back (best effort, logged when that fails too; when the
  keyring still answers the old value it is not written again, which would add a duplicate on
  Windows), and the store answers `keyring_failed`. Non-secret settings live in a
  JSON config file in the user config dir. (`credentials/store.py`; the backend is injected:
  `keyring.get_keyring`, created on first use; tests use an in-memory one.)
- Environment fallback, per credential: the keyring entry wins when it is set; otherwise the
  environment variable of the same name as in `.env` and the worker (`R2_ENDPOINT_URL`,
  `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `RUNPOD_API_KEY`) is used. Values
  are stripped of surrounding white space; empty means unset. A keyring that is missing
  (`NoKeyringError`: headless Linux, WSL) or fails (locked, D-Bus or Windows API errors) is
  reported and skipped, so the environment still serves. Development uses an uncommitted
  `.env`. The optional pods-only terminate key (plan m5 §1 "Runpod keys") is added only if M4
  shows the pod-scoped key cannot delete its own pod (from A3b the pod-scoped key is also used
  by the worker to cancel its run's other queued pods, §5.2).
- Requests (all DB-free):
  - `store_credentials`: any subset of the five, keys and secrets as `SecretStr`, at least
    one. Endpoint: an ASCII `https` URL with only a host (and port), stored without a trailing
    slash; bucket: R2's naming rule; keys: ASCII without white space or control characters
    (they go into HTTP headers; a stored non-ASCII value is `credentials_invalid`), at most 1024
    characters (fits the Windows Credential Manager limit). The response names what was
    stored. No keyring → `keyring_unavailable`, whose message names the environment variables
    to set instead; a backend failure → `keyring_failed`; both list what was written before.
  - `credentials_status`: the keyring state (`available`, `unavailable`, `failed`), per
    credential its environment variable and source (`keyring`, `environment`, `missing`), and
    `runpod_key_set` (`Lookup.runpod_key_set`, the rule `runs/cloud.py` `runpod_key_set` also
    uses: the key was found, or the keyring failed while reading, so it may hold it). Every
    GUI area reads that field: the Cloud page's key and the settings area's cloud setup (a
    failed keyring offers the cloud setup, whose check reports the keyring's error). `r2_set`:
    every R2 credential found, or the keyring failed; without it the Cloud area's start-up
    sends no `refresh_status` (nothing in the cloud can be checked; the first-start wizard asks
    for R2), and the settings area opens the first-start wizard (one rule for both areas).
  - `check_credentials`: per service an outcome `ok`, `read_only` (Runpod only: a "Read Only"
    key, code `runpod_key_read_only`, details `missing_scopes`; "Read-only key" with "Status
    only: ..." on the accounts page instead of a list of missing permissions), `missing` or
    `failed` with the error code and message (a failed check is a success response). It may carry any credential
    field of `store_credentials` (`CredentialValues`, the same validation and
    `hide_input_in_errors`): a given one is tried instead of the stored one, for this check
    only (source `request`), nothing is stored, and fields left out come from the store; the
    CLI's request file takes the same fields. R2 lists one key of the bucket
    (`r2_auth_failed`, `r2_access_denied`, `r2_bucket_not_found`, `r2_unreachable`,
    `r2_failed`); Runpod probes every scope of `REQUIRED_SCOPES`, three at a time (`runpod/scopes.py`:
    no endpoint tells a key's scopes; each read scope lists its collection, the pods with
    `limit=1`, and only a 2xx grants it; each write scope deletes an id no Runpod id or name
    can be, with a space in it (sent as one quoted path segment), so nothing is ever created,
    changed or deleted, and a 2xx or any 4xx but 401, 403 and 429 grants it (observed: 404
    with the scope, 403 without it; a 3xx is an unexpected answer); a 403 is
    a missing scope; `research/runpod.md`). A 401 anywhere wins (`runpod_key_rejected`), then
    any other failure (429, 5xx, a transport error, an unexpected answer to a listing:
    `cloud_unreachable`), then the missing scopes: every one named in one
    `runpod_key_missing_scope` (details `missing_scopes`, in that order; the accounts page
    lists them, each with what it is for), or, when all nine are refused,
    `runpod_key_refused` (blocked key, restricted account or no scope at all)
    (`runpod_key_rejected`, `runpod_key_refused`,
    `runpod_key_missing_scope`, `cloud_unreachable`; `credentials_missing` /
    `credentials_invalid` from the store). Each check's client makes 2 attempts with a 5 s
    connect and a 10 s read timeout (the Runpod check waits at most 1 s between them, even for
    a 429 asking for more, and stops on the request's cancel token), so a hanging service is
    reported within about 30 s (an unreachable host within about 10 s); the transfer clients
    keep the worker's limits (§6), the Runpod client its own (§3.7).
  - Operations that need credentials get `credentials_missing` (names the credentials and
    their variables) or `credentials_invalid` (names the credentials and their sources) from
    the store.
- Values never leave the store except to the client that uses them: no response, error
  message, error detail, exception message, traceback or log record contains one (the
  endpoint and bucket included). A key that is only `*` characters (a masked value pasted
  back) is refused. Validator messages are fixed texts; the request union and the credential
  models set `hide_input_in_errors`, so even `str(ValidationError)` omits the input; SDK error
  texts are never passed on (§6). Regression tests feed sentinel values through every
  validator and every flow and search responses and DEBUG-level logs for them.
- **Read-only key** (watch-only mode, M8.10; requirements "Runpod backup volume and read-only
  key"): a key with every read scope of `REQUIRED_SCOPES` and none of `WRITE_SCOPES`
  (`runpod/scopes.py` `key_access`: `full`, `read_only`, `limited`) is a "Read Only" key. It
  reads everything the Cloud page shows (runs, the machines list, `refresh_status`,
  `plan_launch`, `cloud_setup_status`); R2 is not affected.
  - `check_runpod_key` (DB-free; optional `runpod_api_key`, probed instead of the stored one
    and not stored): `access` and `missing_scopes`; a key refused every probe is
    `runpod_key_refused`, other failures as the check's.
  - Every Runpod write is refused with `runpod_key_read_only` ("needs a Runpod key with write
    permission"), whatever the frontend: `runpod/write_access.py` `RefusingReadOnly` wraps the
    write requests (`setup_cloud`, `launch_worker`, `cancel_worker`, `terminate_pod`,
    `cancel_queued_pod`, `delete_backup_volume`); a `runpod_key_missing_scope` naming a write
    scope makes it probe the key's scopes (check limits) and answer `runpod_key_read_only` for a
    read-only key; a key lacking only some write scopes, or probes that fail (a cancel
    included), keep the missing-scope answer.
  - `launch_worker` and `delete_backup_volume` probe first (`refuse_read_only_key`, the whole
    probe set with the check's limits), so a read-only key is refused before it is asked to
    confirm or anything is recorded. That pre-check fails open: only a consistent probe set
    (every read granted, every write refused with a 403) refuses, and probes that fail, or
    answer anything else, let the request go on (a key with the write scopes answers the probes
    404, observed, `research/runpod.md` item 9). The pod request's (or the
    delete's) own 403 is then refined by `RefusingReadOnly`; a refused pod request ends the run
    `launch_failed`, and its lease is deleted (`runs/lease_release.py`).
  - The desktop's own deadline stop (`refresh_status`, `runs/deadline_stop.py`) is still tried
    with a read-only key (one call per poll, so a key with write permission stored meanwhile
    stops the pod; once `runpod_key_read_only` is recorded, a repeated refusal is not probed
    again); its refusal is refined and recorded as the run's `stop_error`
    (`runpod_key_read_only`) without failing the refresh (the pod-side layers, §5.2, stop the
    pod). The GUI never offers a stop to a read-only key.
- The desktop's Runpod API key needs these scopes (OpenAPI `security` of each operation):
  `pods:read`, `pods:write` (pods and queued pods), `templates:read`, `templates:write`,
  `secrets:read`, `secrets:write`, `volumes:read`, `volumes:write` (only `setup_cloud` writes
  templates, secrets and volumes) and `catalog:read` (GPU price). A 403 names the missing scope
  (`runpod_key_missing_scope`); a 401 is `runpod_key_rejected`. A separate pods-only terminate
  key for the pod exists only if M4 shows the pod-scoped key cannot delete its own pod (the
  run's claimant also reads its pod and cancels its run's other queued pods with it, §5.2).
- The Runpod requests take the API key (and `setup_cloud` the R2 credentials) from this
  credential store (`Ports.credentials`: keyring first, then the environment). `setup_cloud`
  checks all five first, so one `credentials_missing` names every missing one.

### 3.7 Launching the worker

- Runpod **REST API v2** (`https://api.runpod.io/v2`; v1 was retired on 2026-11-15) through a
  thin typed `httpx` client (`transcribe_ui/runpod/`: `client.py` with `pods.py` and
  `account.py` per resource, `session.py` for the HTTP session, `calls.py` for the calls and
  the host check, `retry.py` for the policy, `timing.py` for waits, clock and cancel,
  `parsing.py`, and `wire.py`/`bodies.py` for the bodies read and sent). The key is sent only
  over https to exactly `api.runpod.io` (host compared case-insensitively; no port, no
  trailing dot, no other Runpod host), checked for the base URL and again for every request;
  redirects are never followed; environment proxies are ignored when a test transport is
  injected; error messages name the call and the status or exception type only (no URL,
  header or body), and errors are raised outside `except` blocks, so no exception chain
  (`__cause__` or `__context__`) keeps a request or a response. Lists follow
  `pagination.nextCursor` (at most 100 pages).
- Retries: reads, deletes and updates (PATCH is idempotent) retry a 429 after `Retry-After`
  (delta seconds or an HTTP date measured against the injected clock, clamped to 0-60 s; a
  missing, unreadable or non-finite value backs off instead), a 5xx or a network failure with
  backoff (1, 2, 4, 8 s), up to 5 attempts; other 4xx are final. A create retries only a 429
  and a failure to connect (`ConnectError`, `ConnectTimeout`, `PoolTimeout`: nothing was
  sent). A timeout, a 5xx, a redirect, a drop after sending, or a 2xx whose body does not
  parse (the object exists) raises `AmbiguousCreateError` and is never re-sent. Waits go
  through an injected wait that ends early on the request's cancel token, and no attempt
  starts once it is set (`cancelled`), so a cancel never lags behind a long `Retry-After`;
  tests record the waits instead of sleeping. A create's retries are per create, unchanged; the
  launch sequence ("Launch" step 5) bounds them with its budget: one create takes at most
  `CREATE_BOUND_S` (440 s: 5 × (10 s connect + 30 s read) + 4 × 60 s `Retry-After`) in normal
  operation.
- Bodies read from the API keep only the fields the app uses: a pod's `env` (R2 secrets and
  the pod-scoped key) is never parsed, template env values are `SecretStr`, and no response,
  log line or error message contains env values, keys or R2 secrets. Templates are validated
  only after filtering by name, so an unrelated template of an unexpected shape cannot fail
  the setup.
- Cloud setup (`setup_cloud`, `cloud_setup_status`; DB-free, stateless, nothing stored
  locally): by fixed names, the Global Volume `transcribe-ui-backups`, four Runpod secrets
  holding the R2 endpoint, bucket, access key id and secret (`transcribe_ui_r2_*`, from the
  desktop's credentials: the one bucket-scoped token the desktop and the pod share, A18) and
  the template `transcribe-ui-worker-schema-<contracts major>-claim` (image
  `markfazekasgh/transcribe-ui-worker:schema-<contracts major>-claim`, `startSsh`/`startJupyter`
  false, env `R2_*` = `{{ RUNPOD_SECRET_transcribe_ui_r2_* }}`). The template name carries the
  major, so app versions of different contract majors keep their own template instead of
  rewriting one back and forth, and `-claim`: the image tag is first pushed with the claim
  (§5.1), so no host holds a non-claiming image under it, and a desktop before A3b (template
  without `-claim`) and a later one never mark each other's template `outdated`; the first
  start after the upgrade finds the template `missing` and asks for the cloud setup. `setup_cloud` creates what is missing, always rewrites the
  secret values (they are write-only, so a change cannot be detected; a token rotation is a
  re-run), and updates an outdated template (image, `env` entries the app sets, `startSsh`,
  `startJupyter`; other env entries are ignored, so merge or replace on PATCH does not
  matter). Duplicate secrets and templates are deleted: of secrets the exact-name match is
  kept before case variants (Runpod compares names case-insensitively), then the oldest
  (`createdAt`, then id); of templates (no `createdAt`, ids not ordered by age) a stable pick
  that prefers one already up to date, then the lowest id. A duplicate template still in use
  (400) stops with `cloud_object_in_use`. `setup_cloud` never deletes a Global Volume (they may
  hold result backups; only `delete_backup_volume` does, on request): several with the app's
  name stop `setup_cloud` with
  `cloud_volume_duplicated`, listing their ids, and the user removes the unwanted ones in the
  Runpod console (Storage page) and runs the setup again (Q29; no other handling). An
  ambiguous create, or a 409 on a secret name the list does not show yet, stops with `cloud_setup_interrupted`; a re-run adopts the object, or (during list
  lag) creates a second one that the run after removes (for a volume: reported as duplicated).
  `cloud_setup_status` reports each object as `ok`, `missing`, `outdated` (with field names) or
  `duplicated`; `require_cloud_setup` gives `launch_worker` the template and volume ids, or
  refuses with `cloud_volume_duplicated` (the same message with the ids), `cloud_not_set_up` or
  `cloud_setup_outdated` (duplicates included), so no pod mounts an arbitrary volume.
- **Delete the backup volume** (`delete_backup_volume`, M8.10; `runs/backup_volume.py`,
  `runs/volume_use.py`; field `confirm_volume_ids`; database route, so it runs under the runs
  lock and no launch of this computer starts in between): a read-only key is refused first
  (`refuse_read_only_key`, failing open, §3.6); the volumes named `transcribe-ui-backups` are
  listed (none: `deleted_volume_ids` empty, nothing asked); the volume must be unused, else
  `cloud_volume_in_use` (details `run_ids`, `pod_ids`, `queued_pod_ids`): a local run that has
  not ended (its pod may still be created; the status alone is read, `open_run_ids`), a pod of
  the app in any status but `TERMINATED` (a stopped pod keeps its mount) or a queued pod of the
  app that may still lead to a live pod (the run activity's rule, `runs/pods.py`
  `queued_pod_active`: a deployed one whose pod the list, read first, does not show yet is
  looked up by id); unless `confirm_volume_ids` names exactly the volumes listed now, the
  answer is `needs_confirmation` (code `delete_backup_volume`, field `confirm_volume_ids`,
  `set_to` and details `volume_ids` the ids, details `changed` when other ids were confirmed:
  no volume is deleted that the question did not show; the backups are lost for good, the
  subtitles in R2 and downloaded ones stay, the next start needs the cloud setup again); then
  every volume of that name is deleted (`DELETE /v2/global-volumes/{id}`; a 404 counts as
  deleted, Runpod's 409 for a volume still mounted is `cloud_volume_in_use` with its id). A
  failure part-way leaves the rest; sending again asks about what is left. Afterwards
  `cloud_setup_status` shows the volume `missing` and `launch_worker` refuses with
  `cloud_not_set_up` until `setup_cloud` creates a new, empty one.
- `runpod/check.py` is the Runpod check of `check_credentials` (§3.6; the scope probes of
  `runpod/scopes.py`, run concurrently, bodies not parsed, 2 attempts each, 5 s connect and
  10 s read timeouts).
- `POST /v2/pods` with: `gpu {id: <one GPU type>, count: 1, minCudaVersion: "12.8"}` (excludes
  hosts that report an older CUDA, such as A5000 hosts on 12.4), `cloud: SECURE` (on-demand;
  spot no longer exists), `disk: 60`, the Global Volume mount, the template (which alone pins
  the image tag), non-secret env, and, on the launch's last step only, `queue: {expiresAt: now +
  N h}` for **deploy when available**; the user sets the wait at every start, 5 min to 24 h
  (A19), default 1 hour. A create takes one GPU type and `queue` belongs to that one create, so
  the launch sends one create per checked GPU ("Launch" step 5). The GPU types are seven Secure
  Cloud candidates (`runs/constants.py` `GPU_CANDIDATES`, injected through the Runpod port
  `RunpodAccess.gpus`; speed factors from `docs/gpus.md`): RTX A4500, RTX A5000, RTX A4000, RTX
  4000 Ada, RTX 3090, RTX PRO 4500 Blackwell, RTX 4090. A 202 response means "queued";
  the app shows the queued state and can cancel it (a queued pod that deploys during the cancel
  is terminated; the run counts as cancelled only once that is verified). Before starting, the
  app shows the total audio duration and an estimated cost range for confirmation; there is no
  in-app spending limit (the account's own limit applies). SSH uses Runpod's proxied basic SSH,
  so no port or sshd is configured.
- Pod name (`transcribe_contracts.pods`): `transcribe-ui-<run_id>-until-<YYYYMMDDTHHMMZ>`,
  the run's ULID and a UTC deadline rounded up to the whole minute (61 characters; the v2 spec
  sets no maximum, the builder keeps to 63). A queued pod carries the same name as the pod it
  deploys. The deadline is the moment after which nothing legitimate can still be running: the
  queue's `expiresAt` + `MAX_RUNTIME_S` (which includes the start-up allowance for the image
  pull and model load) + 10 min, rounded up. Every step of the launch uses the launch's
  `expiresAt` (only the last carries `queue`), so a pod that starts at once at any step gets the
  same deadline; the pod may deploy just before the queue expires. The
  external reaper (§5.2, layer 4) relies on this name alone; the parser returns nothing for
  any other shape. A deadline must lie at most 32 days after the creation of the pod or
  queued pod (the reaper's plausibility cap, §5.2).
- Single worker at a time: `launch_worker` refuses while a live pod (any status but
  `TERMINATED`) or a `QUEUED` queued pod named `transcribe-ui-*` exists, so two workers never
  process the same batch (result writes are also conditional, see §4).
- Creating calls are never re-sent after an ambiguous failure (timeout, 5xx, connection drop
  after sending), since a lookup can miss a pod still being created. The run is recorded
  locally (run id, pod name, status `launching`) before the `POST /v2/pods`; after such a
  failure the app looks the name up in `GET /v2/pods` and `GET /v2/queued-pods` and adopts
  what it finds, otherwise the run stays `launching` and later status checks resolve it; it
  counts as failed only after a settling delay and two empty lookups. The cloud setup's
  template, secret and Global Volume creates stop the same way; a re-run looks them up by their
  fixed names and removes duplicates.
- The template carries no mounts (template mounts can only be persistent volumes); the Global
  Volume (`transcribe-ui-backups`) is looked up by name and mounted through `mounts.global`
  in the create body.
- The desktop app is a further line of defence against a forgotten pod: it stores the pod /
  queued-pod id, polls status and the worker's `status.json`, terminates at a deadline (first
  seen running + `MAX_RUNTIME_S` + a margin, capped by the pod name deadline), and on
  startup reconciles `GET /v2/pods` and `GET /v2/queued-pods` and offers to terminate or cancel
  stragglers. This layer only works while the app is running; a queued pod may start while it
  is closed, which is why the pod-side layers (§5.2) must be sufficient on their own.
- "Start transcription" launches one worker for every manifest in `batch_metadata/` without
  `_done.json`; the worker processes only the batches its lease lists (§3.9 "Run scope"), so the
  estimate and `MAX_RUNTIME_S` cover exactly them, including batches this computer does not know (listed
  separately, Q28, §3.9). The app shows:
  waiting for a machine (cancellable), starting, transcribing (batch, file, elapsed time,
  cost so far), finished or failed.
- **Run activity** (`transcribe_ui/runs/activity.py`, with `pods.py`, `heartbeats.py` and
  `leases.py`; `check_activity`): used only by `launch_worker` (cleanup and the withdrawal use
  the per-batch lease check, §3.9 "Run scope"), always under the runs lock (checked: `LockRegistry.holds_runs`,
  else `LockOrderError`). It returns every sign of a live run (`RunActivity.sources`: kind,
  name, status and the run id, so a refusal can name the run); none means inactive. A run is
  active when:
  - a local run's status is not final (final: `finished`, `failed`, `cancelled`,
    `launch_failed`; a status this version does not know counts as active);
  - the Runpod lists hold a `transcribe-ui-*` pod in any status but `TERMINATED`, or a
    `transcribe-ui-*` queued pod in any status but `FAILED`, `EXPIRED` and `CANCELLED` (an
    unknown status counts). A `DEPLOYED` one is over once its name deadline has passed (no
    lookup). Before that: if its pod is in the pod list under any name, that pod's status
    decides (an app pod counts as itself); without a `podId` it counts; otherwise its pod is
    looked up by id (`GET /pods/{id}`): live counts, `TERMINATED` does not, and a 404 counts
    until `DEPLOY_SETTLE_S` (10 min) after the deploy (`resolvedAt`; a missing or later
    `resolvedAt` keeps it counting), since a pod missing right after a deploy may be list lag.
    The plan's "404 after the pod was seen" is implemented as this settle time, which needs no
    memory of earlier sightings (a pod that ran while the app was closed was never seen). The
    lookup is made for every such entry until its deadline, so a skewed local clock or a pod
    the list leaves out cannot make a billing pod look gone;
  - a `runs/*/status.json` written (R2 `LastModified`, kept in `ObjectInfo.modified`) within
    `HEARTBEAT_STALE_S` (10 min) + `HEARTBEAT_MARGIN_S` (5 min) of the clock either cannot be
    read (invalid or another schema major: fail closed) or has a non-final state with an
    `updated_at` at most `HEARTBEAT_STALE_S` + `HEARTBEAT_MARGIN_S` before the clock (the margin
    covers a worker clock behind this one). An `updated_at` ahead of the clock counts, but is
    taken as at most the run's `deadline_at` + the margin. An older object never counts,
    readable or not, so a broken or far-future heartbeat cannot block for ever;
  - a run lease counts (`runs/<run_id>/launch.json`, kind `lease`; §3.9 "Run scope"), another
    computer's included, except one written more than `LEASE_LAUNCH_WINDOW_S` (1580 s:
    `LAUNCH_SETTLE_S` + `LAUNCH_SEQUENCE_BUDGET_S` + `CREATE_BOUND_S` + `HEARTBEAT_MARGIN_S`, the
    latest create of a launch sequence, its list lag and the clock difference to R2) ago whose
    run has no live entry in the Runpod lists (its pod was never created or is gone), so a
    stale lease does not block Start for hours.

  The check fails closed: a Runpod list or lookup that fails (after the client's retries)
  or an R2 list or read that fails raises `cloud_unreachable` (details `part`: `runpod` or
  `r2`, `cause`: the error code, e.g. `runpod_key_rejected`), never "inactive". The launch opens R2 and the Runpod
  API with all five credentials in one lookup (`runs/cloud.py` `open_cloud_client`; no call yet,
  so a credentials error changes nothing).
- **Launch scope** (`transcribe_ui/runs/scope.py`, `manifests.py`; `read_launch_scope`): what
  the next run processes, read the way the worker plans (§5.3). For each object under
  `batch_metadata/`: a key that is not a manifest key is unreadable (`not_a_manifest`); a batch
  with `_done.json` is skipped; a manifest of another major (`unsupported_schema`) or an invalid
  one (`invalid`) is unreadable and not counted; otherwise every job whose result JSON is not
  listed under `<id>/results/` is pending (with its mode and audio duration). A leftover
  manifest a pending withdrawal will delete counts as absent. Each batch says whether this database knows it (`known`; unknown ones are
  another computer's, Q28; the rule is §3.9 "Known batches"), the `name` a known batch is shown
  with (`BatchSummary.name`, read in the transaction that recognises it; None for an unknown one,
  whose name is not known here: frontends show its id; not part of the fingerprint, so a rename
  does not unconfirm a plan) and its file count. The
  fingerprint is the SHA-256 of the sorted covered batch ids, the sorted pending jobs (`<batch>/<item>/<language>/<mode>`) and the total
  pending duration (3 decimals): a new result or another batch changes it.
- **Plan and estimate** (`runs/planning.py`, `estimate.py`, `gpu_options.py`; request
  `plan_launch`, DB, no lock, reads only; fields `test_mode`, `gpu_types`): the launch scope,
  `MAX_RUNTIME_S`, the GPU options, the cost range and the wait bounds (default 1 h, 5 min to
  24 h, A19). `MAX_RUNTIME_S` = 20 min start-up
  allowance + per pending job (audio × 0.2 × 2 + 60 s), `careful` jobs counted 3 times
  (`CAREFUL_WEIGHT`: careful decoding takes about three times the GPU time of normal mode,
  about 12 against 34 times real time on the A5000), capped at
  24 h; test mode a fixed 2 h. Cost = price per hour × (5 to 20 min start-up + weighted audio ×
  0.03 to 0.1, Q47: normal mode ran about 30–34 times real time in the architect's long run,
  `research/runpod-run-2026-11-30.md`), rounded to cents; in test mode the pod stays up for its
  whole 2 h, so that replaces the audio term. On each GPU the audio term is divided by its
  speed factor. Prices: one `GET /v2/catalog/gpus` gives every candidate's Secure price; any
  failure of that call (a key error included), a missing entry or an unusable price gives that
  candidate's fallback (`GpuCandidate.fallback_price_usd`, the list of 2026-11-30) with a `note`
  (the plan is informational; the launch reports key errors itself).
  - The GPU options (`gpu_options`, every candidate): the cost per 100 h of audio
    (`per_hundred_hours_usd` = price × (`EXPECTED_STARTUP_S` + `HUNDRED_HOURS_AUDIO_S` ×
    `EXPECTED_REAL_TIME_FACTOR` / speed factor), an average for comparing GPUs), computed exactly
    (fractions of the decimal prices and factors); the options are ordered by it, cheapest first
    (equal figures keep the list's order), so the order does not depend on the run's size. Each
    has its price and source (a catalog price of 0 or below is not used), speed factor and
    `speed_source` (`measured`, `article`,
    `derived`), `cost_ratio` (over the cheapest's, 4 decimals, for display), `extra_percent`
    (rounded up from the exact ratio), `above_cost_ratio`
    (exactly `option × 10 > cheapest × 13`, `COST_CONFIRM_RATIO` 1.3, the architect's 30%), its
    own cost range on these jobs, `checked` and `required` (the cheapest only).
  - `gpu_types`: the ids checked besides the cheapest, which is always checked; order and
    repeats do not matter; an id that is not a candidate gives `gpu_type_unknown` (details
    `unknown`, `candidates`) before anything else. Empty means the cheapest only, never the
    remembered set (the same request gives the same response from every frontend).
  - The plan's `cost` is the range across the checked GPUs (least low to largest high); with
    more than one checked, its high end adds the losers' bound (plans/secure-gpus.md §5a "The
    cost question"): the checked GPUs' prices but the lowest × `LOSER_STARTUP_S` (5 min), the
    start-up a pod that loses the claim costs before it ends itself. Its
    price the cheapest's, its source `fallback` with a `note` naming the checked GPUs on their
    fallback price, else `catalog`.
  - `get_recent_gpus` (no database, a local handler: it reads `recent_gpus.json` in the data
    folder and the port's candidate list) answers the GPUs of the last start that set
    `remember`, without ids that are no longer candidates (`runs/recent_gpus.py`; a missing or
    broken file answers an empty list).
- **Launch** (`runs/launch.py`, `starting.py`, `creating.py`, `pod_body.py`, `records.py`,
  `payloads.py`;
  request `launch_worker`: `wait_s`, `test_mode`, `gpu_types`, `remember`, `confirm_fingerprint`,
  `confirm_gpu_cost`). Under the runs lock
  for the whole sequence, no transaction across a Runpod or R2 call (first, as in `plan_launch`,
  a batch with `cleanup_pending`, an interrupted cloud cleanup, gives `cleanup_pending`, §3.3):
  1. the activity check: any sign of a run (a straggler included) gives `run_active`, an
     unreadable cloud `cloud_unreachable`;
  2. `require_cloud_setup` (template and volume ids, or `cloud_not_set_up`,
     `cloud_setup_outdated`, `cloud_volume_duplicated`);
  3. the plan again: no pending job gives `nothing_to_launch` (before any confirmation); a
     missing or different `confirm_fingerprint` gives `needs_confirmation` (field
     `confirm_fingerprint`, details `plan`, the message saying when the plan changed), and
     nothing changes. Before the activity check (step 1), the key's scopes are probed
     (`runs/guards.py` `require_can_start`): a read-only key is refused
     (`runpod_key_read_only`, §3.6) before it is asked or anything is recorded; probes that fail
     let the launch go on. The plan's `fingerprint` hashes the scope's fingerprint, `MAX_RUNTIME_S`,
     the test mode, the checked GPU ids in order and the checked ids above the cost ratio, so a
     plan confirmed without test mode, on other GPUs, or before a price change that reordered
     them or moved one across the line, cannot start. A checked GPU above the cost ratio also
     needs `confirm_gpu_cost` (the same fingerprint): otherwise `needs_confirmation` lists
     `launch_gpu_cost` (details `gpu_names`, `per_hundred_hours_usd`, `extra_percent` rounded up,
     `cheapest_name`, `cheapest_per_hundred_hours_usd`, `ratio_percent`; its text ends that the
     machine starts on the first free GPU from the top and, if none is free, waits for all the
     checked GPUs and takes the first that frees up, which may be a dearer one), after
     `launch_plan` when that is asked too; every start with such a set asks (`runs/confirming.py`). The plan's
     confirmation names the checked GPUs (details `gpu_types`, `gpu_names`); `gpu_types` is
     checked before the lock (`gpu_type_unknown`);
  4. the run row (`launching`, run id from the id source, pod name with the deadline, payload
     `RunPayload`: runtime, test mode, wait, queue `expiresAt`, name deadline, covered batch
     ids, fingerprint, pending duration, estimate, `gpu_candidates`: the checked ids in the
     plan's order) is committed; the lease
     `runs/<run_id>/launch.json` (the covered batch ids, the name deadline) is written next (a
     failed write makes the run `launch_failed` with nothing created, §3.9 "Run scope");
  5. the launch sequence (`runs/creating.py`, `launch_walk.py`; plans/secure-gpus.md §5, §5a):
     one `POST /v2/pods` per step with the body of plan m5 §1 (template id, no image; GPU with
     `minCudaVersion` 12.8; `SECURE`; 60 GB disk; the Global Volume at `/workspace`; env
     `TRANSCRIBE_RUN_ID`, `MAX_RUNTIME_S`, `KEEP_POD_ALIVE`), all with the run's pod name and
     bodies identical but for `gpu.id` and round 2's `queue`. Round 1: each
     checked GPU in the plan's order without `queue` (none with only the cheapest checked).
     Round 2, when round 1 placed nothing: with `queue.expiresAt` = the launch's now + wait, one
     create per checked GPU whose immediate step was not answered 403 (no access to its pool),
     in the plan's order, else the cheapest alone. With more than one round-2 create planned
     the run is a multi-queue run: the payload's `multi_queue` is written with the first
     round-2 `sending_at`, before that body is sent. Each attempt's body is built as it is sent (`PodsApi.create` takes a body
     function): an attempt with less than `QUEUE_MIN_LEFT_S` (60 s) of the wait left, after
     429 retries, goes without `queue`. The name deadline is `expiresAt` +
     `MAX_RUNTIME_S` + 10 min, rounded up to the minute. The budget starts just before the lease
     write: no immediate step starts more than `IMMEDIATE_STEPS_BUDGET_S` (120 s) after it, no
     step more than `LAUNCH_SEQUENCE_BUDGET_S` (240 s); a step it no longer allows is not sent.
  The covered batch ids are the scope's: the run's lease lists exactly them. Outcomes per step:
  201 ends the sequence → `pod` (run `running` with the pod id; queued pods round 2 made before
  stay recorded: the claimant cancels them, and the run stops what is left when it ends,
  "Monitoring"). A 202 records the
  queued pod (id, the GPU its create asked for, a pod it names) in the payload's `queued_pods`
  in the same write as its step, the first one also as `queued_pod_id`; the run is `queued`
  from then on and round 2 goes on. In round 1, a 400 (a rule or no capacity) or a 403 (no
  access to that GPU's pool) goes on to the next step, a 429 still there after the client's
  retries skips the remaining immediate steps (round 2 may still start until 240 s), and any
  other refusal (401, 402, 409, a failed connection ...) ends the run. In round 2, a 400 or 403
  goes on to the next create, and any other refusal (a full queue's 409, a lasting 429 ...)
  stops round 2. Once round 2 is over or stopped, or the budget no longer allows a create, the
  run is `queued` on the queued pods made (`outcome` `queued`; `RunInfo.queued_pods` lists them
  in the plan's order); without one, the last answer ends the run: Runpod created nothing, the
  run becomes `launch_failed` and the answer is `launch_refused` (details `http_status`), or
  the key and reachability codes for 401, 403 and a failed connection (so a key without pod
  write access, refused on every step, gets the key code). When the budget was spent before the
  first step (a slow lease write or listing), nothing was sent and the answer is
  `launch_too_slow` (the run `launch_failed`, no `posted_at`). A cancel before a step's attempt
  makes the run `launch_failed` when only refusals came before (keeping the steps sent); after a
  202 the answer is `queued` (outcome `queued`, the queued pods made wait: a cancelled request can
  send nothing more, so it cannot cancel them); a step cancelled during the client's retries is kept with the
  last refusal it retried (`PodsApi.create`'s `on_retry`: a 429; a failed connection retried
  after it does not replace it). A 2xx
  whose `status` is not one of the v2 statuses of its kind (pod statuses for 201, queued-pod
  statuses for 202) is ambiguous too. An ambiguous failure (`AmbiguousCreateError`) on any step
  is never re-sent and ends the sequence (a further create could make a second pod): both lists
  are read once and a pod or queued pod with the run's name is adopted (a multi-queue run
  adopts every queued pod under its name, "Resolving")
  (`adopted`: true; `outcome` `pod`, `queued`, or `ended` for a queued pod found cancelled,
  expired or failed, the run then `cancelled` or `failed`); otherwise, and when that lookup
  fails or is cancelled, the answer is a success with `outcome` `unconfirmed` and the run stays
  `launching`. `sending_at` is written before each attempt of the POST and `posted_at` after it
  ended, for every step, so a crash between steps leaves the run `launching` and settles from
  the latest `sending_at` (a pod a step made is adopted by its name). A request that was sent
  is kept in the payload's `launch_attempts` (the GPU type, the plan's price and its source,
  the speed factor and its source, whether its last attempt carried `queue`, Runpod's HTTP
  status, and the pod or queued pod its answer created) in the
  same write as its outcome (the pod or queued-pod id, the end, or the run staying `launching`
  for the next step), so nothing between the answer and that write can lose a pod; it is then
  logged as a `launch step:` line. A pod answer records the machine's facts it carries
  ("Pricing log" below). The runs lock is held for the whole sequence: at most
  `LAUNCH_SEQUENCE_BUDGET_S` + `CREATE_BOUND_S` (680 s) after the lease write, normally seconds.
  A `LaunchWorkerResponse` with `remember` keeps the checked ids (the cheapest included) in
  `recent_gpus.json` (`runs/recent_gpus.py`, atomic; a failed write is only logged); a
  `needs_confirmation` or an error keeps nothing.
- **Resolving a `launching` run** (`runs/settling.py` `resolve_launching`; used by
  `reconcile_cloud`, `cancel_worker`, `refresh_status` and the launch's own lookup): a pod in
  the pod list with the run's name (a live one before a terminated one) is
  adopted as seen and the run becomes `running` (also when the pod already ended:
  `refresh_status` reads its end); a queued pod naming its pod gives `running` with that pod
  recorded as not seen (`pod_seen` false, `pod_deployed_at` = the queued pod's `resolvedAt`);
  a queued pod alone gives `queued` (`QUEUED`), `cancelled` (`CANCELLED`), `failed` (`EXPIRED`,
  `FAILED`) or `running` (`DEPLOYED` or an unknown status). With neither, the run becomes
  `launch_failed` only once `LAUNCH_SETTLE_S` (10 min) has passed since the latest of
  `posted_at`, `sending_at` and the row's creation (a retry after a 429 may send late), and two
  lookups after that, at least `LAUNCH_LOOKUP_GAP_S` (60 s) apart, found nothing (the first one
  is recorded as `first_empty_lookup_at`). A pod that appears after that is a straggler. A run
  that becomes final here records its end: `ended_at` and the end reason `queue_ended` (a queued
  pod found ended) or `launch_failed` (also set when Runpod refused the pod request). A
  multi-queue run (`multi_queue`) adopts every queued pod listed under its name into `queued_pods`
  (GPU unknown for one whose create answer was lost), keeps its first recorded `queued_pod_id`,
  and stays open (`queued`) while any of them may still deploy, even when the one listed first
  has ended.
- **Cancel** (`runs/cancel.py`, `stopping.py`; request `cancel_worker` with `run_id` and
  `confirm`, default false; runs lock): without `confirm` (Q34; `runs/cancel_asking.py`) the
  request reads only the database (no runs lock, no Runpod call, so the question shows at once
  even while a check holds the lock) and answers `needs_confirmation` (code `cancel_worker`,
  `set_to` true, details `run_id`, `stage`, `run_status`; its text says that finished subtitles
  are kept and the files not done yet wait for the next start, or, while `launching` or
  `waiting`, that nothing was transcribed yet); a `cancelled` run answers as done and another
  final run is refused (`run_not_active`) as below; nothing changes. Confirmed: a `launching` run is resolved first (one lookup); still unresolved gives
  `launch_unresolved`. A run with a pod id: `DELETE` the pod, then `GET` it: `TERMINATED`
  verifies it, and so does a 404 for a seen pod (a pod read showed it). A pod known only from
  its queued pod's `podId` is not seen: a 204 on its `DELETE` is no sighting (Runpod may answer
  it for an id it does not know yet; open item 7 of `research/runpod.md`), only a `GET` that
  returns the pod (any status; recorded as `pod_seen`) is. A 404 for it (on the `DELETE` or the
  `GET`) within `DEPLOY_SETTLE_S` of its deploy may be lag, so it gives `stop_unverified` and the
  run stays `running` with the pod recorded; re-sending the cancel finishes it once the pod is
  read or the deploy has settled. A run with only a
  queued-pod id: `DELETE` the queued pod, then `GET` it: a pod id in it means it deployed
  during the cancel, so the run records that pod (not seen) and becomes `running` (followed
  from then on), and the pod is terminated and verified; `CANCELLED`, `EXPIRED` or `FAILED`
  verify the cancel. A queued pod that is gone (404) after the cancel may have deployed just
  before it: the pod an earlier read of it named (`cancel_queued_pod`), else every live pod
  listed under its name (the run's pod name), is terminated and verified the same way
  (`stopping.QueuedTarget`). Every one is stopped even when one fails; the first failure is
  raised afterwards and the run follows the first pod whose stop did not show, so it stays open
  until all are verified. **Invariant: a run becomes final only while no live pod carries its
  name and no queued pod of it can still deploy.** A stop that is cut short (several failures,
  a cancel between two pods) may leave pods the run does not record, and a run that adopted a
  pod by its name may still have a waiting queued pod. So `cancel_worker` and the deadline stop
  (`halting.stop_run`) stop the run's own pod and then cancel its queued pod
  (`halting.cancel_waiting_queue`, read as the queued stop below: done once a read shows it
  ended, or the pod it names is stopped, or it is gone by the settle rule; still `QUEUED` or
  deployed without its pod's id is not verified; a pod it names is recorded on the run, which
  follows it, and then terminated, since the run's own pod is verified stopped by then), or
  stop its queued pod and what it deployed, and then every other live pod listed under the
  run's name (`stopping.stop_named_pods`, tried even when the run's own stop failed; one whose
  stop does not show is recorded, unless the run follows its own failed pod, and the first
  error is raised once all were tried). `refresh_status` makes a run whose pod is gone follow
  another live pod listed under its name, else the pod its listed queued pod names (not seen,
  unless that pod is listed `TERMINATED`; `KnownPod` then settles it), or keeps it open while
  its queued pod is listed `QUEUED`, instead of ending it; such a run is still stopped at its
  deadline, which also cancels the queued pod again. The straggler stops leave such a run open,
  keeping the pod it follows when that pod was not stopped and is not listed `TERMINATED`
  (live, or not listed yet: `refresh_status` decides when it is gone). A pod that appears
  under the name only after the last list (list lag) is caught by the next refresh while the
  run is open; if the run became final meanwhile, `reconcile_cloud` reports the pod as a
  straggler, collection waits for it (`lingering`), and the worker's own exit and the reaper
  bound it.
  With none of these pods the 404 counts as cancelled only by the settle
  rule `refresh_status` uses for a vanished queued pod (`stopping.vanish_verdict`):
  `DEPLOY_SETTLE_S` after the earlier of the queue's `expiresAt` and the cancel's
  acknowledgement (`cancel_acknowledged_at`, recorded on the run only after the DELETE was
  answered with success), and two empty lookups at least `LAUNCH_LOOKUP_GAP_S` apart (the first
  recorded in `first_empty_lookup_at`); before that it gives `stop_unverified`. A read after the
  cancel that still shows the queued pod voids an earlier empty lookup. The acknowledgement is
  kept even when that read still shows `QUEUED`: it follows the 204 in the same call (lag after
  the cancel), and voiding it could leave the run waiting for hours should Runpod then forget
  the queued pod. A later `QUEUED` read by `refresh_status` (a cancel that did not take effect)
  voids it, and that read clears an empty lookup too. A queued pod an earlier read showed
  ended without a pod needs none of this. Without a local run (a straggler of no run of this
  database), the 404 with no pod listed under its name is the final answer `cancelled`: no
  local run can become final, and a pod that shows up later is listed by `reconcile_cloud` as a
  straggler (the reaper bounds it by the name deadline). A read without `expiresAt` takes the
  local run's.
  `expiresAt` is Runpod's clock and the acknowledgement this computer's: the rule assumes they
  differ by much less than `DEPLOY_SETTLE_S`. A pod the queued pod deployed is read before it
  is terminated: a read that shows it is a sighting (recorded as seen on the run), and one that
  reads `TERMINATED` means it had ended, so nothing live was stopped and no DELETE is sent; a
  404 still sends the DELETE (list and lookup lag may hide a live pod) and counts as nothing
  live only when the 404 already means gone. So no run becomes
  final while its pod may still bill. The worker's report is read best effort from R2 before
  the stop (a cancel during that read leaves nothing stopped); once the stop is verified the
  run ends (`runs/stopped.py`): `cancelled` with `ended_at` and the end reason `cancelled`,
  unless the report said `finished` or `failed`, which ends it as the worker reported
  (answered again for a run already `cancelled`); a stop that does not show gives
  `stop_unverified` and a failed read `cloud_unreachable`, and the run stays as it was. Other
  final runs give `run_not_active`, unknown ids `run_not_found`. A verified cancel that makes
  the run final (also of `terminate_pod` and `cancel_queued_pod`) deletes the run's lease, best
  effort, after the final status is committed (§3.9 "Run scope", "Lease removal").
  A multi-queue run (`multi_queue`, plans/secure-gpus.md §5a) is stopped as a whole and never
  re-pointed (it follows its claimant only): `cancel_worker` and the deadline stop
  (`halting.stop_run`, `_stop_multi_queue_run`) terminate the pod it follows (verified), then stop
  everything else of it (`runs/losing.py` `stop_rest`): the queued pods listed under its name
  are recorded first (a create whose answer was lost), then every recorded queued pod not read
  ended is cancelled and read again (`cancel_losing_queue`: `CANCELLED`, `EXPIRED` or `FAILED`
  end it; a 404 ends it by the settle rule from the earliest of `expiresAt`, the cancel's
  acknowledgement and its first 404, kept on the entry; still `QUEUED`, or deployed without its pod's id, gives
  `stop_unverified`), the pod it deployed is terminated (`KnownPod` rules, seen once the pod
  list showed it) unless it is the pod kept, and every other live pod listed under the run's
  name is terminated (`stop_named_pods`). Only the run's own: its recorded queued pods and the
  pods carrying its name (which holds the run id), never another object of the account. Each
  stop is logged and recorded on the entry (`ended`, the acknowledgement); every one is tried
  and the first error raised afterwards. The claimant's own cancel of the other queued pods
  (§5.3, A39 (d)) comes first; the desktop's is the backstop.
- **Reconcile and stragglers** (`runs/reconcile.py`, `stragglers.py`; runs lock):
  `reconcile_cloud` reads both lists once, resolves every `launching` run, and returns every
  run that was not final (as it is now) and the live `transcribe-ui-*` entries: pods in any
  status but `TERMINATED`, and queued pods by the activity check's rule (`runs/pods.py`
  `queued_pod_active`): not `FAILED`, `EXPIRED` or `CANCELLED`; a `DEPLOYED` one is skipped
  past its name deadline, is represented by its pod when that is listed as an app pod, and
  otherwise is looked up by id (`TERMINATED`, or a 404 `DEPLOY_SETTLE_S` after the deploy,
  means not live; a failed lookup gives `cloud_unreachable`), shown with its pod's id. Each
  entry carries the run id and
  deadline from its name, the local run's status, `role` (`current`: its local run is not
  final; else `straggler`), `overdue` (past its name deadline) and the response `attention`
  when any entry is a straggler or overdue. A straggler of a final run whose objects were
  collected marks that run uncollected (see "Monitoring", step 4). `terminate_pod` (`pod_id`)
  and `cancel_queued_pod` (`queued_pod_id`) read the object first (404 → `pod_not_found`; a name that is not the app's
  → `not_an_app_pod`, left alone), answer `needs_confirmation` (field `confirm`, details: kind,
  id, name, status, run id) until confirmed, then stop it verified as `cancel_worker` does (the
  pod of `terminate_pod` was read, so it is seen; `runs/straggler_stops.py`). A pod a queued
  pod deployed is recorded on the open local run that recorded that queued pod, before it is
  terminated, unless the run follows a pod this stop does not handle (a pod it adopted under
  its name, which a stop of another pod never replaces): by `cancel_queued_pod`, and, when the
  run recorded no pod yet, by `terminate_pod` when the run's queued
  pod names the pod being stopped (best effort: a failed read of the queued pod skips this and
  the pod is terminated anyway); a pod read that shows the run's pod marks it seen there, so
  a retry after an unverified stop does not wait for the deploy to settle
  (`runs/stop_records.py`). A local run of that
  id that is not final ends as `cancel_worker` ends it only when what was stopped (verified)
  includes the pod it recorded, or, without a recorded pod, its queued pod, or it recorded
  neither: a stray pod carrying the run's name, or a stop that missed the run's pod, leaves
  the run followed, and so does another live pod listed under its name (the run follows it).
  A stop that found nothing live (a `TERMINATED` pod, a queued pod ended
  without a pod, a deployed pod that had ended) leaves the run to `refresh_status`, which reads
  the worker's report. Ids follow the reaper's rule `[A-Za-z0-9_-]{1,64}`. Every pod and queued
  pod of a multi-queue run carries the run's name, so its losers and waiting queued pods are
  `current` entries of the open run. Stopping one of its entries never re-points the run
  (`adopt_deployed` and the queued stop's run hooks are skipped; the queued stop is untracked):
  the run stays open while another live pod carries its name, a recorded queued pod is not
  read ended, or a pod one of them deployed was not stopped and is not listed `TERMINATED`
  (`straggler_stops.multi_queue_left`); `refresh_status` then follows the claimant, or ends
  the run. A stop of one queued pod never looks pods up by the run's name after the cancel
  (that would find the claimant); its acknowledgement and empty lookups are kept on the run's
  entry of it, and a gone queued pod counts as cancelled only by the settle rule.
- **Monitoring** (`runs/monitor.py`, `refreshing.py`, `following.py`, `ending.py`, `halting.py`,
  `worker.py`, `results.py`, `ready_batches.py`, `result_reads.py`, `collect.py`,
  `lease_release.py`, `leases.py`, `progress.py`; a multi-queue run's `multi_queue.py`,
  `multi_queue_base.py`, `multi_queue_unclaimed.py`, `claims.py`, `failed_reports.py`,
  `queue_records.py`, `losing.py`, `gpu_reports.py`, `queued_progress.py`; request `refresh_status`, field
  `recheck` (default false; the GUI's start-up check and Refresh now: §3.9 "A batch removed
  from the cloud", and the interrupted cleanups of §3.3 "Unknown batch"); runs lock
  for the whole request, no transaction across a Runpod or R2 call). The GUI sends it
  periodically while a run is active, or while `awaiting_results` says so, and once at
  start-up, with or without the Runpod key. The Runpod client is opened only when a key is set
  (without one, steps 1, 2 and 4 are skipped and each open run records `credentials_missing`
  as its `stop_error`, §3.9 "Roles"); R2 is opened on first use (`runs/cloud.py` `LazyStore`),
  so missing or rejected R2 credentials never block a deadline stop. In order:
  1. Every run that is not final is followed; the Runpod lists are read once, only when such a
     run exists or a final run waits for collection. With an open run a failed read of the lists
     fails the request with nothing more changed (re-send); with none, a failed read is logged
     and only collection (step 4) is put off, so results do not stall. A lookup by id that
     fails leaves its run as recorded for this refresh (nothing else decided for it) but still
     stopped at its deadline, and the other runs are followed; the error fails the request
     once every run was handled, like an R2 failure.
     A `launching` run is resolved by its name (`resolve_launching`). A run without a pod id
     follows its queued pod: a pod listed under the run's name is adopted as seen; else the
     queued pod (listed, else read by id) decides like the settling rule (`QUEUED`: `queued`; a
     `podId`: `running` with that pod not seen; `CANCELLED`: `cancelled`; `EXPIRED`, `FAILED`:
     `failed`). A queued pod Runpod no longer knows (404) with no pod under the run's name ends
     the run (`failed`, `queue_ended`) only `DEPLOY_SETTLE_S` after the earlier of the queue's
     `expiresAt` and an acknowledged cancel (`cancel_acknowledged_at`), when a pod deployed just
     before would be listed, and only after two such lookups at least
     `LAUNCH_LOOKUP_GAP_S` apart (the first recorded in `first_empty_lookup_at`, which a later
     sighting of the queued pod clears), as for a `launching` run. A run with a pod id follows that pod (listed, else read by
     id): a read is a sighting (`pod_seen`) and records the status, the price (`cost`, USD/h),
     the creation time (`createdAt`, else now), the first `RUNNING` read
     (`first_running_at`, with the refresh before it, `refreshed_before_running_at`) and the
     machine's facts not recorded yet ("Pricing log" below). A list item may lack the host's
     facts, so a `running` run whose `RUNNING` listed pod lacks the GPU type, the CUDA version
     or the data center, with none recorded, reads the pod by id, at most `POD_FACT_READS_MAX`
     (3) times (`pod_fact_reads`; each read counts, failed, 404 or not; a failed read is
     logged and never fails the refresh). The pod is gone when it reads `TERMINATED`, or is missing (404) and
     `KnownPod.gone_when_missing` holds (seen, or `DEPLOY_SETTLE_S` after its deploy: the queued
     pod's `resolvedAt`, else `pod_recorded_at`, which `update_run` sets when the run first
     records a pod id); a missing pod never seen stays followed. `EXITED` and `ERROR` pods still exist and are followed until
     gone or the deadline (the worker's entry terminates its own pod).
     A multi-queue run (`multi_queue`; plans/secure-gpus.md §5a) is followed by
     `runs/multi_queue.py` instead (`refreshing._refresh_run` dispatches it). Each of its pods
     starts its engine and runs its GPU self-test before it claims the run; the first to pass
     claims it and works, and cancels the run's other queued pods itself; a pod whose GPU fails
     writes only its own `failed-<pod_id>.json` and `.log` and exits, and the other queued pods
     keep waiting. One refresh, in order:
     - The pod reads: every recorded queued pod not ended as the list (else a read by id)
       shows it, with its status, the pod it deployed (`podId`, `resolvedAt`) and whether the
       pod list showed that pod (`pod_seen`); one Runpod no longer knows (404) ends by the
       settle rule (`queue_records.vanished_entry`, `vanish_verdict`: two empty reads) from the
       earliest of `expiresAt`, the cancel's acknowledgement and its first 404 (it deploys
       nothing after that; another actor, the claimant's own cancel say, may have removed it),
       kept on the entry and cleared by a read that shows it again; every queued pod listed
       under the run's name is adopted into `queued_pods`. The failed reports are listed (one
       `LIST` of `failed_pods_prefix`, `runs/failed_reports.py`; each `PodFailure` read with
       `reading.read_pod_failure`, a key that `parse_failed_pod_key` refuses skipped) and each
       is recorded once in `failed_pods` (merged by pod id, never replaced; a report that does
       not match its key is skipped and logged by error type only; a GPU type id learnt since
       fills an earlier entry).
     - The claim (`runs/claims.py`, one `GET` of `runs/<run_id>/claim.json`), read after the pod
       reads. A claim that cannot be read (R2, or an invalid object) decides nothing for the run
       in this refresh (logged; only the deadline applies). A claim naming a pod that is not one
       of the run's (`queue_records.is_run_pod`: followed as its claimant before, a recorded
       queued pod's, or listed under the run's exact name) is logged and ignored the same way.
     - A claim naming one of the run's pods: the run follows it as a single pod is followed
       above, and records it (`claimed_pod_id`). When it switches to the claimant from another
       pod, every per-pod field is reset (`PER_POD_RESET`: the facts, `pod_fact_reads`,
       `first_running_at`, `refreshed_before_running_at`, `pod_created_at`, `pod_deployed_at`,
       `pod_status`, the price, `pod_seen`) and refilled from the claimant's read (if listed), so
       its deadline and the pricing summary's `pod_s` and `cost_usd` are the claimant's; a pod
       it followed before the claim keeps its fields. A failed listing of the failed reports
       only puts their recording off. Its `status.json` is the run's report. Once it is gone
       (`KnownPod` rules) the run ends as above (`end_run`), and what is left of it (queued pods
       its own cancel missed, a pod under its name) is stopped first, best effort
       (`losing.stop_leftovers`, logged): what this misses is a straggler of the ended run
       (collection waits for it, `runs/lingering.py`; the reaper and `reconcile_cloud` show it).
     - No claim (`runs/multi_queue_unclaimed.py`): the run follows a pod of it that may live
       and whose GPU did not fail (the one it follows, else a live pod listed under its name,
       else the pod a queued pod deployed while it is not listed `TERMINATED` and not gone by the
       `KnownPod` rules), so it shows `starting`; else it is `queued` while a recorded queued pod
       may still deploy. It ends `failed` only once no queued pod of it may deploy and no pod
       of it may still live (a failed pod included, though never followed: test mode keeps it,
       or its terminate failed): `worker_failed` with failed GPUs recorded, else as today
       (`end_run`; `queue_ended` when no pod of it ever existed).
  2. Whether the pod is gone and whether the desktop deadline has passed are decided from the
     Runpod data alone. Then the worker's `runs/<run_id>/status.json` is read
     (`reading.read_run_status`; an invalid one or another major shows as `unreadable`). When R2
     (or its credentials) fails, a run whose pod is gone is not ended (fail closed), a run past
     its deadline is still stopped, and the R2 error is raised once every run was handled. A run
     whose pod is gone ends: `finished` when
     the worker reported `finished` (`end_reason` `worker_finished`), else `failed`
     (`worker_failed`, or `pod_gone` without a final report); the readable report is kept in
     the payload (`final_status`). Otherwise, past the **desktop deadline** (`first_running_at`
     + `MAX_RUNTIME_S` + `DESKTOP_DEADLINE_MARGIN_S` (10 min), capped by the pod name deadline,
     which alone applies while the pod was never seen running, and for a multi-queue run until
     it follows a recorded claimant, decided after the claim step) the run is stopped exactly as
     `cancel_worker` stops it (`halting.stop_run`: `terminate_verified` with the `KnownPod`
     rules, or the queued pod cancelled and a pod it deployed recorded and terminated); only a
     verified stop makes the run `failed` (`deadline`). `stop_unverified` (or
     `launch_unresolved`) is reported as the run's `stop_error` and the run stays followed, so
     a pod that may still bill is never marked final. A stop whose Runpod call fails is
     recorded the same way (its error code as `stop_error`, the run followed); the other runs
     are still followed and recorded, and the error is raised once every run was handled.
     A run that becomes final here or in step 1 has its lease deleted, best effort, before step
     3 reads the leases (§3.9 "Run scope", "Lease removal").
  3. Every followed `ready` batch (not removed from the cloud; not only the run's: another
     computer's run may list it; its lock
     only tried, a busy one listed in `busy`) gets the status of each pending transcribe job
     whose result JSON is listed (`ok`, `no_speech`, `failed` through `reading.read_job_result`;
     a batch with neither `_done.json` nor its manifest in R2 is marked `removed_from_cloud`
     instead, §3.9),
     stored in the job's `status` column: the failed/no-speech flags; a failed result's `error` in
     the job payload's `result_error`), then moves to `transcribed` by compare-and-set when
     `_done.json` exists (HEAD, as the launch scope decides). `_done.json` is looked for before
     the results are listed: the worker writes it after the batch's last result, so a listing
     made after seeing it holds every result (one written in between is read at the next
     refresh, while the batch is still `ready`). An unreadable result stays pending (logged)
     until `_done.json` is there; then the job is `failed` with `result_error` `unreadable
     result`, and a job with no result JSON at all `failed` with `missing result` (the worker
     never comes back to a done batch), so a retry (M5.14) can take them. In the transaction that moves a
     batch to `transcribed`, the `downloaded` rule (§3.5) moves it on to `downloaded` when every job
     already has a placement outcome or failed (downloaded in full while `ready`); the response
     shows the phase. Then the rule is applied to every `transcribed` batch whose lock is free (a
     download killed after its last outcome). This step also reads the live leases
     (`runs/*/launch.json`, with the bound and finality of §3.9 "Run scope"), judges them by the
     Runpod lists as the launch's activity check does (`may_still_run`; the lists step 1 read,
     or, when it read none, read here once while a live lease is in R2, but not again after
     step 1's own read failed: `RefreshLists.failed`) and stores those whose
     run may still be live in `known_leases`, for `waits_for_current_run` (§3.9 "Run scope"), and
     the response says whether results are still awaited (`awaiting_results`).
  4. Every final run not yet collected (`objects_collected`; `cancelled` and `launch_failed`
     runs too, whose pod is verified gone or never existed) keeps its last status in the
     payload (if its end did not; written before anything is deleted), writes `worker.log` to
     `<log dir>/worker-<run_id>.log`, deletes every object under `runs/<run_id>/` and is then
     marked collected; the listed objects (`claim.json` and the `failed-` ones included) are
     deleted; a pod that starts meanwhile finds no lease (deleted at the run's end) and writes
     nothing. Logs (`runs/worker_logs.py`) are
     written whole and never over another:
     to a temp file in the log dir (flushed to disk), then published with a hard link, which
     fails instead of replacing (POSIX and Windows/NTFS); on a file system without hard links
     (exFAT, FAT32, some network or FUSE mounts) by a rename on Windows (never over a file) and
     by an exclusive create (`O_CREAT | O_EXCL`) and write on POSIX. On POSIX the log dir is
     then synced (best effort), so the log is durable before the R2 objects are deleted. The
     temp file is removed afterwards and on any failure, and temp files a crash left for the
     run are removed before the next write; these removals are best effort (logged), so a
     handle another program holds never blocks a collection. A log collected again goes to `worker-<run_id>-<n>.log` with the next free n from
     2, and a log already kept with the same bytes (a retried collection) is not written again.
     Before the logs, the run's `failed-` reports among the listed objects are recorded in
     `failed_pods` (as at a refresh, so a single-pod run's failed report is recorded too); then
     `worker.log` is kept first and each `failed-<pod_id>.log` after it in order
     (`worker_logs.keep_run_logs`, through `keep_log`'s numbering; no pod id in a file name);
     without a `worker.log` (no pod claimed the run) the last failed pod's log takes the plain
     name the Worker log button opens, the others follow. Then the GPU reports
     (`runs/gpu_reports.py`, Q49): each diagnostic of the payload (the failed pods' in order,
     then `final_status`'s; once per pod id) is rendered to
     `<log dir>/gpu-report-<run_id>-<pod_id>.txt` when that file is missing, only for a pod id
     that fully matches `[A-Za-z0-9]{1,64}` (else the skip is logged), deterministically from the
     payload (no "now"; every worker-supplied text stripped of control and bidi characters),
     published whole and never over another file (`worker_logs.publish_once`, the logs' own
     temp-file and hard-link path); its path is recorded in `gpu_reports` and the app log gets
     one pointer line, `gpu report: <gpu> <reason>: <path>` (the catalog display name, else the
     NVML name; never the report's content). A file error leaves the run uncollected (retried).
     After the logs and reports, a run that had a pod logs its `pricing summary:` line ("Pricing log"
     below), once: `pricing_logged` is recorded before anything is deleted, so neither a
     retried collection nor a straggler's later one logs it again.
     An R2 or file error is logged and retried at the next refresh, without failing the
     request. A straggler pod or queued pod carrying the run's name may still write these
     objects, so collection waits while one is live in the lists read in step 1
     (`runs/lingering.py`: another id than the run's own pod and its queued pod, whose end
     was verified by the run's end; of a multi-queue run's queued pods only those read ended or
     that deployed their pod are left out: its end stops the rest best effort, so one still
     waiting is a straggler until it ends, and one that deployed counts by its pod
     (`queue_records.pod_may_live`: listed live, or not listed yet until its deploy settled);
     live by the activity check's rules:
     a pod not `TERMINATED`, a queued pod `queued_pod_active` keeps; a failed lookup counts as
     a straggler for that run, logged, and the request goes on). `reconcile_cloud` (for every straggler it lists), `terminate_pod` and
     `cancel_queued_pod` mark a final, collected run uncollected (`records.reopen_collection`),
     so the first refresh after the straggler is gone collects what it wrote, once and whole.
     Refresh never calls reconcile, so nothing loops.

  Each followed run stores what the refresh saw in its payload (`runs/refreshing.py`): the
  refresh time (`refreshed_at`), the deadline stop's error (`stop_error`, cleared by a refresh
  without one and whenever the run becomes final) and, when R2 was read, the worker report
  (`worker`; a report not read this time keeps the last one). The report is stored in its own
  plain model (`StoredWorkerReport`, unknown keys ignored) and mapped to `WorkerProgress` when
  shown (one that no longer fits shows as `unreadable`); the current file's name is looked up
  best effort (an unknown item or an unreadable item payload gives none, never an error). The
  collection of a final run stores the report it reads too.

  The response lists every run that was not final before the refresh (`RunProgress`, built from
  the stored run only (`runs/progress.py`): the run, `stage` (`launching`, `waiting` for a
  machine, `starting`, `transcribing`, `stopping` while the worker is done and its pod still
  exists, or the final status), the pod status as last read (None once final), the stored worker
  report (state, current job with its file `name` from this database (None for a batch or item it
  does not know) and its batch's `batch_name` as the batch list shows it now (`BatchSummary.name`,
  read when the run is shown with one query for the listed runs, so a rename shows at once; None for
  a batch it does not know), done/total, error; once final no current job, and `stopped` for a worker that
  had not reported its end), `first_running_at`, the desktop `deadline`, `elapsed_s` and
  `cost_so_far_usd` (from the pod's creation until `elapsed_until`: the run's end, else its
  `refreshed_at`, never the moment of the request; at its price; a display estimate), with
  `pod_created_at` and `price_per_hour_usd`, so a frontend counts a run that is not final on to
  its own clock by the same rule (`runs/elapsed.py` `elapsed_at`; the GUI each second, M8.8),
  `gpu_name` (the display name of the GPU type the pod reports, from the default candidate
  list; the type id when it is not a candidate; None until a pod read carried it),
  `ended_at`, `end_reason`, `stop_error`, the kept `worker_log` path, the kept `gpu_reports`
  (paths, once collected, while each file exists), `queued_gpu_names` (the display names of
  the GPUs the run's queued pods still wait for, in the plan's order; empty once final),
  `failed_gpus` (each GPU that failed before any pod claimed the run, in order,
  `runs/queued_progress.py`: its display name (`gpu_name`, None when unknown) and `reason`,
  `self_test` or `engine_start`; their English and Hungarian lines, and the "queued on N GPU
  types" line, in `i18n/queued_texts.py`, for A4), three progress fields
  below, and once final `downloadable_batches`: its covered batches of this computer whose
  subtitles can be downloaded now, `plan_download` allowed and `subtitles_ready`, by the batch
  list's own rules (`batches/listing.py` `downloadable_batches`, one grouped query), each with
  its `name` (`BatchSummary.name`), creation time, files and languages (`RunDownload`); `refresh_status` fills it for every
  final run it lists, `list_runs` only for its newest final run (the one the Cloud page can
  show)), the checked `ready` batches with their job counts and phase, the `busy` ones, and
  `awaiting_results`.
  `cancel_worker`, and `terminate_pod` and
  `cancel_queued_pod` when they end a local run, record `ended_at` and the end reason
  (`cancelled`, or the worker's own end) too, so its time and cost stop at the stop; every final
  run has `ended_at` and an end reason.
- **Pricing log** (`runs/pricing.py`, `pricing_summary.py`; plans/secure-gpus.md §8): what
  refines the prices, the speed factors and the start-up figure, in the desktop log (INFO) and
  the run payload; log only, it changes nothing a run does. The lines are `key=value` pairs (a
  value with white space, a quote, `=` or a backslash quoted; an unknown one `unknown`) and hold
  no secret (a pod's `env` is never parsed).
  - The machine's facts: the pod parser reads `gpu.id`, `cudaVersion`, `dataCenterId` and
    `cost` (each lenient: a value of another shape reads as missing, so it never fails a list).
    The payload records `gpu_type_id`, `cuda_version`, `data_center_id` and
    `pod_price_per_hour_usd` (the price Runpod bills, USD/h), each from the first pod read that
    carries it: a create's `201` answer, a list item, or a read by id (`GET /v2/pods/{id}`
    carries them, `research/runpod.md` §12; whether the list items do is not verified). Every
    later read fills the ones still missing, and never overwrites one ("Monitoring" step 1). A
    run that follows another pod under its name (a straggler, a queued pod's later pod) drops the
    old pod's facts and starts over (`settling.other_pod_changes`, `deployed_pod_changes`).
  - Each pod request of the launch that was sent (a cancel before any attempt keeps and logs
    none): one `launch step:` line with the `run_id`, `step` (from 1),
    `gpu` (the type id), the `price` the plan used and its `price_source`, the `speed_factor`
    and its `speed_source` (relative to the RTX A5000; `measured`, `article` or `derived`), the
    cost of 100 h of audio there (`per_100h_usd`: price × (`EXPECTED_STARTUP_S` + 100 h ×
    `EXPECTED_REAL_TIME_FACTOR` / speed factor)) and the `http_status` (`201` for a pod, `202`
    for a queued pod, a refusal's or ambiguous failure's own, `unknown` without an answer; a
    step cancelled during the client's retries has the refusal it retried last). The
    payload keeps the same per request in `launch_attempts` (its sources as plain texts, so a
    source a later version adds never makes a stored run unreadable). The line also says
    whether the request's last attempt carried `queue` (`queue=true`) and the queued pod a
    `202` created (`queued_pod_id`). A launch sends one request per step of its sequence
    ("Launch" step 5).
  - When a run that had a pod is collected ("Monitoring" step 4; with or without a worker log),
    one `pricing summary:` line, once per run (`pricing_logged`): `run_id`, `gpu`, `dc`,
    `cuda`, `plan_price` and `price_source` (of the launch step whose GPU the pod reports, else
    the last; the estimate's for a run launched before the steps were kept), `pod_price`,
    `startup_approx_s` (`pod_created_at` → `first_running_at`, the first refresh that read
    `RUNNING`, so approximate), `refresh_gap_s` (by how much: from the later of the pod's
    creation and the refresh before that read, to the read), `pod_s` (created → ended),
    `cost_usd` (`pod_s` at the pod's price, 4 decimals), `jobs` and `audio_s` (the run's jobs
    with an `ok` or `no_speech` result that this database knows; the audio not weighted),
    `unknown_batches` (covered batches of another computer, whose results are not known here),
    `wall_pace` (that audio over first running → end, so start-up and gaps included; `unknown`
    with `unknown_batches`), `speed_factor` (the plan's), `queued_gpus` (the GPU type of each
    recorded queued pod), `failed_gpus` (`<gpu>:<reason>` per GPU that failed before a
    claim, in order) and `worker_log` (the kept file; `unknown` when the worker wrote none). A
    multi-queue run's pod figures are its claimant's (the switch reset them). A run that switched to another pod (rare; see the
    facts above) has the last pod's facts (`pod_price` among them) but the first pod's times
    and the cost's price (`price_per_hour_usd`; the run's whole span, as the cloud page's cost
    counts it), so its line mixes the pods; accepted for a log
    line. A run without a pod logs none. Building it is best
    effort: a failure is logged as a warning and never fails the collection. The worker logs its
    own `pricing summary:` line with the same `run_id` (§5.3), so a grep over the log folder
    joins a run's two sides.
- **Run list** (`runs/listing.py`; request `list_runs`, field `limit` 1-1000, default 20; DB
  only: no lock, no Runpod or R2 call): the latest runs, newest first, as the same stored
  `RunProgress`, so the cloud page shows the last run's outcome, end reason, worker report and
  kept log after a restart, which `refresh_status` (open runs only) cannot. A run never
  refreshed has no elapsed time until it ends.

  Progress fields (`RunProgress`, backend logic, so every frontend shows the same values;
  `runs/remaining.py` computes them, `runs/followed_jobs.py` reads the jobs, the factors are the
  launch estimate's in `runs/constants.py`). `refresh_status` computes them for every run it
  followed once the `ready` batches' results are recorded, and stores them in the run payload;
  `RunProgress` (`runs/progress.py`) shows the stored values, so `list_runs` agrees with the last
  refresh. Each refresh first clears the stored remaining time and finish with its new
  `refreshed_at`, so a refresh that fails before the computation leaves them unknown, not stale.
  - Followed audio: the launch keeps `weighted_known_duration_s`, the weighted pending audio
    (`careful` jobs weighted as in the estimate) of the covered batches this database
    knows. At each refresh the pending part is the weighted audio of those batches' transcribe
    jobs still `pending` here (durations of the verified audio objects, as in the manifest),
    capped at the total; every other job (ok, no speech, failed) counts as done.
  - Each recorded result keeps its run and the worker's times on it in the job payload
    (`result_run_id`, `result_started_at`, `result_finished_at`, from the result JSON).
  - `progress_fraction` (0 to 1): done over total, rounded down to 4 decimals, so 1 means
    every followed job is done.
  - `remaining_estimate_s` (whole seconds): the pending work less the time already spent on the
    file in progress, never below 0, so it counts down between refreshes and the finish stays
    put:
    - pending work: once the run has written an `ok` or `no_speech` result, the worker's pace
      (the summed `finished_at - started_at` of those results per weighted second of their
      audio; failed results do not set the pace) times the pending weighted audio, that of the
      covered batches of another computer included (their pending jobs read from the result
      listing in R2: the run's lease lists them, so its worker does them too). Before that,
      the typical pace (requirements T13, Q47; per pending job and pass: audio ×
      `EXPECTED_REAL_TIME_FACTOR` 0.03 / the GPU's speed factor + `EXPECTED_JOB_OVERHEAD_S` 5 s,
      from the architect's long test run on the RTX A5000), plus the covered batches of another
      computer (`unknown_runtime_s`, the launch factors over their launch-scope jobs, kept at the
      launch, scaled by 0.03 / 0.2 / the speed factor as a whole, an approximation: the number of
      those jobs is not kept); measurements in `research/runpod-run-2026-11-30.md`. The speed
      factor (`RunPayload.speed_factor`, plans/secure-gpus.md §6) is that of the GPU the pod
      reports, else of the GPU type the run's create asked for that pod (the queued pod that
      deployed it, or the launch step whose 201 returned it), else of the only launch step
      Runpod did not refuse (201, 202 or an ambiguous answer: what its lookup adopted was made by
      that step; with several, as for a run queued on several GPUs, none of them), else of the
      first checked candidate (`gpu_candidates`), else 1 (a run of an older version);
      `RunProgress.remaining_measured` says whether the pace was measured;
    - time on the file in progress, on the worker's clock (only differences of the worker's own
      times count, so clock skew does not): the report's `updated_at` minus the latest
      `finished_at` of the run's results (results of other runs are not used), else minus
      `transcribing_since` (the `updated_at` of the first report that showed `transcribing`
      with a current job, kept in the run payload: the worker reports `transcribing` before
      its model loads and names its first job once loaded; a known inaccuracy: jobs restored
      from a backup are named before the model loads, so after such a restore the time on the
      file in progress may start before the model load ends);
    - until then (no result of the run and no such report), what is left of the typical
      7 min start-up (`EXPECTED_STARTUP_S`) since the first `RUNNING` sighting is added instead
      (`MAX_RUNTIME_S` keeps its pessimistic factors and 20 min allowance);
    - while the pace is not measured, the time on the file in progress takes off at most the
      longest pending job's typical time, and the result is never below a minute
      (`UNMEASURED_FLOOR_S`, or the work left when that is less): a first file slower than the
      typical pace never shows "0 s left";
    - 0 once the worker reported its end (`stopping`).
    - Null while no machine runs the run (`launching`, `waiting`), for an unreadable worker
      report, for a run without followed audio (none known, or launched before the field was
      kept), and once the run is final (`update_run` clears it, with `estimated_finish_at`,
      whenever a run becomes final, so a cancel or a stop clears it too; `progress_fraction`
      is kept).
    - Another computer's covered batches count in the remaining time only (their audio is not
      in `progress_fraction`): by `unknown_runtime_s` until the pace is measured, then by their
      pending jobs in R2, so the remaining time does not drop when the first file is done.
      "Another computer's" is as at the launch: the run payload keeps the covered batches this
      database knew then (`known_batch_ids`), so a batch adopted during the run stays counted
      from R2 and the progress does not jump (a run launched before the field: the covered
      batches the database has).
  - `estimated_finish_at`: the refresh time (`refreshed_at`) plus `remaining_estimate_s` (UTC),
    null when the estimate is. All three are as of the refresh and never extrapolate against
    now; the clock is the injected one, so the parity goldens are stable.
  - The GUI polls `refresh_status` every 300 s (`REFRESH_INTERVAL_S`, M6.6) while a run is not final, or while
    `awaiting_results` (§3.9) says so (the user can refresh by hand) and counts down to `estimated_finish_at` every second in between; a countdown
    that reaches 0 before the run is final shows "finishing" and never goes negative; each
    refresh replaces the target. The GUI computes no estimate; the CLI JSON has the same
    fields. The deadline stop still works with the 5-minute poll: it happens at the first
    refresh after the deadline, so at most 300 s late, within the 10 min
    `DESKTOP_DEADLINE_MARGIN_S` already added, and the reaper (`reaper.yml`) remains the
    backstop when the app is closed.

### 3.8 Local state, settings and concurrency

Code: `transcribe_ui/state/`. One `LocalState` per backend (in the injected `Ports`) holds the
directories, the settings store, the locks and the lazily opened database.

- **Directories**: `platformdirs` with app name `Transcribe-UI` (no author folder): data
  (`state.sqlite3`, `state.lock`), config (`settings.json`), cache (temp audio) and log (one
  file per frontend: `transcribe-ui-cli.log`, `transcribe-ui-gui.log`, one for a possible MCP).
  Tests and other injected roots use `<root>/{data,config,cache,log}`.
- **Schema**: every table lives in `state/models.py` (`batches`, `items`, `jobs`,
  `audio_objects`, `extracted_subtitles`, `probe_cache`, `runs`, `placements`): indexed status
  columns (phase, status, outcome, flags) plus a JSON `payload` column, so most later changes
  touch payload classes, not tables. Timestamps come from the injected clock and are stored as
  UTC. Constraint names follow a fixed naming convention (batch migrations find them by name).
  Revisions (`state/migrations/versions/`): `initial_schema` (frozen since M5 was built),
  `composition_and_run_report` (M6.1: adds `composition` to batch payloads and `worker`,
  `stop_error`, `refreshed_at`, `cancel_acknowledged_at` to run payloads as null),
  `result_error_code` (M6.14: adds `result_error_code` to job payloads, the code of the stored
  `unreadable result` and `missing result`, null otherwise) and
  `run_progress` (M6.12: adds `weighted_known_duration_s`, `unknown_runtime_s`,
  `transcribing_since`, `progress_fraction`, `remaining_estimate_s`, `estimated_finish_at` to run
  payloads and `result_run_id`, `result_started_at`, `result_finished_at` to job payloads as
  null), `shared_bucket` (M6.13: drops `manifest_held`, adds the column `removed_from_cloud`
  (false), the batch payload key `adopted` as null, the run payload key `known_batch_ids` as
  null, the table `known_leases`: the live run leases the last refresh read, `state/leases.py`,
  §3.9 "Run scope", and the table `pending_cleanups`, §3.3 "Unknown batch") and
  `careful_by_choice` (M8.9: adds `result_checks` to job payloads as null, and `careful` (false)
  and `careful_paths` (empty) to stored selections, §3.3 "Careful advice", "Composition") and
  `batch_name` (M8.13: adds the nullable column `batches.name`, null for every stored batch: its
  default name, §3.3 "Names") and `secure_gpus_payload` (plans/secure-gpus.md A2, A3: adds to
  run payloads the machine facts, the pricing log's keys and the checked GPUs:
  `gpu_type_id`, `cuda_version`, `data_center_id`, `pod_price_per_hour_usd` and
  `refreshed_before_running_at` as null, `pod_fact_reads` 0, `pricing_logged` false,
  `launch_attempts` and `gpu_candidates` empty) and `multi_queue_payload` (A3b: adds
  `multi_queue` false, `queued_pods`, `failed_pods` and `gpu_reports` empty and
  `claimed_pod_id` null; stored launch steps keep their shape, read tolerantly). The data dir
  also holds
  the file `installation_id` (§3.9 "Downloading twice"). Every change
  is a new revision, including any change of a stored payload's shape (a field added, removed,
  renamed or retyped, a literal value dropped; the payload models forbid unknown fields, so an
  older app could not read a payload with an added field, and the revision makes it refuse the
  database with `database_too_new` instead): the revision rewrites the stored JSON, since readers do not migrate
  it (only the probe cache treats an unreadable row as a miss). A test asserts that the
  migrated schema equals the models (Alembic `compare_metadata`).
- **Database**: WAL mode, `synchronous=FULL` (a commit survives a power loss; the test ports
  pass `power_safe=False` for `NORMAL`, which an app crash cannot tell apart), foreign keys
  enforced, the driver's legacy transaction control stated explicitly with its implicit BEGIN
  turned off, and every transaction started with `BEGIN IMMEDIATE`, so threads queue on
  SQLite's busy timeout (30 s) instead of failing on a read-to-write upgrade; a transaction
  still waiting after it (`SQLITE_BUSY`) gets `state_busy` (re-send). One session (one
  transaction) per unit of work (`LocalState.session`); sessions do not nest, and handlers
  keep transactions short.
- **Opening**: the dispatch table marks which requests need the database; `Backend.execute`
  opens it before such a request runs, the first time one arrives. Opening takes the writer
  lock, then runs the migrations (`render_as_batch=True`, foreign keys off during migration) in
  one transaction, which ends with `PRAGMA foreign_key_check`: a violation rolls the migration
  back (`state_unavailable`, details in the log). The Alembic environment (`env.py`,
  `script.py.mako`, `versions/`) is package data found through `importlib.resources`; there
  is no `alembic.ini` (the config is built in code). A database carrying a revision this app
  does not know is refused unchanged with `database_too_new`. A failed opening holds nothing;
  the next request tries again.
- **Writer lock** (cross-process): an OS lock on `state.lock` (`fcntl.flock` on POSIX,
  `msvcrt.locking` on Windows), never waited for; the OS releases it when the process ends.
  Another process (or another backend in the same process) gets `app_busy` for any database
  request, while requests that need no database (app info, settings, credentials, scans,
  cloud setup, the last chosen folder and the GPUs of the last start, `get_recent_gpus`) are
  served, so the CLI works while the GUI is open.
- **Batch locks** (in-process, one per batch): every request that changes a batch takes its
  lock; it is never waited for: a held lock gives `batch_busy`. Work that skips a busy batch
  instead of failing (`refresh_status` checking the `ready` batches) uses `try_batch`, which
  yields whether the lock was taken.
- **Runs lock** (in-process, one): taken by the requests that launch, follow or clean up runs,
  by the cleanups and by the withdrawals of a leftover manifest; waited for at most `RUNS_LOCK_WAIT_S` (30 s, checking the cancel
  token), then `runs_busy` (re-sending resumes). The registry records the holding thread, so
  code that must run under it (the activity check, a withdrawal) checks
  `holds_runs` and raises `LockOrderError` otherwise.
- **Lock order** is runs → batch → database transaction (innermost). A request holding batch
  locks takes the runs lock only through the bounded wait, so no two requests can wait on each
  other. Never wait for a lock or do network I/O inside `state.session()`: asking for a batch or
  the runs lock, or for a second session, while the thread has a session open raises
  `LockOrderError` (a programming error, so `internal_error`).
- **Phase changes** are compare-and-set (`compare_and_set_phase`: one `UPDATE … WHERE phase =
  :expected` plus optional conditions): no row changed gives
  `phase_conflict` (or `batch_not_found`), and the error rolls back the request's whole
  transaction, so a request that lost a race changes nothing. A batch row the session already
  loaded is expired after the change, so it reads the new phase.
- **Settings** (`get_settings`, `update_settings`, `reset_settings`; no database): enabled languages (default
  `DEFAULT_LANGUAGES`, at least one, validated against `WHISPER_LANGUAGES`, no duplicates),
  video and audio extensions (defaults and rules shared with the scan, §3.2), include hidden
  entries, the ffmpeg/ffprobe path override (absolute in the Windows or the POSIX sense, so the
  rule does not depend on the machine; the tool lookup also checks it on this computer),
  placement defaults (strategy, output folder, folder count, overwrite), the language of the
  texts (`system`, `en`, `hu`; §3.1) and the GUI's appearance (`system`, `light`, `dark`) and
  background tint (`tinted_backgrounds`, default on) (§3.1 "Appearance"; the CLI only stores
  them). `update_settings`
  replaces the whole document: every field is required, so a partial document is refused with
  `invalid_request` instead of resetting the missing fields. `reset_settings` stores the
  defaults (also over a file that cannot be read; the GUI's Restore defaults, M6.3). Every
  response lists every Whisper language with its switch and whether WhisperX has an alignment
  model for it.
- **Settings file**: written atomically (temp file in the same folder, fsync, `os.replace`,
  then a best-effort fsync of the folder on POSIX, which only logs a warning when it fails);
  temp files a crashed write left (older than a minute) are removed; the last writer wins. On
  Windows, reads and the replace are retried for about 2 s while another process has the file
  open. Reading starts from the defaults and takes the fields the app knows: a missing file
  means the defaults, fields of a newer app are ignored and fields an older file lacks take
  their defaults; saving from an older app therefore drops the fields it does not know. An
  unreadable or invalid file gives `settings_invalid` until settings are saved again; a failed
  write gives `settings_unwritable`. Readers: `get_settings`/`update_settings`, the GUI (to
  fill request fields), the media tool lookup (only the ffmpeg/ffprobe paths, §3.4) and each
  frontend's language choice at start-up (only `language`, §3.1) and the GUI's appearance at
  start-up (only `appearance` and `tinted_backgrounds`, each its default when unreadable). Other
  request handling never reads it: machine-dependent inputs (scan options, placement options,
  test mode) are request fields.
- **Logging**: a frontend wraps its run in `log_to_file(<its log file>)`: a human-readable
  rotating file (1 MiB, 3 backups, UTF-8) in the user log dir, the app's loggers from INFO,
  other libraries from WARNING, warnings captured. One file per frontend keeps the GUI and the
  CLI from rotating one file; two runs of one frontend may still share it, which the handler
  (`SharedRotatingFileHandler`) tolerates: rotation renames the file first and shifts the
  backups only after that worked; when the rename fails (Windows, another process has the file
  open) it keeps appending and retries after another 64 KiB; before each record it reopens the
  path when another process rotated the open file away (POSIX); a `.rotating` file left by an
  interrupted rotation becomes the newest backup. No error leaves the handler and nothing
  reaches stderr: a record that cannot be written is dropped and the next one opens the file
  again; after `close`, records are dropped. The log dir is created with the first
  record. An unexpected exception's traceback goes only there (§3.1).

### 3.9 Several installations on one bucket

Requirements "Runpod control" (Q28): installations on several computers share one bucket, and
not all of them hold the Runpod key. Built in M6.13 (`plans/m6.md`). The answers it rests on are
Q28, Q35, A21 and A22.

- **Roles.** Every installation needs the four R2 credentials; the Runpod key is optional.
  - An installation without it (R2-only) composes, reviews, uploads, checks for results,
    downloads and cleans up. Cloud setup, Start transcription, Cancel and Stop, and the cloud
    machines list need the key; the GUI shows them as unavailable with the reason (another
    computer with a Runpod key starts transcription for every uploaded job).
  - An installation with a "Read Only" Runpod key (watch-only mode, §3.6) does everything an
    R2-only one does and also follows the runs and lists the cloud machines; the Runpod writes
    (the cloud setup, start, stop, the backup volume's delete) are refused
    (`runpod_key_read_only`) and shown as unavailable.
  - The credential store and `credentials_status` treat each credential on its own,
    `check_credentials` reports Runpod `missing` without failing, and `setup_cloud`,
    `plan_launch`, `launch_worker`, `cancel_worker`, `reconcile_cloud`, `terminate_pod` and
    `cancel_queued_pod` need the key.
  - `run_upload`, `create_retry_batch`, `cleanup_cloud`, `exclude_items` and the re-review open
    R2 alone (`runs/cloud.py` `open_store`): the manifest step needs no check, and cleanup and
    the withdrawal of a leftover manifest use the per-batch lease check ("Run scope" below).
  - `refresh_status` opens the Runpod client only when a key is set (`runpod_key_set`).
    Without one, steps 1 and 2 are skipped and each local run left open records
    `credentials_missing` as its `stop_error`; step 3 runs (results and the live leases, every
    one counted: no Runpod lists judge them);
    collection (step 4) is put off, as when the Runpod lists cannot be read.
- **Run scope** (A21, decided: option 2; replaces the held manifests and the activity check
  before publishing).
  - Lease: the launching desktop writes `runs/<run_id>/launch.json` (contract `RunLease`: the
    covered batch ids and the pod name deadline) after committing the run row and before the
    launch sequence's `POST /v2/pods` requests (`runs/starting.py`). A failed lease write makes the run
    `launch_failed` with nothing created. Two computers with a key can pass their activity
    checks at the same moment, so after writing its lease the launch lists the leases again: a
    lease of another run written less than `LEASE_LAUNCH_WINDOW_S` ago (`concurrent_leases`) makes
    the run `launch_failed` with `run_active` before the POST (both may back off; Start again
    then works for one of them). The worker (§5.3) processes only the batches listed
    there; without a readable lease it processes nothing, reports a failed status and its entry
    ends the pod. A listed batch whose manifest has disappeared (a cleanup between the lease
    and the start) is skipped, not a failure. What a run does not list is never processed by it
    (nor its `_done.json` written or its backups restored), whatever any computer publishes
    later.
  - Publishing: a manifest is written as soon as an upload is verified, on any installation,
    without an activity check (`upload/publish.py`). `manifest_held` and
    `publish_held_manifests` are gone; the revision `shared_bucket` drops the flag, and a batch
    still held at the upgrade stays `uploading` and is published when its upload is resumed
    with `run_upload`.
  - Live lease (`runs/leases.py`): a lease counts until its deadline, and no longer once the
    run's `status.json` is final or no longer written (older than `HEARTBEAT_STALE_S` +
    `HEARTBEAT_MARGIN_S` by its `LastModified`: a dead worker, the rule of
    `runs/heartbeats.py`); an unreadable lease too. Every lease is bounded by its R2 `LastModified` +
    `LEASE_MAX_SPAN_S` (the longest wait + the longest runtime + the name deadline margin +
    `HEARTBEAT_MARGIN_S`); a readable deadline is capped at that bound, an unreadable lease
    inside it counts and lists every batch, and an older lease never counts. Reading fails
    closed (an R2 error is raised, never "no lease").
  - Lease removal (`runs/lease_release.py`): every request that can end a run
    (`launch_worker`, `cancel_worker`, `terminate_pod`, `cancel_queued_pod`, `reconcile_cloud`,
    `refresh_status`) notes the final runs when it starts and, under the runs lock, outside any
    transaction and after the final status is committed, deletes the lease of every run that
    became final since (a run the request created included: the launch's own `launch_failed`).
    A run becomes final only while its pod is verified gone or never existed (§3.7), so this
    covers every ending path: the verified cancel and stops, the deadline stop, a pod gone in
    refresh step 2, the queued-pod endings of step 1, `resolve_launching` and the launch lookup.
    `refresh_status` releases after step 2, before it reads the leases in step 3. R2 is opened
    lazily; an R2 or credentials failure is logged and never fails or reverts the request
    (collection, which deletes all of `runs/<run_id>/`, or the lease's bound end it). An
    ambiguously failed lease write that stored the object is covered by the same rule. So a run
    that never writes `status.json` (cancelled while queued, `launch_failed`) does not block
    Start here or on other computers until its deadline; a straggler that starts later finds no
    lease and processes nothing.
  - `waits_for_current_run` (batch label, "uploaded, waits for the current run", requirements
    Q27): on a `ready` batch while a live run is known and none lists it
    (`batches/run_scope.py`). Known: the local runs that are not final (their covered batch
    ids) and the live leases `refresh_status` step 3 last read and kept, stored in the table
    `known_leases` (`state/leases.py`; replaced as a whole by each refresh, after R2 was read;
    leases past their `until` by the injected clock, and leases of runs that are final here
    since, are left out), so no list request reads R2 and
    every frontend and process (a fresh CLI call too) gives the same label. Decision: stored
    rather than derived from local state alone, since only R2 knows other computers' runs. An unreadable lease lists every batch, so it makes no
    batch wait. The label is as of the last refresh; the poll keeps it current while results
    are awaited.
  - Known leases agree with the launch (`runs/known_leases.py`): the refresh keeps
    only the leases `may_still_run` keeps, judged by the run ids of the live Runpod entries
    (`runs/pods.py` `listed_sources`, the activity check's rules). A lease written more than
    `LEASE_LAUNCH_WINDOW_S` (1580 s, §3.7 "Run activity") ago whose run has no live entry is not stored (its
    pod request never created a pod, or the pod is gone), so it neither makes a `ready` batch
    wait nor blocks Start for hours. A more recent lease whose run is not listed yet is stored
    with its `until` cut to the end of that settle time; the next refresh judges it again (a
    listed pod restores its full `until`). Accepted: the cut `until` stays until that next
    refresh, so a computer that does not refresh (CLI only) may drop the label while the other
    computer's pod is not listed yet; the launch still refuses then (it judges the lease anew,
    and a recent one counts). While no run is open and nothing waits for collection, any live lease makes each
    refresh read the lists, an orphan one too until its deadline (two GETs; such a lease is
    rare). Fail closed: without a Runpod key, or when the lists
    or a deployed queued pod's lookup fail (logged; the refresh goes on), every live lease is
    stored as read; an R2 failure fails the refresh and leaves the stored leases as they were.
    The R2 lease objects are not changed. The per-batch lease check (cleanup, withdrawals)
    stays R2-only and still counts such a lease until its end.
  - Activity: `cleanup_cloud` and the withdrawal of a leftover manifest (§3.3) use only the
    per-batch lease check (`runs/leases.py` `refuse_if_leased`: a live lease that lists the
    batch gives `run_active` with the lease as its sign; no Runpod lists), so they work on every
    installation. `check_activity` (a local open run, the Runpod lists, heartbeats, any live
    lease: kind `lease`) serves only the launch (one run at a time; another computer's live
    lease counts).
  - Withdrawals: the launch no longer finishes pending withdrawals (its `batch_busy` refusal
    for an unfinished one is gone). The scope counts a leftover whose pending withdrawal is
    recorded as absent, so no lease of this computer lists it; it is finished, under the runs
    lock and while no live lease lists the batch, by the next exclusion or re-review, the start
    of `run_upload`, the manifest step (refused with `run_active` while a lease lists the
    batch) and the extract-only transition. A withdrawal holds the runs lock from its lease
    check through recording the `PendingWithdrawal`, which the "Remaining window" (§3.3)
    relies on.
  - Versions: the lease is required by the worker, yet M6.13 stays on contracts 1.1 (no major
    bump): no desktop is released before M8, and every Runpod run (M4, M7) uses the current
    build. A Runpod run of this build needs the new schema-1 worker image pushed first: an old
    image ignores the lease, which breaks A21 silently (no billing risk).
- **Known batches.** A batch in R2 counts as this database's (`known`) only when its id is in
  the database and the batch was adopted (below) or its manifest is recognised as this
  database's (`upload/leftover.py` `is_known`: the digest a pending withdrawal recorded, or the
  same `created_at` and `scan_root`). Another computer's batch that happens to have the same id
  is unknown. This applies to the launch scope (§3.7), `list_cloud_batches` and the cleanup: a
  `cleanup_cloud` on an id this database knows runs its own checks and confirmations, then goes
  to the unknown batch's path when R2 holds a readable manifest of another batch under the id
  (no manifest, or one that does not read, keeps it this database's).
- **The start** (an installation with the key). `plan_launch` lists every manifest without
  `_done.json`, the unknown ones separately (id, files, audio length), counts them in
  `MAX_RUNTIME_S` and the cost estimate, and each can be deleted from the cloud with one
  confirmation (`cleanup_cloud` on an unknown batch, §3.3). The run's lease lists all of them.
- **Results poll.** `refresh_status` step 3 checks `_done.json` and the results of every
  followed `ready` batch, whoever started the run, so the uploader places the subtitles (next
  to the originals included) as for a run it started. Its response says whether results are
  still awaited (`awaiting_results`: some `ready` batch not removed from the cloud); the GUI
  polls every 300 s while that or an open run says so, with or without the Runpod key, and on
  "Refresh now". The GUI does not derive the condition itself.
- **A batch removed from the cloud by another computer.** Step 3 looks for `_done.json` first;
  a `ready` batch with neither `_done.json` nor its manifest in R2 (this database's own cleanup
  moves a batch to `cleaned` first) is marked by the column `removed_from_cloud`
  (`runs/ready_batches.py`) and shows the batch label of that code ("removed from the cloud by
  another computer"). Its stage is `done`; its actions allow only hiding (`hide_batch`,
  accepted by `set_batch_hidden`) and placing extracted subtitles (the downloads plan only its
  extract jobs, as for `cleaned`); `cleanup_cloud` refuses it (`batch_removed_from_cloud`). It
  no longer counts for `awaiting_results`, is no longer checked by the poll, and its history
  stays. A HEAD in a bucket that does not exist also finds nothing, so before the first mark of
  a refresh the bucket is listed once (`check_access`): a missing bucket (a mistyped name) is
  the refresh's R2 error, never a removal. The mark can be undone: `refresh_status` with
  `recheck` (the GUI sets it at start-up and on "Refresh now") first HEADs the marked
  batches again, and one whose manifest or `_done.json` is back is followed again. So another
  existing bucket of the account still marks every `ready` batch removed, but switching back
  and refreshing restores them; the same covers a batch whose uploader withdrew and published
  its manifest again while this computer refreshed.
- **Download of another installation's job.**
  - `list_cloud_batches` (`batches/cloud_jobs.py`; R2 only): every manifest in R2 that reads,
    with its id, `known`, file count, job count, audio length (each file's first audio object),
    the jobs with a result, and its state (`waiting`: no result; `transcribing`: some results,
    no `_done.json`; `transcribed`: `_done.json`).
  - `adopt_cloud_batch` (`batches/adoption.py`, `adopted_rows.py`; one confirmation, code
    `adopt_cloud_batch`): refuses an id this database already uses (`batch_exists`), reads the
    manifest (`reading.read_manifest`: `batch_not_found`, `manifest_unreadable`) and records the
    batch `ready`, created when the manifest was, with the payload's `adopted`
    (`AdoptedBatch`: the manifest's `uploaded_by`), the summary's `adopted` true (the field a
    frontend reads, e.g. to pre-select `mirror`) and the label `adopted`; its items `uploaded`
    with each `original_path` as stored and the relative path, its jobs pending, its audio
    objects recorded as verified (the remaining time reads their durations). From then on it is
    followed by `refresh_status` and downloaded like any batch, again any number of times (Q25).
  - The manifest is untrusted input. Each item's path below the scan root is split with the
    manifest's `path_flavor`; adoption refuses the manifest (`manifest_path_invalid`, naming the
    item) when a part is no single name on every OS (`placement/naming.py` `unsafe_part`:
    empty, `.` or `..`, a NUL, `/` or `\`, or a drive or an anchor; a POSIX part `..\..\x` or
    `C:evil` is refused). The placement planner splits sources and the scan root with the
    batch's own `path_flavor` (`TargetNames.source_flavor`) and only targets with the target
    rules; for any batch it refuses a source whose relative part below the scan root is empty,
    `.` or `..`, or holds a separator, drive or anchor of that flavour (`source_path_invalid`);
    every other character of a folder or file name it copies into a target (`mirror`,
    `flat_with_folders`) goes through §3.5's name rules, which make it valid on the target OS.
    The contract's own check (`Manifest._check_paths`) refuses `.` and `..` parts in `scan_root`
    and every `original_path`, split as written in the manifest's flavour (no schema version
    change: the desktop never wrote such paths).
  - Placement: `mirror` into a chosen folder (the folder takes the place of the scan root, so
    the original relative folders and file names are kept), `flat`, `flat_with_folders` and
    custom work from the relative paths; `next_to_media` is refused (plan error
    `no_local_sources`), since the originals are on another computer. In the custom plan,
    `source_path` is the manifest's `original_path` and `original_folder` its parent in the
    uploader's path flavour; they identify the file and are not checked on this computer.
  - Not available for such a batch: retry (the uploader decides) and the "audio" cleanup
    (`adopted_batch`, and not in its `actions`); it has no subtitles extracted from inside video
    files (they are made and kept only on the uploading computer, §3.3).
  - The manifest keeps each file's absolute original path, as the requirements ("UI app:
    conversion and upload") ask, so every bucket user can read the uploader's paths (A22,
    decided: kept; no contract change). Other computers derive the relative paths locally and
    refuse unsafe parts (above).
- **Downloading twice.** Results leave R2 only through `cleanup_cloud` (manual; `everything`
  asks a second time while this database has a job without a placement outcome; an unknown
  batch's `everything` asks once, with no download check). Nothing deletes results on its own,
  so both installations can download in any order and as often as they like. The remaining
  risk is a manual "everything" on one computer before the other one downloaded (Q35):
  - Installation id (`state/installation.py`): a random ULID, not hardware-based, from its own
    injected port (`Ports.installation`, not the shared id source, so goldens and M6.11's
    id-draw matching do not shift), kept as the file `installation_id` in the data dir. It is
    created on first use and written atomically (a temporary file, fsync, then `os.replace`); a
    file that does not hold a valid id is replaced the same way (the only cost: this
    installation's earlier uploads then get the stronger warning). The requests that use it
    have opened the database, so the process holds the writer lock; a lock in the object
    serialises its threads. The architect asked for a machine ID; an id per installation
    identifies the uploader without hardware access, and two installations on one machine are
    distinct uploaders.
  - Every manifest the manifest step builds names it as `uploaded_by` (the worker ignores it,
    and older readers ignore unknown fields). The run lease and `uploaded_by` share one bump to
    1.1; `SCHEMA_VERSION` is one constant, so the worker's results are written as 1.1 too (1.2
    since M8.9 adds the results' `checks`, §4).
  - The "delete everything" confirmation has two forms (two codes). The plain one
    (`cleanup_everything`, `cleanup_unknown_batch`) when this installation uploaded the job: a
    known batch that was not adopted (the database proves it, also for a repeated cleanup
    after the manifest is gone), an adopted batch whose `uploaded_by`, stored at adoption, is
    this installation's id, or an unknown batch whose manifest names it. Otherwise (an adopted
    batch of another computer or without the field, an unknown batch of another computer or
    without the field) the stronger form (`cleanup_everything_uploaded_elsewhere`,
    `cleanup_unknown_batch_uploaded_elsewhere`) adds: "Another computer uploaded this job; it
    may still need to download the subtitles." It is a warning, never a refusal; the GUI shows
    it emphasised (`gui/cleanup/constants.py` `WARNING_CONFIRMATIONS`).
- **Batch ids.** Ids are unique only per database; an upload already checks that nothing exists
  under its id in R2 before its first object (§3.3 upload), so two computers creating a batch in
  the same second do not mix.

## 4. R2 object layout (contract)

```
batch_metadata/<batch_id>.json            manifest, written by desktop only, last (= ready)
<batch_id>/audio/<ulid>[.a<track>].<ext>  input audio, written by desktop only
<batch_id>/results/<ulid>.<lang>.srt      subtitle, written by worker only (empty if no speech/failed)
<batch_id>/results/<ulid>.<lang>.json     job result (= done marker): status ok|no_speech|failed, error, timings,
                                          engine settings, aligned, transcript checks (1.2)
<batch_id>/_done.json                     batch summary, written by worker after the last job
<batch_id>/_deleting.json                 marker of a desktop's cleanup of a batch it does not know: written first, deleted last
runs/<run_id>/status.json                 heartbeat + progress, overwritten by the worker every ~30 s
runs/<run_id>/worker.log                  worker log, uploaded periodically and before terminate
runs/<run_id>/launch.json                 the run's lease (1.1): the batches it may process, written by the launching desktop
runs/<run_id>/claim.json                  the run's claim (1.3): the pod that owns the run, created once (If-None-Match: *)
                                          after its GPU self-test passed
runs/<run_id>/failed-<pod_id>.json        report (1.3) of a pod whose engine start or GPU self-test failed before any
                                          claim: the reason and the GPU diagnostic, written once
runs/<run_id>/failed-<pod_id>.log         that pod's log (1.3), written once, before its report
```

- Single-writer rule: every object has exactly one writer (desktop or worker), so no
  read-modify-write races exist. `runs/<run_id>/` is worker-written except `launch.json`, which
  only the launching desktop writes (and deletes once the run is final); collection deletes
  both. `claim.json` is created by the first pod of the run whose engine started and passed
  its GPU self-test, and can only be created, never replaced; only the run's collection
  deletes it. A `failed-<pod_id>.*` pair is written once, by that pod only, and only that pod
  writes under its id; collection deletes it with the run's other objects (plans/secure-gpus.md
  §5a).
- Versioning of the 1.1 additions (the lease, `uploaded_by`): no major bump; §3.9 "Run scope"
  gives the reason.
- Result write order: `.srt` first, then `.json` with `If-None-Match: *` (R2 conditional PUT),
  so the JSON is the "done" marker and an existing result is never overwritten, even if two
  workers overlapped.
- Versioning: the manifest and results carry `schema_version`; each side refuses a major
  version it does not know (the worker records it in the run log, the desktop shows an error).
- The worker validates that each `audio_object_key` lies under `<batch_id>/audio/` and that
  `batch_id` matches the manifest file name.

Manifest: `schema_version`, `batch_id`, `created_at`, `scan_root` (+ `path_flavor`
`windows|posix`), `items[]`. Item: `item_id` (ULID), `original_path` (absolute), `source_size`,
`source_mtime_ns`, `media_kind`, `audio[]` (`object_key`, `track_index` (null for an audio
file), `extension`, `codec`, `duration_s`, `size_bytes`), `jobs[]` (`language`, `mode`,
`audio_object_key`); from 1.1 the optional `uploaded_by`, the uploading installation's id
(§3.9, Q35). `scan_root` and every `original_path` have no `.` or `..` part, split as written in
the manifest's flavour.

Run lease (1.1, `RunLease`): `schema_version`, `run_id`, `batch_ids` (at least one, each once),
`deadline_at` (the pod name deadline).

Job result checks (1.2, `JobResult.checks`, optional; None from an older worker and for a
failed job): `repeats[]` (`kind`, an open set of lower-case names: `words` (a word or phrase
repeated in a row inside one segment) or `segments` (consecutive segments with the same text)
today, so a later worker can add kinds an older reader skips; `text` (case-folded, punctuation
dropped, at most 120 characters), `words`, `count` (at least 2), `segment_index`, `start_s`; in
no guaranteed order), `total` (repeats found in all, `repeats` holding at most a capped number;
optional) and `compression_ratio` (the highest zlib ratio of a 500-character window, coded one
byte per character; None under 100 characters). The worker reports; the desktop judges (§3.3 "Careful advice"). An older desktop
ignores the field (unknown fields are ignored) and reads 1.2 (same major); a 1.1 worker writes no
checks, so nothing is advised for its results.

Run claim and failed pods (1.3, `claims.py`; plans/secure-gpus.md §5a): `RunClaim`
(`schema_version`, `run_id`, `pod_id` of letters and digits only, `gpu` (the NVML name;
`unknown`, which readers treat as a missing name, `RunClaim.gpu_name`), `claimed_at`) and
`PodFailure` (`schema_version`, `run_id`, `pod_id` of letters and digits only, `reason` (an
open set: `self_test`, `engine_start`), `diagnostic`: the pod's `GpuDiagnostic`, whose
`pod_id` must be the report's). `RunStatus` gains `engine_ready` (default false: the engine
started and passed its GPU self-test on this pod; a claimant's every status says it, since it
claims only then) and the optional `diagnostic` (only in a `failed` status: a claimant whose
engine cannot start again). `GpuDiagnostic` (`diagnostic.py`): the pod id and time, `stage`
(an open set: `model_load`, `self_test_decode`, `self_test_torch`, `unknown`), the GPU name,
compute capability, driver and the CUDA version it supports, the runtime versions, the
contracts version, the image's `CUDA_VERSION`, the sanitized error, the exception types and at
most 10 frames (file, line, function); every string, the frames and the runtime map are
bounded, so an object read from R2 cannot bloat the desktop's payload. An older desktop ignores the new fields; a 1.2 status reads
as not ready, without a diagnostic.

Implementation: `packages/contracts` (`classes.py` models, `claims.py` and `diagnostic.py` for
the 1.3 run models, `base.py` for the base model and shared field types, `layout.py` key
builders/parsers, `claim_layout.py` for the claim and failed pod keys (`parse_failed_pod_key`
for a listing), `reading.py`). Readers always go through `reading.read_*(key, body)`
(`read_run_lease` for the lease, `read_run_claim`, `read_pod_failure`): it refuses another major version before validation (`UnsupportedSchemaError`) and checks
that the object's batch / item / language / run id matches its key. Stored objects accept any well-formed language code (forward
compatibility); the Whisper language set is enforced where the desktop app builds requests.

Paths are stored as text exactly as the OS reported them (no case or Unicode normalisation),
plus `path_flavor`. Names that are not valid Unicode (unpaired surrogates on Windows, non-UTF-8
bytes on POSIX) are rejected at scan time with a visible warning instead of being mangled.
How names are compared (sidecar stems, selection paths) is the path-flavour rule of §3.2.

## 5. Worker (Runpod)

### 5.1 Image

- Base: `nvidia/cuda:12.8.1-base-ubuntu24.04` + uv-managed Python 3.13 + the worker's
  locked dependencies (WhisperX 3.8.x, `torch~=2.8` cu128 from the PyTorch index) + system
  ffmpeg. cuBLAS/cuDNN 9 come from the torch wheels; `LD_LIBRARY_PATH` points CTranslate2 at
  them, and start-up asserts that CTranslate2 sees the GPU. No sshd (proxied basic SSH).
  The Runpod `cu1300`/`cu1320` images are out (CTranslate2 has no CUDA 13 wheels); the
  `cu1281-torch280` image fits but keeps Python/torch outside `uv.lock`.
- Baked models: `large-v3` (CT2 fp16, 3.09 GB), the alignment models for `hu` (HF) and
  `en` (a torchaudio bundle, which lives in the torch hub cache, not the HF cache). `HF_HOME`
  and `TORCH_HOME` point to the same fixed paths at build time and run time.
  `DISABLE_SAFETENSORS_CONVERSION=true` (image ENV, so bake and run time) stops transformers'
  background safetensors conversion, which otherwise caches a second, unused 1.26 GB copy of the
  `hu` weights (`research/runpod.md` §11). WhisperX 3.8
  defaults to pyannote VAD; the worker uses Silero. WhisperX's own Silero loader calls
  `torch.hub.load("snakers4/silero-vad")`, which contacts GitHub on every start, so
  `engine/silero.py` builds WhisperX's own `Silero` while `torch.hub.load` is temporarily
  redirected to `$TORCH_HOME/hub/snakers4_silero-vad_master` (`source="local"`), and passes
  it as `vad_model`. The image bakes that repository from a pinned release commit (v6.3); the
  archive is downloaded with retries, its SHA-256 checked and it is unpacked safely
  (`engine/archive.py`). Careful mode uses faster-whisper's Silero ONNX model, which ships with
  the package. The Whisper model is loaded with `local_files_only`, so the engine never
  contacts Hugging Face for it. Alignment models for other enabled languages are downloaded at
  run time to the container disk; if that fails, the job runs unaligned.
- The `engine` extra pins `torch~=2.8.0` (WhisperX's pin) from the PyTorch cu128 index with a
  `sys_platform == 'linux'` marker, so the universal `uv.lock` still resolves on Windows/macOS.
  Its floor `ctranslate2>=4.9.1` keeps a re-lock from falling back to a version without
  Blackwell (sm_120) code (`plans/secure-gpus.md`).
- `apps/worker/Dockerfile` (built from the repository root; `.dockerignore` keeps tests, docs
  and secrets out of the context): uv (pinned by digest) installs Python 3.13 and the locked
  environment into `/opt/venv` (`--frozen --no-dev --package transcribe-worker --extra engine`,
  dependencies before the workspace code so they are cached), `LD_LIBRARY_PATH` points at the
  cuBLAS/cuDNN libraries of the torch wheels, `python -m transcribe_worker.engine.bake`
  downloads the models into `HF_HOME=/opt/models/huggingface` and `TORCH_HOME=/opt/models/torch`,
  and the entry runs as `tini -s -- transcribe-worker-entry` (`-s`: tini registers as the child
  subreaper, since Runpod does not always start the entrypoint as PID 1; without it tini warns
  "Tini is not running as PID 1"). Both base images are pinned by digest.
- The CI image build frees runner disk space first (the image is roughly 10 GB).
- Published to public Docker Hub as `markfazekasgh/transcribe-ui-worker` by CI with tags
  `sha-<short>`, `latest`, `schema-<contracts major>` and `schema-<contracts major>-claim` (the
  claiming image, which a desktop from A3b on pins through its own template, so no host can
  hold a non-claiming image under it; plans/secure-gpus.md §5a "Only a claiming image"), as an
  OCI image with zstd layers
  (A26): Docker unpacks them about 2.5 times faster than gzip with Go's decompressor
  (`research/runpod.md` §11), and pulls them from Docker Engine 23.0.0 on. `docker push` is not
  used: the push job copies the smoke-tested image from the Docker daemon with `skopeo copy
  --format oci --dest-compress-format zstd` (skopeo from its official image, pinned by digest,
  since the runner's packaged skopeo cannot talk to Docker 25+) to `sha-<short>` only, reads it
  back and fails unless every layer is zstd and the image is the smoke-tested one (same layer
  DiffIDs and run settings: entrypoint, command, environment, user, working folder and labels;
  skopeo rewrites the config as an OCI config, so its digest is not the Docker image id). Only
  then do `schema-<major>`, `schema-<major>-claim` and `latest` move to the same manifest
  (`--preserve-digests`), and all four tags are read back again: same checks, one digest. The build job runs the same
  conversion and checks into a local OCI layout on every run, pull requests included. The pushed
  digest is new (skopeo compresses the daemon's uncompressed layers and rewrites the config);
  nothing pins it. The desktop app uses the `schema-<major>` tag of the contracts version it was
  built with, so it always gets a compatible worker even when a desktop-only change did not
  rebuild the image.

### 5.2 Process model

```
entry (PID 1 via tini, stdlib-only Python module, no app imports)
 ├─ 1. spawns the watchdog: a separate stdlib-only Python process that sleeps until
 │     MAX_RUNTIME_S (parsed with a safe default if invalid), then terminates the pod
 ├─ 2. runs `transcribe_worker.run` as a child process (imports, config, GPU check, pipeline)
 └─ 3. after the child exits for any reason: terminate own pod; with KEEP_POD_ALIVE=true
        (test mode) it sleeps instead, and the watchdog ends the pod after MAX_RUNTIME_S
MAX_RUNTIME_S: 2 h in test mode; in production derived from the total audio duration
            with a margin, passed by the desktop app at launch
terminate = DELETE /v2/pods/$RUNPOD_POD_ID, retries with backoff; after a few failures also
            POST /v2/pods/{id}/action {"action":"stop"}; verified by GET. It never gives up:
            the entry and the watchdog keep retrying and never exit while the pod exists
```

The entry never exits on its own: an exiting PID 1 presumably makes Runpod restart the
container [I, to verify at the first approved run], which would start a fresh, billed worker and
reset the watchdog. Further rules (implemented in `apps/worker/.../entry/`, covered by flow
tests):
- The entry keeps its own deadline: the child is killed at `MAX_RUNTIME_S`, and in test mode
  the entry terminates the pod itself at the deadline or as soon as the watchdog has died.
- A child that exits with exactly `EXIT_CLAIM_LOST` (87; the entry keeps its own copy,
  `CLAIM_LOST_EXIT_CODE`) found its run claimed by another pod or over and wrote nothing: the
  entry terminates the pod at once, also with `KEEP_POD_ALIVE`. Every other code keeps test
  mode as before, also a pod whose engine failed before its claim (exit 1, after its
  `failed-<pod_id>` report).
- SIGTERM/SIGINT/SIGHUP end the run phase through `finally`; from the termination phase on
  they are ignored, so a repeated SIGTERM cannot interrupt it.
- Any error during a terminate attempt is retried, never propagated.
- A 404 counts as "gone" only after the pod was seen (start-up probe, successful DELETE):
  with a wrong pod id or base URL every call returns 404. An unknown pod does not start the
  worker; a pod id without an API key does not start it either and waits to be killed from
  outside (layers 3-5) instead of exiting.
- The client sends the key only to `https://*.runpod.io` (or `http://127.0.0.1` in tests),
  refuses redirects, and error messages never include response or request data.

Termination layers, each sufficient on its own for the failures it covers:

1. Entry `finally` after the child exits (normal end, crash, config error, missing GPU).
2. Watchdog process, independent of the entry and the child: covers hangs and a blocked entry.
3. Desktop app deadline and startup reconciliation (only while the app runs, §3.7).
4. External reaper (`transcribe_worker.reaper`, CLI `transcribe-worker-reaper`, run by
   `reaper.yml` every 15 minutes with a pods-only key): one pass lists `GET /v2/queued-pods`
   and `GET /v2/pods` (all pages), cancels queued pods in status `QUEUED` and terminates pods
   not yet `TERMINATED` whose name parses and whose deadline plus a 10-minute grace (so it does
   not race layers 1-2) has passed, then confirms each by `GET` (404, `TERMINATED`, or a queued
   pod no longer `QUEUED`). Queued pods go first, so one that deploys while being cancelled
   shows up in the pod list read afterwards. A name with the prefix that does not parse is left
   alone and fails the run; other pods are never touched or logged by name. List items are
   parsed leniently: any JSON value (or none) of `id`, `name`, `status` and `createdAt` is
   accepted, a non-string becoming null, so one odd entry or format change cannot fail the
   list; list items that are not JSON objects are dropped unlogged and fail the run. Entries
   without a string name are foreign (never logged); an app entry whose status is not a string
   fails the run but is still handled by its deadline; app entries are validated one by one. An
   app entry whose id is not a string fully matching `[A-Za-z0-9_-]{1,64}` is left alone and
   fails the run. A deadline not yet due that lies more than 32 days (`MAX_DEADLINE_SPAN`:
   Runpod's 30-day queue maximum + the 24 h `MAX_RUNTIME_S` ceiling + a day of margins) after
   the entry's `createdAt` is treated the same way, so a wrong deadline cannot silently disable
   this layer; deadline arithmetic cannot overflow (year 9999 included). A missing, non-string,
   unparseable or naive `createdAt` fails the run, but the entry is still handled with the pass
   start as its creation time (a `createdAt` after the pass start is capped to it). Untrusted
   names and ids are logged truncated and escaped (`%r`), so they cannot inject workflow
   commands. The public run log may show pod ids, run ids, deadlines and action times
   (architect decision, `requirements.md` "Failure handling"). Each call is retried a few times within the pass. The queued phase starts no new
   cancel after 1 minute from the pass start, its list included (a slow list fails the run, and
   a queued pod that deploys meanwhile is caught by the pod phase); the pod phase always lists
   and starts terminates until 4 minutes after the pass start or 2 minutes after its own start,
   whichever is later, so a slow queued phase cannot starve it. The hard bound is the job's
   15-minute timeout. Assuming one-page lists and that the 30 s HTTP (socket) timeout bounds
   each operation (a trickling response or slow DNS lookup can exceed it), the pass ends after
   about 10.7 minutes (one action up to 231 s; the arithmetic is in `reaper/constants.py`). Any
   failure exits 1 while the other pods are still handled. `--dry-run` sends no DELETE. Covers
   failures before Python starts (image pull failure, crash loop) and queued pods that start
   while the desktop app is closed. The HTTP layer is the entry's `ApiSession` (same URL,
   redirect and error-message rules).
5. Account spend limit and low-balance alert (a zero balance stops pods instead of
   terminating them, which still bills volume storage).

The entry module is deliberately tiny and stdlib-only, so an import error in the app cannot
prevent termination; a CI test runs it inside the built image against a fake API. Whether the
pod-scoped `RUNPOD_API_KEY` may delete its own pod is checked at the first approved run (§7);
if not, a separate
pods-only key is passed as a Runpod secret. The run's claimant (§5.3 "Claim") also uses
that key in the worker's child, through the entry's `ApiSession`, to read its own pod and to
list and cancel the run's other queued pods; whether the pod-scoped key may do that is not verified
(`research/runpod.md` "Items to test" 12), and a refusal is only logged once.

### 5.3 Pipeline

- Before the claim (plans/secure-gpus.md §5a "The worker", `pipeline/runner.py`,
  `pipeline/starting.py`) the worker writes nothing to the run's shared objects (no status,
  log, result, backup restore or claim). It plans (Discover, below; reads only), starts the
  prefetch and the engine (the model load and the GPU self-test), and only then claims.
- Discover (A21, §3.9 "Run scope"): read `runs/<run_id>/launch.json` and load the manifests of
  the batches it lists, skipping those with `_done.json` (`pipeline/plan.py`). A missing lease
  means the run is over: the pod logs it, writes nothing in R2 or its backup folder and exits
  `EXIT_CLAIM_LOST`. An unreadable lease (`RunLeaseError`) or an R2 failure while planning
  fails the run once the pod claimed it (every pod would fail the same way). A listed batch
  whose manifest is gone is skipped. Backups are restored only for the listed batches' pending
  jobs, and only by the claimant; an invalid backup is noted and removed after the claim.
- Failed engine start (`pipeline/pod_failure.py`): a model load or self-test failure, or a
  start that timed out or died, before the claim: the pod writes `failed-<pod_id>.log` (its
  log) and then `failed-<pod_id>.json` (`PodFailure`: the reason `self_test` or
  `engine_start` and the sanitized `GpuDiagnostic`), both with conditional puts, and exits
  `EXIT_FAILED`; nothing else. The run's other queued pods may still claim the run. A run with
  only backups to restore starts the engine too (one code path, about 15 s).
- Claim (`pipeline/claim.py`), once the self-test passed: the lease is read again (missing: the
  run is over; `EXIT_CLAIM_LOST`, nothing written), then `runs/<run_id>/claim.json` is put
  with `If-None-Match: *` (`config.pod_id`, the NVML GPU name read in the worker's process,
  the time). A `412` or an ambiguous answer reads the claim back: this pod's (a lost answer, a
  restarted container) goes on; another pod's or an unreadable one is lost (logged with the
  owner's pod, GPU and claim time; nothing written; `EXIT_CLAIM_LOST`); a missing one goes
  back to the lease. R2 failures retry with a capped backoff, the waits cut so that no attempt
  starts later than `CLAIM_BUDGET_S` (300 s) after the first; then the run fails
  (`EXIT_FAILED`) with nothing written. The budget is checked between attempts: an attempt's
  R2 calls are bounded by the R2 client's own retries and timeouts, so giving up can come
  later. A pod id that is not letters and digits fails at the worker's start (`EXIT_FAILED`,
  nothing written). Every pod claims, a single pod too. The claimant then publishes its first
  status (with `engine_ready`), starts the owner's cancel and works.
- Order: all pending jobs of the run are sorted by language, then batch, then item, so the
  per-language alignment model is loaded once per language (the previous one is released and
  the CUDA cache emptied first); the Whisper model stays loaded.
- Audio of an item with several languages is needed in several passes: downloaded audio stays
  in a size-bounded cache on the container disk (least recently used evicted) and is
  downloaded again if evicted (R2 has no egress fee).
- The desktop app sees each job's result as soon as its JSON exists; `_done.json` appears only
  when the batch's last language pass is finished.
- Streaming, not "download everything first": a bounded prefetch queue downloads the next
  few audio files while the GPU transcribes the current one; each result is uploaded and
  backed up as soon as it is ready. At most the in-flight item is lost on interruption.
- Idempotent: a job whose result JSON already exists in R2 is skipped, so a restarted pod
  continues where the previous one stopped and successful results are never redone or
  overwritten (conditional PUT, §4).
- Per job: ffmpeg decodes the first audio stream to 16 kHz mono 16-bit WAV (robust for
  AC3/E-AC3/DTS/TrueHD) → WhisperX `large-v3`, fp16, forced language, batch 16, Silero VAD →
  wav2vec2 alignment (skipped with `aligned: false` when the language has no model) → quality
  checks on the raw transcript, which only report (careful mode is the user's choice, a
  `careful` job uses it from the start and nothing is re-run on its own): every run of at
  least 3 consecutive segments with the same text (case and punctuation ignored, apostrophes
  and hyphens inside words kept, empty segments skipped), and every run of a word or phrase of
  1-6 words repeated at least 3 times in a row inside a segment (in such a segment run only in
  its first segment; at each place the run covering most words, the shortest n-gram on a tie,
  so "no no no no" is 'no' 4 times; in unspaced scripts such as CJK and Thai words are not
  split, so these repeats are not found there, and only the compression ratio and the
  identical-segment runs cover them); at most 20, most repetitions first, with `total`
  counting them all; and the highest zlib compression ratio of 500-character windows 250
  characters apart (so a loop across a window edge is whole in one), each window coded one
  byte per distinct character, so Thai
  or CJK text (3 UTF-8 bytes per character) reads like Latin text. A checker error loses
  only the checks (logged), never the transcription. They go into the result's `checks` (§4)
  → empty segments dropped
  and repetition loops (3 or more identical consecutive segments, case and punctuation
  ignored) collapsed to their first segment; a sentence said twice stays → cue builder (max
  42 chars/line, 2 lines, 1–7 s, split at sentence ends, pauses > 0.6 s and clause marks; a
  dot after an initial, a dotted acronym or a one- or two-digit ordinal is no sentence end) → SRT.
  No cues means `no_speech` with an empty SRT.
- Cue timing: a cue lasts at least 0.1 s even when engine word times overlap; the later cues
  move for it, but at most 0.5 s: beyond that, the pile of cues shares the time evenly, so
  overlapping times cannot shift the rest of the file.
- Unspaced scripts (Chinese, Japanese, Thai, Lao, Khmer, Myanmar, Tibetan) are detected by
  character (Unicode block), not by `Transcript.language`, because Whisper output mixes in
  Latin words. In a segment containing unspaced text, words are joined without a space where
  the segment text has none between them (WhisperX aligns these languages per character),
  or, for words not found in the segment text, next to an unspaced character; a segment
  following unspaced punctuation ("。") is joined too. Spaces the engine wrote (Thai phrase
  breaks) stay; spaced text is never joined.
  Unspaced text is split into units (a character with its combining marks and attached
  punctuation; no break before closing marks or small kana, nor after opening marks) that
  share the word's time, or the segment's when untimed, in proportion to length, so the
  line and cue limits hold; lines and cues may break between units. Thai and similar
  scripts therefore break mid-word (no dictionary); CJK lines count characters, not display
  width (42 characters for every language, requirements "Deployed app (worker)"). The n-gram
  quality check splits on spaces, so it does not see loops inside unspaced text (the
  compression and segment checks still do).
- Log (M8.9): each job logs its forced language and mode when it starts ("language 'en'
  (forced, no detection), normal mode, ... s of audio") and one INFO line when it is done
  (status, mode, audio length, wall time, speed, the number of repeats found and the
  longest). WhisperX's own start-up notice "No language specified, language will be detected
  ..." (the shared model is loaded without a language) is dropped by a filter on the
  `whisperx.asr` logger in the engine process, which logs its own line instead: every job
  passes its language, so no detection runs.
- The engine runs in its own process (`engine/host.py`, spawned, models loaded once), because
  a CUDA call cannot be interrupted: the per-job timeout (at least 10 min, 1 s per second of
  audio, doubled in careful mode) kills that process, the job is `failed`, and the next job
  starts a fresh engine. An engine crash (native abort, OOM kill, even while idle) is handled
  the same way. A decode error, a missing audio object or any engine or subtitle error marks
  only that job `failed` (the error text goes into the result) and the run continues. A
  storage or disk problem while preparing the audio is not the file's fault: the job gets no
  result and the next run tries it again. If the engine cannot be started (at the beginning or
  after a crash), the run fails (exit 1) without writing results for the remaining jobs.
- Order inside a run: batches whose results are all in R2 get their `_done.json`, then results
  from the backup are uploaded, and only then does the engine start, so a broken engine never
  keeps backed-up results from reaching R2.
- Alignment: the language's aligner is loaded before decoding; if it cannot be loaded
  (download, disk or memory problem), the job is transcribed without word alignment
  (`aligned: false`) instead of failing, and the next job of that language tries again. If
  aligned parts lose any letter of their segment (WhisperX drops parts whose times stay NaN),
  the segment is kept whole and unaligned.
- Careful decoding uses faster-whisper's Silero VAD with 500 ms minimum silence and 400 ms
  speech padding (its default 2 s silence lets music between lines through).
- Careful decoding is faster-whisper's sequential `WhisperModel.transcribe` on the same
  CTranslate2 model (batch size 1, beam 5, temperatures 0–1.0 in 0.2 steps with the
  compression-ratio/log-prob/no-speech checks, `condition_on_previous_text=False`, its Silero
  VAD): WhisperX's batched pipeline decodes each chunk once (with its default `beam_size` 5)
  and ignores temperatures and fallback thresholds, so `asr_options` cannot express it.
  Alignment runs one segment at a time; a segment WhisperX returns nothing for (its times stay
  NaN) keeps its transcription times without words. Only
  the engine adapter modules (`engine/whisperx_engine.py`, `engine/silero.py`,
  `engine/bake.py`) import the GPU stack; the conversion of WhisperX
  output into the engine `Transcript` (`engine/convert.py`) is pure and tested in CI.
- Backup: each result file is also written to the Global Volume
  (`/workspace/backups/<R2 key>`) as a whole file (object-store semantics: no rename-based
  atomicity there): the SRT first, then the result JSON, which is never overwritten and marks
  a complete backup. When planning, a job whose result is missing in R2 but has a valid backup
  (SRT and JSON) is uploaded from the backup instead of transcribed. Backup errors are only
  logged; R2 is the primary copy.
- Upload: the SRT is not written when the job's JSON already exists (another worker finished
  it), then the JSON with `If-None-Match: *`. A failed upload leaves the batch open; the next
  run uploads the backup. Two overlapping workers could still pair one worker's SRT with the
  other's JSON (the SRT PUT is unconditional); the single-worker rule (§3.7) keeps that out.
- Timeouts keep a stuck call from holding a billed pod: R2 requests have 10 s connect and 30 s
  read timeouts with 5 attempts; at the end of a run the heartbeat and prefetch threads, and an
  in-flight status upload, are waited for at most 60 s each (the final status is then written
  over the stuck upload).
- Anything left for the next run (audio not prepared because of storage, disk or ffmpeg
  problems, including a disk filling up during decoding; a result or backup that could not be
  uploaded; a batch summary that could not be written) makes the run end as failed (exit 1)
  once every other job is done, so the app never reports a clean run with work missing.
- A batch whose jobs all have a result in R2 gets `_done.json` with the counts of every result
  (earlier runs included), also when an earlier run stopped right before writing it. After the
  last job (and nothing left for the next run): exit 0, and the entry terminates the pod.
- Run status: `status.json` and the JSON-lines log are uploaded at start, on every job change
  and every 30 s (`starting` → `transcribing` → `finished`, or `failed` with the error when the
  run itself fails, e.g. R2 unreachable), only by the claimant; every status says
  `engine_ready`, since the pod claimed only after its GPU self-test. An engine that cannot
  start again after the claim (after a crash or a timeout) adds a `diagnostic` to the failed
  status (`pipeline/diagnostic.py`), and that status's error is sanitized.
- Owner's cancel (every claimant, `pipeline/competitors.py`; no call without the pod key or
  outside Runpod): once its first status is in R2, a background thread reads the own pod's
  name (it must parse to this run's id), lists `GET /v2/queued-pods` (at most `MAX_PAGES`, 20 pages; more is logged; the
  competitors on the pages read are cancelled, any beyond are left to the desktop and the
  reaper) and cancels only the `QUEUED` queued pods named exactly
  so, whose id fits `ITEM_ID_PATTERN`, never the one this pod deployed from; each attempt and a
  summary are logged, a 401/403 once (no call after it), any other failed cancel counted and the
  next one tried, a list that fails or cannot be read logged once; within
  `COMPETITOR_CANCEL_BUDGET_S` (60 s), and nothing it does fails the run (the desktop and the
  reaper cancel what it leaves). The Runpod REST paths, list rules and lenient response models
  it shares with the reaper are in `runpod_rest`.
- Disk use (`pipeline/audio.py`): total, used and free GB of `/` and of the work folder's
  filesystem are logged at start, after each batch's language pass (the audio cache at its
  fullest) and at the end, so a Runpod run shows whether the image counts toward the container
  disk (`research/runpod.md` §11). Reading the usage never fails the run.
- Phase times (`pipeline/process.py`, `pipeline/runner.py`; log only, never in a result): each
  job whose engine step returned logs `engine phases:` aligner (alignment model load), load
  (ffmpeg decode), asr (Silero VAD and the Whisper decode together; WhisperX runs them in one
  call) and align (with the number of segments aligned, one `whisperx.align` call each), its mode,
  audio duration and peak GPU memory, right after the engine returns. Every job then logs `other phases:`
  wait (for the prefetched audio), build (cues, SRT, checks) and upload (backup and R2 writes).
  The run ends with the sums (jobs whose engine step did not return count only in wait and
  upload), to show where the GPU idles.
- GPU and pricing log (log only, never in a result; what a GPU type's real speed and cost need,
  `plans/secure-gpus.md` §8):
  - Everything GPU-related is read in the engine process (`engine/host.py`, which holds the
    run's only CUDA context) through an injected probe (`engine/interface.py` `GpuProbe`, built
    there from a "module:callable" path like the engine). The parent never calls `torch.cuda`: a
    second context would add its own memory to the device-wide figure. The real probe
    (`engine/gpu.py`) reads NVML (`libnvidia-ml.so.1`, mounted by the NVIDIA container runtime)
    through `ctypes`, so no new dependency. Without NVML (CI, the image smoke test) every figure
    is unknown, the line says why, and nothing fails; the same holds for a single call the driver
    lacks or refuses. The run's claim reads the GPU name through the same probe in the worker's
    process (NVML opens no CUDA context).
  - At each engine start the engine process first sends the NVML facts, before the models load,
    so a start that dies or hangs still names the GPU; the parent logs them as `GPU:` (name,
    compute capability, total memory, the driver's version and the newest CUDA version it
    supports). A probe that cannot be built or whose facts raise gives unknown figures with the
    reason. The runtime versions are read next, before the models load, by the engine module's
    `runtime_versions()` (`engine/failure.py` `read_runtime`, which never raises), so a failed
    start reports them too: it sends a `StartFailure` (`engine/startup.py`: the stage, the
    sanitized error, the child's last 10 frames, the versions), which `EngineStartError`
    carries (its message is the report's error). When the engine is ready the parent logs
    `engine runtime:` the versions it reports
    (torch, the CUDA it was built for, cuDNN, CTranslate2, the device name torch sees; each read
    on its own, so one failure loses only that one), then `GPU self-test passed in ... s`. The
    wait for "ready" gets what is left of the one start limit, and a start that hangs fails with
    "engine start timed out after {limit} s". A restart keeps the last successful start's
    runtime versions and self-test time until its own "ready" replaces them, so a restart that
    fails before "ready" (also by a failed self-test) still leaves them in the pricing summary;
    the summary's `self_test_s` is therefore that of the last successful start. A start message
    the parent cannot read (validated as `GpuFacts` or `ReadyReport` before anything of it is
    kept) fails the start and kills the engine ("engine sent an unreadable start message: ...").
    A message that cannot even be unpickled (the error is logged) or is not a (kind, payload)
    pair kills the engine too and fails the start or the job ("engine sent an unreadable message
    during the {start|job} ({error type, or what it is})"). Any failure of the spawn itself (an
    OS error, a failed pickling or import) is an engine start failure, so the run stops. Any
    other failure that ends a start early, or interrupts a job's send or wait or the close's wait
    (also Ctrl+C), kills the engine before it is raised; an interrupt inside the spawn before the
    child has a handle cannot, and that child ends at its first send on the closed pipe.
  - GPU self-test: right after the models load, the engine process runs CTranslate2's Whisper
    encoder and decoder on a second of silence (`Transcriber.self_test_decode`; without the VAD,
    which would drop silence before the GPU), then one torch convolution
    (`Transcriber.self_test_torch`). If it fails (e.g. a GPU
    architecture the wheels have no kernels for, such as missing sm_120 code), the engine start
    fails ("GPU self-test failed on {GPU name} (sm_{cc}) after ... s: {error}; the image may not
    support this GPU"), so the run fails at once (exit 1, no results
    written) instead of failing every job one by one; it runs at every engine start, so a GPU
    fault that kills the engine mid-run stops the run at the restart. The image smoke test checks
    on the CPU that its decode options bind to the installed `WhisperModel.transcribe`, its
    convolution runs and the runtime versions read, so an API change fails CI, not every pod.
  - While a job's engine step runs, a daemon thread in the engine process (`engine/sampler.py`)
    reads NVML's device-wide memory in use at the step's start, every 0.5 s and at its end
    (device-wide includes CTranslate2's allocations, which torch's counters miss; a reading only
    after the step would miss the in-batch peak). It is stopped and joined when the step ends,
    also on an exception; a failed reading only stops the sampling. The step's peak travels back
    in the job's phase times (`PhaseTimes.peak_memory_mib`) into the `engine phases:` line, with
    the job's mode and audio duration. A job whose engine step fails reports no peak.
  - At the start the run logs the allowlisted pod variables (`pipeline/pod.py`,
    `LOGGED_ENVIRONMENT`: `RUNPOD_POD_ID`, `RUNPOD_DC_ID`, `RUNPOD_POD_HOSTNAME`,
    `RUNPOD_GPU_COUNT`, `RUNPOD_CPU_COUNT`, `CUDA_VERSION`; Runpod documents no variable for the
    GPU type). The environment is never logged as a whole (it holds `RUNPOD_API_KEY` and the R2
    secrets).
  - The timeline (`pipeline/pricing.py` `Timeline`), each point logged as `timeline:` when
    reached, in seconds from the entry's start: the entry's start (the worker's parent, started
    with the container; its age at the worker's start comes from `/proc`: uptime minus its start
    time), the engine ready (first start only), the first transcribed job's start, the last
    job's end and the worker's end. When `/proc` cannot tell the entry's age, the times count
    from the worker's start. The image pull happens before the container starts and is only in
    the Runpod system log (the desktop's pod times cover it).
  - The run ends with one grep-able line (`pipeline/pricing.py`; logfmt: a value with a space or
    quote is quoted, an unknown one is `unknown`; nothing in it fails the run):
    `pricing summary: run_id pod_id gpu cc vram_total_mib driver driver_cuda torch_cuda dc
    self_test_s jobs engine_jobs audio_s busy_s pace gpu_share wait_s timeline_from
    worker_start_s engine_ready_s first_job_s last_job_end_s end_s gpu_mem_peak_mib_normal
    gpu_mem_peak_mib_careful`, then per mode (`normal`, `careful`) `<mode>_jobs`,
    `<mode>_audio_s`, `<mode>_busy_s`, `<mode>_pace` (each as `key=value`). `jobs` counts the
    jobs taken from the prefetcher, `engine_jobs` and `<mode>_jobs` those whose engine step
    returned; `busy_s` is their engine time (the phase
    sums aligner + load + asr + align) and `audio_s` their audio; `pace` is `audio_s / busy_s`
    (times real time); `gpu_share` is (asr + align) over all phase sums (wait, build and upload
    included). The desktop logs its own `pricing summary:` line with the same `run_id` (price,
    pod times), so a grep joins the two.
- Configuration (environment; values are never logged, and a validation error names only the
  field): `TRANSCRIBE_RUN_ID` (ULID from the desktop app; generated when missing),
  `R2_ENDPOINT_URL`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and optional
  `TRANSCRIBE_BACKUP_DIR` (default `/workspace/backups`), `TRANSCRIBE_WORK_DIR` (default
  `/tmp/transcribe-worker`: audio cache, decoded audio, log), `TRANSCRIBE_AUDIO_CACHE_GB`
  (default 20), `TRANSCRIBE_ENGINE` (`whisperx`, or `fake` for the image smoke test),
  plus the entry's `RUNPOD_POD_ID`, `MAX_RUNTIME_S` (the status deadline),
  `RUNPOD_API_KEY` and `RUNPOD_API_BASE_URL` (the owner's cancel).
- Secrets in a GPU diagnostic (`engine/sanitize.py` `sanitized`, used in the engine process and
  by the run): the text is bounded to 2000 characters, URL query strings are dropped, URL user
  information (`user:password@`), Authorization, bearer and key-like values (`key=`,
  `"secret": ...`, `X-Api-Key: ...`) are replaced with `[redacted]`, and so is every value of
  `WorkerConfig.redacted_values` (the R2 credentials and `RUNPOD_API_KEY`, those of at least 8
  characters; `SecretStr`, in no repr or dump). The diagnostic's runtime versions are
  sanitized too, also those the parent adds for a start that sent no report. The engine process gets them as arguments of its spawned `serve`, never in argv or
  its environment.

### 5.4 Credentials in the pod

One R2 API token scoped to the single bucket (R2 cannot scope by prefix), shared by the
desktop and the pod (A18). `setup_cloud` creates or updates the Runpod secrets from the R2
credentials in the desktop keyring, then the template that references them (§3.7); rotating
the token means re-running `setup_cloud`. The image and the pod-create request never contain
credentials.

## 6. Cross-cutting

- Typing: mypy strict with the pydantic plugin; Pydantic v2 models are frozen where possible.
- Errors: domain exceptions per module; frontends map them to error responses
  (`{"error": {"code": ..., "message": ..., "details": ...}}`), never stack traces.
- Logging: stdlib `logging`; JSON lines in the worker (uploaded per run), a human-readable
  rotating file in the user log dir in the desktop app (§3.8). Secrets are never logged; the worker
  never logs its environment (it contains `RUNPOD_API_KEY` and the R2 secrets).
- R2 client: boto3 with `request_checksum_calculation="when_required"` and
  `response_checksum_validation="when_required"` (botocore ≥ 1.36 default checksums are not
  reliably supported by R2), region `auto`, multipart ≥ 64 MiB parts; 6 attempts per request
  (botocore `standard` mode, `total_max_attempts=6` in both the worker and
  the desktop), 10 s connect and 30 s read timeouts. The worker and the desktop each
  have their own adapter (apps share only contracts) with the same settings.
  - Desktop (`storage/`): `ObjectStore` protocol with `check_access`, `head`, `list_objects`,
    `read`, `write`, `write_new` (`If-None-Match: *`), `copy` (server side; multipart copy
    from 64 MiB), `delete` (missing = success), `abort_uploads` (every unfinished multipart
    upload under a prefix) and `upload_file`. The client factory is injected with the
    client's limits; each client gets its own boto3 session (the default session is not
    thread-safe), built inside the error translation, so a broken AWS profile is an `r2_*`
    error too.
  - Clients are reused (A27): `Ports.r2_clients` is an `R2ClientCache`
    (`storage/client_cache.py`) around the factory, which keeps one client per thread, R2
    credentials (endpoint, bucket, key pair) and limits for the app's lifetime. Changed
    settings are a new key, so they get a new client; the clients of replaced settings (a
    rotated key) stay until the bound drops them. boto3 clients are thread-safe (s3transfer's
    worker threads share their owner's client), so the thread in the key is a conservative
    choice, not a safety requirement: each request thread gets its own connection pool. A dict
    keyed by `threading.get_ident()` (not `threading.local`) holds them under a lock, so the
    cache is bounded, closable from the closing thread and resettable: at most
    `R2_CLIENTS_KEPT` (32) clients, the least recently used dropped first, without closing it
    (a running request may still hold it; a long call's thread then builds a new one on its
    next call). The Qt pools end idle threads and start new ones, so the bound is what drops
    the clients of ended threads; a new thread that gets an ended thread's id takes over its
    clients. A client is built outside the lock (only its own thread builds for its key); a
    failed build keeps nothing, a build that overlapped `close` is not kept, and a failed
    request keeps its client (the same settings would fail the same way). `check_credentials`
    with R2 credentials in the request (typed, not saved) builds a client of its own and
    closes it after the check, so unsaved secrets never reach the cache. `Backend.close`
    closes the kept clients (every one, even if one fails) and the local state when a frontend
    ends: the GUI after its request threads ended, the CLI after its command. Tests get a
    fresh cache per `seeded_ports`, and `close` resets one.
  - A HEAD response has no body, so `head` returns None for a missing bucket as for a missing
    object; `check_access` or `read` tells them apart, and `copy` (whose managed transfer
    starts with a HEAD) lists the bucket on that error path to report `r2_bucket_not_found`.
  - Retries after a lost response make two outcomes ambiguous: `write_new` returns False
    when its own retried PUT gets 412, and a retried `CompleteMultipartUpload` can fail with
    `NoSuchUpload` although the object was written. Callers verify with `head` (size) or by
    comparing the stored content.
  - `upload_file`: below 64 MiB one PUT, else a multipart upload (refused before it starts
    with `r2_object_too_large` beyond 10 000 parts, 625 GiB) whose parts are sent one after
    the other, with progress after each part and the cancel token checked before each.
    A cancelled or failed multipart upload (a failing progress callback included) is aborted
    (a failed abort is only logged; the next `run_upload` aborts stale uploads); parts are
    never resumed across requests, an interrupted object is uploaded again from its start.
  - SDK failures become `StorageError` (a `DomainError`, raised `from None`) with a fixed
    message per code and only the operation and the S3 error code or exception type as
    details; the SDK's own texts (URLs, bucket, parameters) are never passed on. The SDK's
    loggers (`boto3`, `botocore`, `s3transfer`, `urllib3`) are held at WARNING: their debug
    records carry request headers with the access key id.

## 7. Testing strategy

Few unit tests; mostly regression and flow tests:

- **Contract tests**: JSON Schema snapshots of the stored objects (manifest, results, run
  status, batch summary) in `packages/contracts/tests/snapshots/`, and of the desktop's
  `Request`/`Response` unions in `apps/desktop/tests/snapshots/`; any change is a visible diff.
- **Desktop flow tests**: a tiny media tree is generated at test time with ffmpeg `lavfi`
  sources (multi-track video, AAC/Opus/AC3/PCM audio, existing sidecar subtitles); S3 is
  `moto`; Runpod is an `httpx` mock. Flows: scan → filter → select → create batch → convert +
  upload (interrupted and resumed) → simulated worker results → every placement strategy →
  cleanup. Each flow runs the same request JSON through the CLI entry point and through the
  backend directly and asserts identical responses (golden files). Golden flows use a fake
  media adapter and normalise temp roots, path separators and the path flavour, so the files
  match on every OS; flows with the real ffmpeg assert structure, since its output differs
  across builds.
  - End-to-end flow (`tests/test_end_to_end.py`, goldens `end_to_end_*`): create, review and
    upload a batch (manifest published), plan and launch the worker (fake Runpod API), refresh
    while a simulated worker (`support/worker_sim.py`) writes its heartbeat, then its results
    (ok, no speech, failed), `_done.json` and log, and its pod ends; download with `mirror`
    (`downloaded`), retry the failed and no-speech jobs (`careful`, audio copied), clean up the
    source's audio, then everything, then the retry batch (two confirmations). Interruptions
    and every placement strategy are covered by the per-request flows (upload, download,
    retry, cleanup), not repeated here. Its steps (`STEPS`), the worker's outcome per job and
    the worker's changes between the refreshes live in `support/end_to_end.py`, shared with the
    GUI flow.
  - GUI end-to-end flow (`tests/test_gui_end_to_end.py`; `support/gui_flow.py`,
    `support/flow_steps.py`, `support/flow_window.py`): a user drives the real window over its
    own leg (`LaunchLegs` with another bucket prefix), whose settings are stored beforehand
    with English before Hungarian (the job's languages follow the user's order and the CLI flow
    sends English first; the store is not a request of the flow). The user tests the accounts,
    checks the cloud setup, scans and ticks the media folder, chooses the languages (the silent video
    in Hungarian only), creates the job (confirmed), continues to review, uploads, starts the
    transcription, lets the poll's manual timer fire three times (the simulated worker changes
    the cloud before the second and the third), downloads with `mirror` into a typed folder,
    retries the ticked transcriptions, opens the start dialog for the retry's plan, and cleans
    up through the cleanup question three times. A recording runner between the window's
    executor and the backend (also the backend's id source) keeps every request that reaches
    the backend, its answer and progress events, the ids drawn on its thread and the clock when
    it started.
    - Matching: walking the requests in start order, a request is the next step's when it has
      the step's action and, like the step's golden answer, asks for a confirmation or not (the
      GUI asks before the cleanup the CLI flow confirms at once). Any other request must change
      nothing: a read-only action (`get_*`, `list_*`, the credential and setup checks, scans,
      previews, plans), an answer `needs_confirmation`, or a cloud check whose typed answer
      reports nothing (a refresh without runs, batches or manifests; a reconcile without
      entries, runs or `attention`); otherwise the test fails naming it.
    - The matched requests (paths normalised to `<root>`) are replayed through the parity
      runner on fresh legs built like the CLI flow's, with the worker's changes before the same
      steps; each response must equal its `end_to_end_*` golden byte for byte, and so must the
      GUI's own outcome of the step (its answer, events and exit code, normalised), so a step
      the GUI got answered differently (an error, say) fails too. The replay's
      backend leg records its draws and clock per step: the GUI's draws since the previous
      step (its `scan_tree` draws the scan id the replayed `create_batch` draws) must be the
      step's draws, and each step must start at the replay's clock; a mismatch names the GUI
      request. The flow must finish within `FLOW_BUDGET_S` (60 s).
  - Parity runner (`apps/desktop/tests/support/parity.py`): each leg gets a fresh temp root and
    a backend from the same seeded factory (fixed clock, seeded ULID randomness); the backend
    leg calls `Backend.execute_json`, the CLI leg calls the CLI's `main(["run", <file>])`
    in-process with the same backend injected. Responses, progress events and exit codes are
    compared step by step after normalisation. A request document may contain `<root>`, which
    each leg replaces with its own root; an optional `prepare` function fills each leg's root
    first (a media tree of empty files with fixed mtimes, `support/trees.py`). One test runs the installed `transcribe-ui` entry
    point as a subprocess.
  - Normalisation touches only `LocalPath` and `PathFlavor` fields (their serializers apply
    rewrite functions passed in the serialization context): the leg's root, as created and as
    resolved (`os.path.realpath`; symlinks, Windows 8.3 short names such as `RUNNER~1`) →
    `<root>`, separators → `/`; the flavour → `<flavor>`. Test trees get fixed mtimes, and the
    clock, time zone and ULID randomness are fixed, so the normalised JSON is byte-identical on
    every OS.
  - Interruption tests (`support/interrupt.py`): a `Tripwire` fires a simulated kill or a
    cancel before or after call number `at` of R2 (`TripStore`) or the media tools
    (`TripMedia`); the test loops `at` = 1, 2, ... until the wire no longer fires, each attempt
    on its own bucket. The longest loops (`run_upload`, `cleanup_cloud`, `create_retry_batch`)
    seed the world every attempt starts from once, as a `support/templates.py` `Template`, and
    copy it (local state folder, bucket objects) per attempt; the attempts share one boto3
    client per connection settings across ports and tests (`support/buckets.py`
    `shared_r2_clients`, behind each ports' own cache; the app keeps one per bucket and thread,
    and each built client loads the S3 service model).
  - The copies share the template's media tree read-only (`RunsWorld.tree_root`); the loops
    assert at the end that its files' names, sizes and mtimes are unchanged.
  - Golden files live in `apps/desktop/tests/golden/` and are compared byte for byte;
    `UPDATE_SNAPSHOTS=1` regenerates them and the schema snapshots. On a rebase conflict in a
    golden or snapshot file, regenerate it; never merge it by hand.
- **Worker flow tests**: fake transcriber behind the engine protocol + `moto` (the WhisperX
  stack is an optional extra, not installed in CI): discovery, language ordering,
  prefetch pipeline, resume after a kill, failure isolation (one failing file, one empty
  file), a repetition loop reported in the result's checks and never re-run (M8.9), a
  `careful` job run careful from the start, the per-job log lines, `_done.json`, and the supervisor always calling terminate (child crash, hang →
  watchdog, normal exit; `KEEP_POD_ALIVE`).
- **Runpod client tests**: a stateful fake Runpod API (`tests/support/runpod_api.py`, served
  through `httpx.MockTransport` on the real host name, so nothing leaves the process) with
  injectable statuses, failed connections, responses lost after the create took effect,
  redirects, list lag, queued pods deploying on a schedule (or at a set moment, such as during a
  cancel), terminated pods that leave the list and read 404 as documented (or, with
  `keep_terminal`, stay listed), terminates that do not take effect, a create answer with
  another `status`, a hook that
  pauses a request (thread races) and no capacity. The parity runner builds a fresh fake per leg (`support/runpod.py`). No
  automated test calls the real Runpod API, not even read-only.
- **Reaper flow tests**: a full pass against a fake Runpod API on 127.0.0.1 (pagination,
  overdue / in-grace / in-time / foreign / malformed names, queued pods, a DELETE that fails
  or does not take effect, dry run, pass budget, the command line).
- **GPU smoke test** (marker `gpu`, only with the architect present): real WhisperX on a
  short Hungarian and English clip on the pod, started from an interactive SSH session (the
  proxied SSH has no SCP/SFTP; `POST /v2/pods/{id}/exec` is the non-interactive alternative).
- **First approved Runpod run** (only with the architect present, one check at a time)
  verifies what the docs leave open: the pod-scoped key may delete its own pod (and, for A3b,
  read its pod and list and cancel queued pods, `research/runpod.md` "Items to test" 12); `queue`
  works on the account together with a Global Volume; `{{ RUNPOD_SECRET_x }}` resolves in the
  pod's env; the CUDA 12.8 image runs on a host whose driver reports CUDA 13.x; proxied
  basic SSH is available; an exiting PID 1 restarts the container.
- Markers (read-only Runpod calls excepted from the architect rule, see `tooling.md`):
  `integration` (real R2/Runpod) and `gpu` (needs the GPU stack); both are deselected
  by default and in CI.
- **GUI**: view-model tests on `SyncExecutor` (no display); pytest-qt tests of the bridge, the
  channels, the shell, closing and the entry point over a gated fake runner
  (`support/gated.py`: records every call, holds chosen actions until released) or a seeded
  backend; a third parity leg, `gui` (`support/gui_parity.py`, legs from `support/parity.py`):
  requests through `QtExecutor` must give the backend leg's response and events in order (and
  the shared goldens). The `app_busy` notice is tested against a second process holding the
  lock (`support/lock_holder.py`). Each area has view-model tests, request goldens
  (`gui_<area>_*`, replayed through the backend and CLI legs) and widget tests in the window.
  The GUI end-to-end flow (`tests/test_gui_end_to_end.py`) drives the real window through
  `QtExecutor` over a leg built like the CLI flow's (the same factory, tree, fake media, moto,
  fake Runpod API and simulated worker, the clock advanced at the same points, the poll on an
  injected manual timer) and compares it with the CLI flow: the CLI flow's steps must come in
  order, nothing else may change anything, their replay must give its goldens, and both flows
  must draw the same ids at the same clock (below). Tests run offscreen (`QT_QPA_PLATFORM`
  defaulted in `conftest.py`); no screenshot comparison.

## 8. CI/CD (summary; details in `tooling.md`)

- `ci.yml` runs on every pull request and push to `main` (no workflow-level path filter, so
  required checks always report). A first job detects which members changed; lint, typecheck
  and test jobs per member run only when needed (the desktop member on Ubuntu and on
  `windows-2025`, the latter as two pytest-split shards); one aggregate `ci-ok` job is the single
  required status check. gitlint checks PR commits.
- `release-desktop.yml` on pushes to `main` that touch the desktop app (not its test-only
  changes, except the tests that run the real ffmpeg), the contracts, the lock file, the root
  configuration or the build, smoke and release scripts; on manual dispatch; and on a pull
  request only when it changes packaging-relevant files (the build inputs besides the app's
  ordinary code: dependencies, the build, smoke and release scripts, `apps/desktop/packaging/`,
  the bundled package data and the code only a release build runs) or has the `release-build`
  label (`tooling.md` "CI/CD").
  PyInstaller builds, two per platform: the GUI (with Qt; a windowed one-file executable on
  Windows, a one-file binary on Linux, and on macOS, per A23, a onedir `Transcribe-UI.app`
  in a compressed disk image, below) and the one-file CLI
  executable (console, without Qt or `transcribe_ui.gui`; it must never import Qt; small and
  fast to start). Legs: Windows x64 (`windows-2025`), macOS arm64 (`macos-15`), macOS x86_64
  (`macos-15-intel`) and Linux x64, built on `ubuntu-24.04` inside the
  `quay.io/pypa/manylinux_2_34_x86_64` container (AlmaLinux 9, glibc 2.34, pinned by digest),
  so the Linux executables run on glibc 2.34 or later. `scripts/build_desktop.py` composes the
  PyInstaller command line (no `.spec` file is kept; the project hooks, entry scripts and the
  runner that leaves `libstdc++` and `libgcc_s` to the host are in `apps/desktop/packaging/`)
  and stamps the version `<base>+<YYYYMMDD>.<HHMMSS>.<short sha>` (commit time in UTC) into
  `transcribe_ui/version.txt`, which `app_version()` prefers to the metadata version (from
  source there is none). A pull request run builds GitHub's temporary merge commit
  (`refs/pull/<n>/merge`), so the date, time and hash in a pull request artifact's version
  name that commit, which is not in the branch's history. Only uv's own CPython builds
  (`UV_PYTHON_PREFERENCE=only-managed`), never a Python found on the runner. On macOS the build
  checks a floor of macOS 14 (`scripts/build_desktop_macos.py`). It is a regression guard, not
  a support claim (architect): it keeps our own binaries (bootloader, libpython, ffmpeg) from
  needing a newer macOS than Qt's wheels declare (14.0). A bundled binary from an
  installed wheel (its resolved source path listed in the wheel's `RECORD`) follows the wheel's
  platform tag (a `macosx` tag above 14.0 fails), since Qt's wheels carry a higher Mach-O
  `minos` than their tag (shiboken6 6.12.0, tagged `macosx_14_0`: 26.0); everything else must
  have a `minos` of at most 14.0 (`otool -arch all -l`, every architecture): the built
  executable in `dist/` (the bootloader, which the package table of contents does not list and
  the one Mach-O whose `minos` macOS enforces at start; never exempted by PyInstaller's own
  wheel), libpython and its extensions, binaries of wheels without a `macosx` tag, later
  ffmpeg. Each
  wheel's tags and highest `minos` are printed. What is tested, as the release notes say: CI
  starts the GUI natively on macOS 15, arm64 and Intel; Qt's wheels declare macOS 14; older
  versions may work but are untested. No CI run starts the executables on macOS 14 (GitHub
  retired the `macos-14` runner image on 2026-11-02; no Intel macOS 14 label exists), and the
  app is not tested on a Mac by hand (A24). Nothing in the app refuses an older macOS by itself:
  the `.app` sets no `LSMinimumSystemVersion`, so macOS enforces only the main executable's own
  `minos` (the PyInstaller bootloader's). The macOS
  GUI (A23) is built `--onedir --windowed` as `Transcribe-UI.app`, ad hoc signed by
  PyInstaller (on both architectures; with `PYINSTALLER_STRICT_BUNDLE_CODESIGN_ERROR=1`, so a
  failed signature fails the build instead of a warning, and
  `PYINSTALLER_VERIFY_BUNDLE_SIGNATURE=1`, so PyInstaller verifies it), with PyInstaller's default icon until M8.3 sets the
  project's (`APP_ICON` in `scripts/build_desktop_app.py`). Its `Info.plist` has
  `CFBundleIdentifier` `io.github.markfazekas.transcribe-ui`, and from the stamped version
  (which must be `<base>+<YYYYMMDD>.<HHMMSS>.<short sha>` with a real date and time, else the
  build stops)
  `CFBundleShortVersionString`, the release segment of its public part, and `CFBundleVersion`,
  the commit date as `YYYY.M.D` (Apple allows three integers, so the time is left out and one
  day's builds share it, deliberately), and `NSHighResolutionCapable`
  (no `LSMinimumSystemVersion`: the entry is fixed before PyInstaller writes the executable, so
  an exact value would need PyInstaller's internals, and macOS enforces the executable's own
  `minos` anyway);
  PyInstaller's command line cannot set them, so the build writes them to a plist file that
  `packaging/pyinstaller_main.py` passes to PyInstaller's `BUNDLE` (before it signs the
  bundle), and the build fails if the written `Info.plist` differs. The floor check covers
  every Mach-O file inside the app (found by its first bytes; links skipped): one that the
  table of contents of `BUNDLE` names (by its bundled name, PyInstaller's `__dot__` folder
  names restored) follows its source's wheel tag or `minos` as above, one it does not name
  follows its own `minos` (so a missed lookup fails the build), and the main executable
  follows its `minos`; a table of contents the check cannot read is a build problem. An ad hoc
  signed app's keychain access follows its code hash, not its identifier, so each new build
  may ask for keychain access again. The app and an `Applications` link are then packed with `hdiutil create`
  into `transcribe-ui-macos-<arch>-gui.dmg` (HFS+, `ULFO`: lzfse, smaller than `UDZO` at its
  default zlib level and faster to open, readable since macOS 10.11; tried three times with a
  600 s limit each, since `hdiutil` sometimes reports "Resource busy" on hosted runners, and
  between two tries a device that try left attached is detached as far as that works: only an
  image new in `hdiutil info` since the try started, so a volume attached earlier, such as a
  downloaded release image with the app running from it, is never touched; each try's duration
  is logged). The build runs in an environment without dev tools, with the app
  installed non-editable. `scripts/smoke_desktop_build.py` then tests both files on their
  own OS on fresh per-user state, with every check under a timeout that kills the process
  tree: the CLI's `--version`, a `list_batches` on a fresh database (the bundled Alembic
  environment), `--help` in Hungarian (Linux through `LANGUAGE`, Windows and macOS through
  the `language` setting), each archive's required and forbidden contents (catalogs, Alembic
  files, the stamp; no Qt in the CLI; Qt's Hungarian texts and the offscreen and native
  platform plugins in the GUI; no host C++ runtime on Linux), the GUI's smoke mode (§3.1,
  which in these frozen builds also runs the bundled ffmpeg and ffprobe from the bundle the
  GUI itself looks in, so every GUI, the macOS `.app` included, proves it finds them)
  offscreen and on the native platform (Linux under Xvfb; on macOS the disk image is
  attached read-only and hidden from Finder, it must hold exactly the app and the
  `Applications` link, the GUI checks run the app's main executable, `gui-bundle` lists the
  app's files by their bundled names, `gui-signature` verifies the app's signature in the
  image with `codesign --verify --all-architectures --deep --strict` (PyInstaller's own
  build-time options), which also shows that packing kept it, and
  the image is detached however the run ends), on Windows `exe-long-paths` (both executables'
  manifests, read with PyInstaller's `read_manifest_from_executable`, declare `longPathAware`
  true, §3.5 "Long paths"), and on Linux the same CLI and
  offscreen checks in an `ubuntu:22.04` container with only the libraries of
  `apps/desktop/packaging/linux-packages.txt`. Both executables bundle ffmpeg and ffprobe
  (§3.4; in the macOS app in its `Contents/Frameworks`, the app's `sys._MEIPASS`, where
  the floor check gives them the `minos` rule): an `ffmpeg` job (one leg per platform; Windows cross-compiled with mingw-w64 on
  Ubuntu, Linux in the same manylinux container) builds them with `scripts/build_ffmpeg.py`
  only when the cache has no entry for the key `ffmpeg-<version>-<platform>-<hash of the build
  scripts and pinned inputs>`, checks the build tree's configure result (GPL, nonfree and every
  external library but zlib off, zlib, the platform's thread library and both programs on) and
  that both programs load only the OS's own libraries (`ldd`, `otool -L`, `objdump -p`), and
  saves them;
  each build leg restores its entry (a miss fails the leg), checks `-buildconf` against the
  platform's configure line and `-L` (LGPL 2.1 or later), runs the desktop tests that use the
  real ffmpeg (with a zlib-compressed Matroska subtitle) with the built programs first on
  `PATH`, and bundles them. Each executable bundles its own third-party notices
  (`transcribe_ui/THIRD_PARTY_NOTICES.txt`), made inside PyInstaller from what its analysis
  collected (so the CLI's list no Qt): every collected file is attributed to the ffmpeg build,
  Microsoft's runtime, a library a Qt wheel vendors (ICU, Mesa's llvmpipe), an installed
  distribution (Qt with the attributions of its own third-party code), the interpreter (with
  the software CPython incorporates) and the libraries python-build-standalone links in, the
  app's own files or (Linux) an OS package of the build container (with its source RPM's vault
  URL), and each entry gives name, version, licence expression and the licence texts;
  PyInstaller's bootloader licence is always included. The build fails on a file or entry
  without a licence, on an unknown built-in or extension module of the interpreter, on a binary
  from outside the build environment, the interpreter, the ffmpeg build and the OS's library
  folders (a tool folder on `PATH`), and on a licence with no alternative free of the GPL and
  AGPL that is not a listed exemption (`tooling.md` "CI/CD"). The GUI leaves out Qt Network
  (the app makes no connection through Qt), so no TLS plugin brings in an OpenSSL of the build
  machine. The Windows executables carry the app icon (Q36);
  the macOS `.app` (M8.4) takes its `.icns`. The smoke test's `cli-probe` (also in the `ubuntu:22.04`
  container) reviews a WAV with only the OS's folders on `PATH`, so it passes only through the
  bundled ffprobe, and the bundle checks require both programs and the notices (in the app too;
  in the GUI only, the window icon). Each leg
  uploads only its two files (`actions/upload-artifact` with `archive: false`, 1 day: the repository is private and the Free plan has
  0.5 GB of Actions storage; names
  `transcribe-ui-<os>-<arch>-<variant>[.exe]`, the macOS GUI
  `transcribe-ui-macos-<arch>-gui.dmg`). Pull requests that change packaging-relevant files (or
  carry the `release-build` label) build and smoke-test the eight files and publish nothing.
  `release-check` (every run that builds, read-only, once every build leg has ended) checks
  that the legs delivered exactly the files of a release: both of Windows and of Linux, and
  both or neither of each macOS platform (a macOS leg may get no runner or fail; architect,
  2026-11-30: "macOS: partial release"; the notes then name the missing platforms),
  downloads the pinned FFmpeg source tarball from the pin's first URL and checks its SHA-256,
  renders the release notes into the job summary and reads what a publication would do. On `main` only (a push or a dispatch),
  `publish` (the `desktop-release` environment, `main` only; the only job with
  `contents: write`) makes the GitHub Release of the commit: tag
  `desktop-<YYYYMMDD>-<HHMMSS>-<short sha>`, title `Transcribe-UI <version>`, the checked files and
  `ffmpeg-<version>.tar.xz` (A25: the LGPL source of the bundled ffmpeg, which every
  executable's notices point to; the notes say why it is there, and the notices themselves stay
  inside the app), notes from `apps/desktop/packaging/release-notes.md` (each file's SHA-256,
  the minimum OS versions, the first start per OS, the Linux system libraries, the known
  limits, the licences with the FFmpeg configure lines). Each release is a normal one, marked
  as the latest (the README links to `/releases/latest/download/<file>` for every system, with
  a note on the macOS rows for a release that lacks them). A re-run converges (`tooling.md`
  "Desktop release"): a
  published release with the expected files, each with GitHub's SHA-256 equal to the one its
  notes state, is left as it is (also when it lacks macOS files a re-run built: a published
  release is never changed, the log warns), drafts with its
  tag (an upload that was killed) are deleted and the release is created again, and anything
  else (a corrupted upload too, whichever run made it) fails without a change.
  Builds are unsigned (macOS users
  confirm the first start once with "Open Anyway" in System Settings, or clear the quarantine
  flag of the CLI; Windows SmartScreen may warn).
- `release-worker.yml` on pull requests and pushes to `main` when worker/contracts code
  changes: build the Docker image and smoke-test it (a full pod run with the fake engine, a fake
  Runpod API and moto S3; then, inside the image, the CUDA libraries load and, with no
  network, the Whisper model, the baked hu/en aligners and the Silero VAD load the way the
  engine loads them). Only on `main` a
  separate job in the `dockerhub` environment (deployment branch policy: `main` only, so no
  other branch gets the token) loads the image from an artifact and pushes it; it never runs
  the image.
- `reaper.yml` every 15 minutes and on manual dispatch (with a dry-run input): runs the
  reaper (§5.2, layer 4) with `RUNPOD_REAPER_API_KEY` from the `runpod-reaper` environment,
  restricted to `main` the same way (the key's scope: Pods read+write only). It installs only the worker package without the `engine`
  extra, never overlaps itself (concurrency group) and times out after 12 minutes. While the
  secret is missing or empty the run only emits a `::warning::` and succeeds, so it does not
  fail every 15 minutes before the key exists; with the key, any failure or a malformed
  `transcribe-ui-*` name fails the run, and GitHub notifies. GitHub disables scheduled
  workflows of a public repository after 60 days without repository activity: the reaper
  then stops silently until it is re-enabled in the Actions tab (layer 5 still applies).
- Nothing is published from a pull request.

## 9. Ideas for later (not planned)

- **Spoken-language detection.** Today the user always chooses the language. Options if it is
  wanted later: the language tags of video soundtracks (free, often missing or wrong; the
  review step already shows them); Whisper detection on the cloud machine (estimated about a
  second per file, from several 30 s speech windows so a music intro does not decide),
  reporting a mismatch with a Retry in another language; a small local model before upload
  (estimated a few seconds per file and about 100 MB larger download).
- **Presigned R2 URLs** in a per-run job object instead of a bucket-scoped key, so the pod
  holds no long-lived R2 credential.

## 10. Delivery plan (milestones)

Each milestone ends in a mergeable, verified state. The PR that completes a milestone (or a
part of one) marks it **(built)**. A milestone that needs more
than a few PRs is planned part by part in `docs/ai/plans/mN.md` before its first PR. The current position and the
next step are in `docs/ai/status.md`.

- **M1** (built): Foundation: repo, uv workspace, lint/type/test tooling, CI, `contracts`
  (§2, §4, §8).
- **M2** (built): Worker: pipeline, subtitles, entry/watchdog self-termination, image with
  smoke test and Docker Hub release (§5).
- **M3** (built): Cloud safety net: the external reaper (§5.2 layer 4, §8).
- **M4**: First approved Runpod run, worker only, with the architect present: the checks of
  §7 "First approved Runpod run" (whether the pod-scoped key deletes its own pod decides if a
  separate pods-only key is passed, §5.2, and whether it may cancel the run's queued pods
  decides if the worker's own cancel of A3b works; PID 1 restart behaviour; these include items 1-4 of
  `research/runpod.md` "Items to test with a real key"). Deferred until everything else works
  (architect); it still needs the architect present and their go. The architect's runs from
  the desktop app (requirements "Careful mode and the worker log" and "Layout, tables and the
  cloud run's clock") ran the worker on Runpod, but these checks are not recorded as verified.
- **M5** (built; planned in `plans/m5.md`): Desktop backend: façade,
  discovery and selection, batches, conversion and resumable R2 upload, credentials, worker
  launch and monitoring, download and placement, retry and cloud cleanup (§3.1-3.7).
- **M6** (built; planned in `plans/m6.md`): Desktop frontends: GUI and CLI over the same requests
  (§3.1), and several installations on one bucket (§3.9).
- **M7**: End-to-end run from the desktop app, with the architect present.
- **M8** (planned in `plans/m8.md`): Desktop release: `release-desktop.yml` builds the GUI and
  the CLI for each of the four platforms, eight files (§8: one-file executables, the macOS GUI
  an `.app` in a `.dmg` per A23; built and smoke-tested since M8.1 **(built)**, published as a
  GitHub release marked as the latest, with the FFmpeg source, on every relevant push to
  `main` since M8.5 **(built)**), each bundling the static LGPL ffmpeg and ffprobe (M8.2
  **(built)**) and its third-party notices, with the app icon (M8.3 **(built)**); both builds
  are smoke-tested (CLI `--version`, GUI offscreen start and quit, and on Linux the CLI's
  `--help` with `LANGUAGE=hu` showing an app help text in Hungarian) and bundle the `.mo`
  catalogs (§3.1 "Language of the texts"), the macOS GUI shaped per A23 (M8.4 **(built)**). M8
  is marked **(built)** only after its parts are (M8.14 and M8.15 once the architect has
  confirmed their navigation) and after the architect's Windows acceptance (A24) of its files.
- **M8.7** (part of M8, `plans/m8.md`; **(built)**): appearance from the architect's Windows
  trial: the accent colour on primary buttons and the selected navigation item, accent-tinted
  backgrounds, the `appearance` setting applied live (§3.1 "GUI", "Appearance").
- **M8.10** (part of M8, `plans/m8.md`; **(built)**): the backup volume's delete
  (`delete_backup_volume`), watch-only mode for a read-only Runpod key, and one keyring entry
  per credential (§3.6, §3.7).
- **M8.8** (part of M8, `plans/m8.md`; **(built)**): GUI polish from the architect's first
  app-flow test on Windows: one table set-up for every table (main column stretched, no empty
  trailing section, rows fitted where a table is not the page's content, middle-elided paths
  with tooltips, per-pixel scrolling), progress bars that keep their space, a start dialog whose
  size hints agree, the run's elapsed time and cost counted each second, Download subtitles...
  as the Cloud page's next step after a final run, a final run without live values, and a set-up
  wizard whose wrapped lines are never squeezed (§3.1 "Tables", "Cloud", "Settings").
- **M8.12** (part of M8, `plans/m8.md`; **(built)**): the open job indented below Jobs in the
  navigation and the step header at the window's bottom across its full width, from the
  architect's Windows trial (§3.1 "GUI", "Shell" and "Step header").
- **M8.13** (part of M8, `plans/m8.md`; **(built)**): an editable job name, by default the
  scan folder's name after the creation date (§3.3 "Names", §3.1 "Jobs").
- **M8.14** (part of M8, `plans/m8.md`): the job's five steps (Check, and Extract audio and
  upload, apart), their single job flow, the navigation's unfinished jobs and steps, one primary
  on the right of every step page, the upload's per-file phases, the last folder, dialogs sized
  to their content and the remaining time's estimate (§3.1 "Job flow", §3.3).
- **M8.15** (part of M8, `plans/m8.md`): the Cloud page's sections below Cloud,
  the download as step 5's page, one progress per view, editing the selection until the upload,
  Create job going on to the check, Delete and the maintenance where they belong, display names
  everywhere and the cost range (§3.1 "Job flow", "Cloud", "Download"; §3.3).
- **M8.6** (part of M8, `plans/m8.md`; **(built)**): README for users (with `docs/cli.md`) and
  screenshots from a script that renders the GUI offscreen (`scripts/screenshots.py`,
  `tooling.md` "User docs and screenshots").
- **M8.9** (part of M8, `plans/m8.md`; **(built)**): careful mode only by the user's choice: the worker
  reports repeats instead of re-running (contracts 1.2), the job page advises a careful retry
  from them, New job starts chosen files carefully; a clearer worker log (§3.3, §5.3). The
  architect's next Runpod run verifies its worker image.
- **M8.11** (part of M8, `plans/m8.md`; **(built)**): worker pod start-up: the image is
  published with zstd layers and without the duplicate Hungarian alignment weights (§5.1).
  The architect's next Runpod run verifies it.
- **M9** (deferred, not to be built now, architect 2026-11-30; planned in
  `plans/s3-compat.md`; requirements "Architecture and code quality", S3 compatibility):
  storage on S3-compatible services beyond Cloudflare R2 (B2, AWS S3 and others), with R2 kept
  as the default. Today only R2 is built and tested: both sides sign with the region `auto`,
  and the worker's result marker needs `If-None-Match: *`. Comes before MCP. Open questions
  A30-A34, deferred.
- **Several GPU types on Secure Cloud** (planned in `plans/secure-gpus.md`; decided by the
  architect's answers to A35 and A37, requirements "Cloud GPU types and Community Cloud"): seven
  candidate GPU types on Secure Cloud (RTX A4500, RTX A5000, RTX A4000, RTX 4000 Ada, RTX 3090,
  RTX PRO 4500 Blackwell, RTX 4090; speed factors from `docs/gpus.md`), all selectable at once,
  chosen with checkboxes in the start dialog (cheapest per 100 h of audio first and always
  checked), a confirmation when a checked GPU costs more than 30% above the cheapest per 100 h,
  one create per checked candidate and then a queued create on each, the first pod whose GPU
  passes its self-test claiming the run, per-GPU estimates, and a pricing log in the worker
  and the desktop (first). Parts A1 (worker pricing log), A2 (desktop pricing log), A3 (the
  candidates, the launch sequence and the cost question, backend and CLI) and A3b (queue on
  every checked GPU, the claim after the self-test, the failed pods' reports and the GPU
  report; worker, backend and CLI) are built; A4 GUI **(built)**: the start dialog's GPU
  section and cost question, the wait in whole hours, the run panel's GPU lines and the GPU
  report button (§3.1 "Cloud"). A5 (the measured pace per GPU) follows each GPU's first run.
- **GPUs from the catalog** (future, after the above; `plans/secure-gpus.md` §11): every Secure
  GPU type read from Runpod's catalog and listed in the start dialog with its availability,
  instead of the seven fixed candidates.
- **Community Cloud support** (deferred, not built: Secure Cloud only, A38; planned in
  `plans/community-cloud.md`): Community candidates after the Secure ones, without the backup
  volume and the queue, as an opt-in setting; it first needs a pod without a long-lived
  bucket-wide R2 key.
- **Out of scope**: MCP (only on the architect's explicit request; after M9); the requests
  would be reused.
