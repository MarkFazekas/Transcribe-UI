# Requirements (human input)

Source: the architect's initial brief and the later answers of the architect and of product
(2026-11-26), translated to English. This file records what was asked and decided by humans,
not how it is implemented. Implementation lives in `docs/ai/`. Where a proposal was accepted
as proposed ("default"), the accepted proposal is written out and marked *(accepted proposal)*.

Reference project: https://github.com/MarkFazekas/STTCLI (its Runpod instructions were used
several times and worked).

Terms: a **job** is one run of transcriptions that the user starts (internally a batch); the
**cloud machine** is the rented GPU computer (Runpod pod) that does the transcription.

## System overview

Two parts:

1. **Deployed app (worker)**: a Runpod image, pushed to public Docker Hub, that downloads the
   audio batches waiting for transcription, plus their relevant metadata, from an
   S3-compatible API (Cloudflare R2).
2. **UI app (desktop)**: a Python UI/CLI using FFmpeg that recursively discovers video and
   audio files in a chosen folder, lists them and lets the user select which ones to
   transcribe.

## Main window

- Main window layout *(Q33, architect: "A+C")*. The options were shown as mockups:
  - A: a left-side navigation with four pages (New job, Jobs, Cloud, Settings) and an
    always-visible cloud status bar at the bottom.
  - B: top tabs.
  - C: a step-by-step wizard (1 Files → 2 Upload → 3 Transcription → 4 Download) with Back and
    next buttons.
- During the conversion to audio, another file selection can be started (architect, with the
  Q33 answer).
- From the architect's Windows trial *(architect, 2026-11-29)*:
  - "In the menu, the batch-specific part should be indented."
  - "The stepper state / step should be visible at the bottom, filling the full width."
- App icon *(Q36, accepted default)*: a simple icon made for the app: a speech bubble with two
  short text lines (standing for subtitles), in one strong colour on a transparent background,
  readable from 16×16 pixels up. It is kept in the repository as a source image, so a designed
  icon can replace it later without other changes. It is shown on the program file in Windows
  Explorer, in the macOS Dock and Applications folder, and in the window's title bar and task
  bar on every system.

## UI app: file selection

- Audio/video files and the transcription language(s) are selectable.
- Listed files: all common video and audio file types (MP4, MKV, MOV, AVI, WebM, MP3, M4A,
  WAV, FLAC, OGG, Opus and similar); the list can be adjusted later in the settings
  *(accepted proposal)*.
- Hidden and system folders are not listed (a setting can include them); folder
  shortcuts/links are not followed, so the same file never appears twice *(accepted proposal)*.
- Languages: a global app-level setting lists every language the transcription supports, each
  with an on/off switch. Hungarian and English are on by default. Enabled languages appear in
  the language choosers and filters ("if someone turns on DE, it appears in the language
  chooser too, obviously").
- Spoken language: the user chooses it. No automatic detection for now: no small model on the
  user's computer and no guess on the cloud machine. Automatic detection is kept as an idea
  for later.
- If a file already has a subtitle, show it. Recognised subtitle files: the same name as the
  video, with or without a language in the name (`movie.srt`, `movie.hu.srt`,
  `movie.hun.srt`, `movie.hungarian.srt`, `movie.en.forced.srt`; also `.vtt`, `.ass`, `.ssa`).
  A file without a language, like `movie.srt`, counts as "subtitle in an unknown language": it
  matches "has any subtitle" but not "has Hungarian" *(accepted proposal)*.
- The "has subtitle" filter in the main view counts only separate subtitle files; subtitles
  inside video files are handled in the review step.
- Search/filter for files that already have a subtitle in some language, so the user can, for
  example, select those and request an English subtitle for them as well.
- The folder structure is shown as a tree and selection works on the tree: opening `D:\` and
  selecting `D:\A\C` selects every audio/video file in `C` and all its subfolders.
- When a filter is active, folder selection only selects matching files. Filters include:
  - subtitle: pick any set of the enabled languages and a rule: "has all of them", "has any of
    them", or "is missing at least one of them" (covers "Hungarian subtitle but no English
    one") *(accepted proposal)*
  - audio file, video file
  - file name starts with / ends with / contains / regex
- A file can be transcribed again into a language it already has a subtitle for, but the app
  warns before the job is created. When a whole folder is selected while the filter "is
  missing <language>" is on, such files are not selected *(accepted proposal)*.

## UI app: review step

After the file selection there is a clarifying step. Both parts have the same language and
folder filters as the main view, so choices can be made per folder (one language for one
folder, another for another folder).

1. Files that carry a subtitle inside the file are listed; per file the user chooses:
   transcribe, or just extract the existing subtitle. Picture-based subtitles (DVD/Blu-ray)
   cannot be extracted as text, so for those only transcription is offered.
2. Files with more than one soundtrack are listed in one summary view with each track's
   language; the user picks the track per file.

## UI app: conversion and upload

- A video file is converted to audio in a temporary folder, losslessly where possible, using
  stream copy (as the reference repo did).
- Each file's original absolute path is stored in the batch metadata.
- Absolute paths in the shared manifest *(A22, architect)*: "Keep it."
- Each file gets a unique ULID; it is stored in object storage under that name.

## Batches

- Batch ID is not a ULID; for example `batch_YYYYMMDD_HHmmSS`. It is also the S3 "folder"
  (prefix) name.
- Batch metadata files are uploaded to a `batch_metadata` folder.
- Batch data is stored locally in the OS-appropriate user folder.
- One batch per selection, even with several languages: each file lists its target languages
  and its audio is uploaded once. The worker processes the jobs language by language (all `en`
  jobs, then all `hu` jobs, …), because switching the language reloads a per-language
  component, so en, en, hu is faster than en, hu, en.
- Batch phases:
  1. Local composition: files are being selected.
  2. Converting and uploading: files are converted to audio one by one and uploaded
     immediately.
  3. Upload complete: the batch is ready for transcription.
  4. Transcription complete: subtitles are ready to download.
  5. Subtitles downloaded: they can be deleted from storage.
  6. Manual confirmation of deleting the subtitles and the input audio files.
- Every step must be interruptible and resumable, both during and between steps.
- Closing the app while work is in progress *(Q30, accepted default)*: if a step is running
  (converting and uploading, downloading subtitles, cleaning up the cloud), the app asks "Stop
  and close? The work continues from where it stopped the next time you start it." On yes, it
  stops the step cleanly (this can take a few seconds; a "Quit now" button ends at once, still
  without losing finished work). If a cloud machine is waiting or working, the close question
  also says that the machine keeps working without the app, stops itself when the work is done
  or at its time limit, and that the app shows its results the next time it starts. Closing
  never cancels the cloud machine; cancelling is a separate button on the Cloud page.
- Steps the app starts on its own *(Q31, accepted default)*: the app starts none of these on
  its own: the upload after the review step, the start of transcription after an upload, the
  download after transcription, and continuing an interrupted upload or download when the app
  starts again. Each is one button (Upload at the end of the review step, Start transcription
  on the Cloud page, Download on the job page, Resume on an interrupted job). The app only
  checks the cloud machines at start-up and follows a running one, and it shows clearly which
  jobs are interrupted or have subtitles ready.
- Job history is kept forever, with an option to hide finished and cleaned-up jobs. History
  only contains file names, paths and statuses (no audio) *(accepted proposal)*.
- A job's (batch's) display name can be edited; by default it is the name of the selected
  parent folder with a `YYYYMMDD_` prefix *(architect, 2026-11-29)*.

## Cloud cleanup

Cleaning up the cloud is available after the download and at any time when the job is opened,
as a maintenance action: "delete audio only" or "delete everything (audio and subtitles)".
Deleting something that is already gone is not an error.

- Abandoning a job before it is uploaded *(Q26, accepted default)*: a job in the review step
  can still be deleted (nothing is in the cloud yet; it disappears from the history). A job
  whose upload has started can be abandoned with the cloud cleanup "delete everything": the
  uploaded audio and unfinished uploads are deleted, and the job stays in the history as
  cleaned up.
- Interrupted cleanup *(architect)*: an interrupted cloud cleanup must be resumable, using a
  deletion marker written first and removed last.

## Subtitle download options

- Next to the original video/audio file.
- Into a chosen folder that mirrors the original tree structure.
- Into one folder without structure.
- Into one folder without structure, keeping selectable folder names joined with underscores.
  The user chooses which folder names are kept; by default the X folders closest to the file
  (`C:\A\B\C\D\e.mkv` keeping 2 folders → `C_D_e.hu.srt`).
- Custom: export a JSON containing each file's name, original folder and the output file and
  folder name; the user fills it in with an LLM and imports it. The import must be validated.

Naming and conflicts:

- Format: SRT only.
- New subtitle name: the video's name plus a two-letter language code, `movie.hu.srt`
  *(accepted proposal)*.
- An existing subtitle file with the same name is listed before the download; skipped by
  default, overwrite selectable. Low effort: this can practically only happen if the file was
  transcribed while the batch was being started.
- Original folder gone *(Q23, accepted default)*: the job remembers where each original file
  was. If by download time the file's folder was moved, renamed or deleted, the download plan
  lists the file with the reason "original folder not found" and skips it; every other subtitle
  is placed. The user can download the skipped ones again with another option (for example into
  a chosen folder).
- Download before the whole job is done *(Q24, accepted default)*: finished subtitles can be
  downloaded at any time, also while the job is waiting or being transcribed. The download plan
  lists the files still without a subtitle as "not finished yet" and skips them. The job counts
  as downloaded once it is fully transcribed and every file has been through a download (placed,
  or skipped as an existing file, a missing folder or an empty result), whether in one download
  or several. The next start of transcription does the missing files. A failed file (no subtitle
  could be made) does not keep the job from counting as downloaded; retry batches handle failed
  jobs.
- Download again *(Q25, accepted default)*: a downloaded job can be downloaded again any number
  of times, with any placement option, as long as its subtitles are still in the cloud (not
  after "delete everything"; subtitles taken from inside the video files are kept on the
  computer and can be placed again even after that). Files already in place are listed as
  existing and skipped unless overwrite is chosen. This is also how the files skipped because
  their original folder is gone are placed later.
- Two subtitles that would get the same name in one folder are shown; by default each gets its
  folder name as prefix: `A_movie.hu.srt`, `B_movie.hu.srt`. No numbering.
- Long paths on Windows *(architect, 2026-11-30)*: "On my Windows machine 'enable very long
  paths' is switched on. On Windows machines where it is not on, there should be a button for
  it."
- Correcting misheard words *(architect, 2026-11-29)*, after "Qi Men" came out as "Chiman" and
  Claude compared steering Whisper (initial prompt, hotwords) with a replacement list applied
  to the subtitles afterwards: "Szerintem postprocessing jobb mint a whispert masszírozni" = "I
  think post-processing is better than massaging Whisper." Then, on a user-editable "wrong →
  right" list applied when the subtitles are placed: "Nem kell, hagyjuk." = "Not needed, let's
  drop it."

## Runpod control

- A UI button starts the Runpod pod via the given API. One button sends every job that has
  finished uploading. The app then shows the state: waiting for a free cloud machine,
  starting, transcribing (which job and file, elapsed time, cost so far), finished, or failed.
  While waiting for a machine, the user can cancel *(accepted proposal)*.
- Stopping the cloud machine *(Q34, accepted default)*: the Cloud page offers "Cancel" while
  waiting for a machine and "Stop" while starting or transcribing, both with a confirmation.
  Stopping keeps every subtitle already finished; the files not done yet wait for the next start
  of transcription.
- Run monitoring (architect): the status should be refreshed from R2 every 5 minutes, and the
  remaining time should be estimated from the files' completion. The estimated time should be a
  countdown, and maybe there should be a progress bar too.
- The app asks at every start how long to wait for a free machine; default 1 hour, at any time
  of day.
- Maximum wait for a machine (A19, architect decision): the wait is 5 min to 24 h, with a 1 h
  default. `MAX_RUNTIME_S` is at most 24 h. The worst case is under 50 h, about 13 USD.
- The start dialog's wait (build af7243d, the "Várakozás szabad felhőgépre legfeljebb" list of
  5 p to 24 ó; architect, 2026-11-30): "Itt a várakozási időnél óraszám egy ilyen felfele lefelé
  nyilas input mező legyen" = "Here, for the waiting time, the number of hours should be an
  input field with up/down arrows like this." *(accepted default)*: a spin box in whole hours,
  1 to 24, step 1, starting at the default wait (1 h); the backend keeps the wait in seconds
  (5 min to 24 h, A19), and the command line still accepts any value within them.
- Before starting, the app shows the total audio length and an estimated cost range and asks
  for confirmation. No separate spending limit in the app; the cloud account's own spending
  limit applies *(accepted proposal)*.
- Cloud jobs this computer does not know *(Q28, architect)*: the cloud machine transcribes
  every job it finds in the cloud storage, including jobs uploaded from another computer or by
  an earlier installation whose local history is gone. The start confirmation lists these jobs
  (job id, number of files, audio length) and includes them in the audio length and cost
  estimate. The user can delete such a job from the cloud from that list, with one
  confirmation, before starting *(proposed default, not objected to)*.
  - Architect, with the answer: "List them, and include them in the time and cost. Mainly
    because there can be a setup where an employee has access only to R2 but not to Runpod. So
    an instance on one machine uploads the things, and another person starts it from another
    instance on another machine. Afterwards the one who started the process downloads it. But
    the Runpod supervisor could also download it, keeping the folder and file name structure."
- Deleting a job's subtitles from the cloud when several computers download them *(Q35,
  architect)*: a machine ID. If the computer that uploaded the job deletes it from the cloud, a
  plain "Are you sure?" confirmation. If another computer deletes it, a stronger warning (not a
  refusal).
- The S3-compatible credentials and the Runpod API key are stored in the OS credential store.
- R2 credentials for the pod (A18, accepted default): there is one bucket-scoped R2 token,
  shared by the desktop and the pod. `setup_cloud` creates or updates the Runpod secrets from
  the R2 credentials in the desktop keyring, then the template that references them. Rotating
  the token means re-running `setup_cloud`.
- Upload finishing during a run *(Q27, accepted default; architect: "let it be the Start
  button")*: the launch scope is the set of batches that are fully uploaded when the user
  presses Start. The maximum runtime, the cost estimate and the pod name deadline are worked out
  from that scope and fixed in the pod request. A batch whose upload finishes after Start, while
  the run is queued, waiting or running, completes its upload and waits ("uploaded, waits for
  the current run"). It is not given to that run, and it becomes ready for the next Start once
  the current run ends.
- Run scope across computers *(A21, architect, choosing option 2: the computer that starts a
  run lists its jobs in the run's JSON, and the cloud machine processes only those)*: "The
  problem is exactly that it holds back the job's 'ready for processing' signal (the manifest)
  and publishes it only after the run. Whatever is not in the run's JSON must not be
  processed."
- Trial run on Runpod (architect): "We'll leave the trial run until everything else works."
- Parallel machines (A29, architect, 2026-11-30; asked whether several Runpod machines can run
  in parallel). Original: "Írjuk fel későbbre, én úgy gondoltam egyébként, hogy egyszerre egy
  gépet indít el a rendszer és 1 batch csak 1 géphez tartozhat. Tehát ha új batchet rakok
  össze akkor új gép indulhatna". Translation: "Let's note it down for later; I had actually
  thought that the system starts one machine at a time and 1 batch can belong to only 1
  machine. So if I put together a new batch, a new machine could start."
  - *(architect, 2026-11-30)* "A több egymás utáni gép indítás lehetőségét a gép választó
    utánra tegyük." = "Let's put the option of starting several machines one after another
    after the machine chooser."

## Deployed app (worker)

- Pod: RTX A5000, 1 GPU, On-Demand pricing, 60 GB container disk, 1 GB Global Volume
  persistent disk.
- "Deploy when available" is needed at start, because RTX A5000 is not always available.
- Written in Python, not bash, with the same quality standards as the UI app.
- Automatic operation is expected: the pod started from the UI transcribes every batch that is
  ready for transcription, saves the output to persistent storage as a backup, uploads the
  output per batch, then stops the pod.
- Engine: output quality comes first, so word-timestamp alignment is kept (WhisperX with
  forced alignment rather than plain faster-whisper).
- Subtitle format *(Q22, accepted default)*: lines hold at most 42 characters for every
  language, including Chinese and Japanese (Hungarian and English are the main languages);
  revisit if Chinese or Japanese subtitles are actually used.
- Model weights are baked into the Docker image so the pod starts faster.
- Pod start-up time (architect, 2026-11-29, translated): "I looked at these back then, I saw
  that a lot of time went into the decompression." "Measure it, and if there is a clear fix
  with a cost reduction, implement it. If there is no clear cost-reducing version, wait for me
  with it." "I don't think putting the model on a local network volume is a good idea... at a
  cold start we are in the same place or slower." "Can the model layer be just a tar, i.e.
  uncompressed?"
- Worker image layers are zstd-compressed *(A26, option 1 accepted; architect, 2026-11-29,
  translated: "let the compression be zstd; we'll look at a full test")*: the architect's next
  full Runpod test decides; if a pod cannot pull the zstd image, the release goes back to gzip.
- Release-worker trigger *(A28, architect, 2026-11-30, translated; Claude had proposed: 1.
  ignore changes under `apps/worker/tests/`; 2. skip publishing when a hash of the image inputs
  matches the last published image; 3. pull request builds unchanged)*: "Let's write it down,
  but let's not do it right now; I think point 1 is enough as the change." (Claude:
  `packages/contracts/tests/` too?) "Good, do these two now." Accepted: release-worker ignores
  changes only under `apps/worker/tests/` and `packages/contracts/tests/`.
- No SSH server in the image: SSH goes through Runpod's own system.
- R2 credentials reach the pod as Runpod secrets.
- Several cloud backup volumes with the app's name *(Q29, accepted default; architect: "This
  is over-engineering an edge case.")*: the app keeps one backup volume on Runpod for the cloud
  machine's result backups. If Runpod holds two or more with the app's name, the app never
  deletes one itself and refuses to start a cloud machine until only one is left. The cloud
  setup and the start show an error listing the volumes' ids; the user deletes the unwanted
  volume in the Runpod console (Storage page) and runs the setup again.
- Docker Hub repository: `markfazekasgh/transcribe-ui-worker` (public). CI pushes with a
  token kept in a GitHub environment that only the `main` branch can use.
- In the first test period the pod is not stopped automatically; the architect will SSH in.
  The time limit in test mode is 2 hours.
- Base images suggested by the Runpod UI (evaluated in `docs/ai/architecture.md`):
  `runpod/pytorch:2.1.0-cu1281-torch280-ubuntu2404`, `…-cu1290-…`, `…-cu1300-…`,
  `…-cu1320-…`.

### Failure handling

- A file that cannot be transcribed, or has empty output, must not block the process. The app
  marks these files in the job view with the reason ("no speech found" or "failed: …") and a
  Retry button; it does not put empty subtitle files next to the videos unless the user asks
  for it *(accepted proposal)*.
- Retry starts a new job with only the selected marked files and the same language; the audio
  already in the cloud is reused, and the retry uses a slower, more careful transcription
  setting *(accepted proposal)*.
- The Runpod pod must never be left running, not even after a major failure. A scheduled
  external job (GitHub Actions, pods-only key) terminates forgotten pods.
- Architect decision (2026-11-27): the reaper's public GitHub Actions log may keep showing pod
  ids, run ids and deadlines (taken from pod names) and action times. Reason: low risk, since
  nothing can be done with a pod id without the key, and the key is masked.
- A failed transcription or an interrupted batch must not harm the successful transcriptions.
- Batch handling should be smarter than "download all audio files, then upload everything".

### Careful mode and the worker log

After the first long run (run `01M8JAJHZPJ0EQJKZT9C1CCH30`, 2026-11-29) *(architect)*:

- "No automatic careful re-run inside the worker. The UI should show, if it may be advisable,
  at the end of the first round as a summary, that e.g. 'blah blah' repeats 8x, with analysis
  at larger thresholds. And in the UI's job selector there should be an option to start files
  in careful mode from the start. (Starting in careful mode from the start makes sense,
  right?)"
- On the pod log line "No language specified": "What does 'no language specified' mean? I gave
  English."
- Answers to the open points of the implementation (2026-11-29): a careful job counts three
  times in the plan's estimate ("3x (Recommended)" chosen); after a careful retry of a file
  whose subtitle was already placed, an explaining note asks to download with overwriting, with
  no automatic overwrite (accepted).
- On testing worker changes before the merge: "We didn't test it separately before either, did
  we? So far we just put it on main and tried it once, didn't we?"

## Architecture and code quality

- Project language: English (code, docs, commits, PR texts, product questions).
- Language of the app's texts *(Q32, architect)*: "What is Django's language file? .po? Let
  there be a Hungarian and an English .po file, and the OS language. If the OS language is
  Hungarian, the app is Hungarian; the default is English." And: "It should be possible to
  change the language in Settings."
- Very high code quality standard.
  Quality and the end-user experience are the first and main principle
  (`working-agreements.md`).
- Business logic is separated from the UI. The backend logic must be usable from the CLI and
  the UI. Frontend and backend live in one app; the boundary is internal and validated with
  Pydantic.
- CLI input is a Pydantic-validated JSON file (the surface is too complex for flags). The UI
  talks to the backend with the same Pydantic models.
- The system must be ready for a FastMCP input mode later (not built now).
- The backend must return the same answer for the same Pydantic JSON input, regardless of
  whether it came from the UI, CLI or (later) FastMCP. This must be testable.
- MCP is out of scope *(architect, 2026-11-28)*: "Write MCP down separately as out of scope:
  only if I explicitly say so."
- S3 compatibility *(architect, 2026-11-29)*: "By the way, the thing is compatible with S3 too,
  right?" Then: "Let's write S3 compatibility down before the MCP server."
- S3 compatibility design *(architect, 2026-11-30)*. Original: "Oké, akkor BackBlaze B2
  kompatibilitás S3 általános kompatibilitás?" Translation: "OK, then Backblaze B2
  compatibility, general S3 compatibility?" Then, original: "S3 általános kompatibilitás legyen
  letervezve." Translation: "General S3 compatibility should be designed."
- Deferred *(architect, 2026-11-30, on A29-A34)*: "A29-34: Most nem foglalkozunk vele, S3-at
  se csináljuk meg." = "A29–34: we are not dealing with them now; we don't build S3 either."
- Tests for both the backend and the deployed app: few unit tests, mostly regression and flow
  tests.
- Managed with uv, as one workspace (`packages/contracts`, `apps/desktop`, `apps/worker`);
  Python 3.13 everywhere.
- Desktop stack *(accepted proposal)*: PySide6, PyInstaller one-file, static LGPL ffmpeg
  bundled, unsigned builds for four platforms.
- Platform focus *(architect, 2026-11-28)*: "macOS is not a focus platform. Windows is the
  focus platform. It is fine if it works on macOS, but we should not spend a huge amount of
  time on it."
- Release assets beyond the executables *(A25, architect, 2026-11-28)*. The question was whether
  each release may also carry the FFmpeg source tarball (the LGPL corresponding source) and a
  THIRD_PARTY_NOTICES.txt per executable. The answer: "Put in a tarball, with a note on why it
  is there."
- Two executables per platform *(A20, architect decision)*: a GUI executable (windowed, GUI
  subsystem, contains Qt, opens the GUI) and a CLI executable (console, without Qt; serves `run`,
  `schema`, `--version` and `credentials`). The release has eight files, two per platform.
- Shape of the macOS GUI file *(A23, architect: "default", accepting the proposed option 2)*:
  the GUI is a normal `Transcribe-UI.app` (onedir: starts faster, has its name and icon in the
  Dock) inside one `.dmg` per architecture: the user opens the image and drags the app to
  Applications, no Terminal; the first start of the unsigned app still needs "Open Anyway" in
  System Settings once. Still eight files, but the two macOS GUI files are disk images, not
  executables. The macOS CLI stays a bare binary (it is used from Terminal anyway). Windows and
  Linux are unchanged. The answer is recorded next to the working-agreements rule on uploaded
  files as its exception.
- Reuse of boto3 S3 clients *(A27, architect: "default")*: one client per bucket per thread,
  kept for the app's lifetime, built in a separate PR after the test-speed work.
- macOS minimum version *(architect, 2026-11-28)*: "It might work even below the macOS 14
  minimum, no? Put a note saying what we tested it on, and do not restrict it needlessly."
- Manual acceptance of the release builds *(A24, architect)*: "I'll click through it on Windows.
  The Linux VM is not installed, so it should say it is untested."
- Order of M8.5 *(architect, 2026-11-28)*: "Does M8.5, with the FFmpeg tarball, add anything
  functionally? If not, it comes after the test."
- Order of M8.5 and M8.6 *(architect, 2026-11-28)*: "OK, let M8.5 and M8.6 be brought
  forward, before the test."
- Local state: SQLite with SQLAlchemy and Alembic.
- Code layout, Django-like: constants per folder / app / sub-app in a `constants.py`, each with
  a roughly one-line explanation of its purpose, not with an underscore at the top of other
  files; `models.py` for the SQL models, `classes.py` for the Pydantic models, a separate
  `migrations` folder for migrations.
- Lint setup taken from
  https://github.com/MarkFazekas/ApplicantFilterSystemO/tree/main/manager_backend : flake8 +
  ruff + mypy. Ruff does not cover every flake8 plugin, so the full `.flake8` and ruff configs
  are carried over, adapted to this project.
- Conventional commits.
- On push to the main branch, build executables for Windows, macOS and Ubuntu, and create a
  GitHub Release with them.
- Release name and pre-release *(architect, 2026-11-30)*: "Oké, a release neve tartalmazza az
  órát percet és a következő release ne pre release legyen" (translated: "OK, the release name
  should contain the hour and minute, and the next release should not be a pre-release").
- Partial release without macOS *(architect, 2026-11-30)*: "macOS: partial release." (The
  question: the `build (macos-arm64)` leg on `macos-15` repeatedly ended cancelled after 15
  minutes without a runner, and since every build leg was required, no desktop release was
  published.)
- A Claude hook runs a code review in a sub-agent before the session returns with code or any
  other change.

## Appearance

After trying the build of `main` on Windows *(architect, 2026-11-28)*:

- "Can we add some theme selector or colours to the app?" Then: "Actually, for the light theme
  I would like some colour instead of grey, for example light blue or some 'colour'."
- On the options shown (`docs/ai/plans/m8.md`, M8.7): "Does B contain A?" and "Maybe
  the icon + A will be enough."
- Later: "Look at option B too." and "The grey background may not be so good."
- Looking at the job page of the build 0.1.0+20261128.f58c463, where "Edit selection",
  "Continue to review" and "Delete" look the same *(2026-11-29)*: "It could be clearer which one
  is the next-step button. Its face could be a different colour, not such a strong turquoise,
  but at least a secondary style."
- "In Settings, on General, can we move the language selector to the bottom?" Asked which
  selector was meant: "You understand it right."
- "In option B, how much hassle is it to turn off the background tint?" To the proposal "B as
  the default, with a 'Tinted background' checkbox in Settings → Appearance, also as an
  `update_settings` field in the CLI": "Let it be so."

## Layout, tables and the cloud run's clock

From the first app-flow test on Windows, build 0.1.0+20261128.f58c463 *(architect,
2026-11-29)*:

- Check and upload page: "On the upload view the screen jumped because of the progress
  indicator. The green bar appeared, so the text moved up, then it disappeared, so the text
  moved down."
- Cloud page (Transcription in the cloud, Other computers' batches, Cloud computers): "Here
  there are two huge empty tables because of which you have to scroll. If they are empty, you
  should not have to scroll. And the header does not even reach the full width. And here too
  you cannot see which one is the next-step button."
- The "Start transcription" dialog (its table: Batch, From, Files, Transcriptions, Audio): "The
  top of the table is bold because I clicked into it. However, there is an empty column and the
  table does not fill the width if the frame is bigger."
- The batch page (the file table with the long "Path" column): "On this screen the horizontal
  scrollbar stutters."
- Cloud page, "Transcription in the cloud", during a run (Elapsed 35 min 3 s, last check
  01:51:59): "Here the elapsed time counter does not move."
- Cloud page after the user stopped a run (state "Stopped", result "Stopped by the user", 25 of
  32 done): "Here, after this, there should be a download step. Not going back to the job
  screen."
- On these and the other findings of the test run: "When the run has finished, solve what we
  discussed."

From the test of build 0.1.0+20261130.153405.af7243d on Windows *(architect, 2026-11-30)*:

- F50, the job's step "4. Átírás" (the file table scrolls inside while the page has a scroll
  bar of its own, with the transfers strip and the step bar below): "Majd ezt írjuk fel, hogy
  oda indokolatlan a görgetős rész, mert olyan magasnak kéne lennie a listának, hogy az alatta
  lévő rész kiférjen." = "Let's note this: the scrolling part there is unjustified, because the
  list should be as tall as fits so that the part below it fits."

From the same build *(architect, 2026-12-01)*:

- F53, the "Átírás indítása" dialog's GPU list (rows of a checkbox with the GPU's name, its
  VRAM, "0,25 USD/óra", "100 óra hanganyag ≈ 0,84 USD (durva)" and "Ezek a feladatok: 0,02
  USD–0,08 USD", laid out as loose columns, with the `*` and "(durva)" footnotes below): "Ezt
  akár lehetne egy rendes táblázatba is rakni, nem? $/100óra legyen odarakva. Írjuk fel ezt
  is." = "This could be put in a proper table, couldn't it? Put $/100 hours there. Let's write
  this down too."
- F54, the same GPU list: "Runpod api-n látható, hogyha valamelyik éppen elérhető? A
  táblázatba szerepeljen az is, csak írjuk fel" = "Can you see on the Runpod API whether one is
  currently available? It should be in the table too; just write it down."

## Navigation and the job's steps

From the test of GUI build ee9010c on Windows *(architect, 2026-11-30)*. Each item gives the
architect's words in Hungarian, then in English.

- T1, New job, the folder picker: "Az új feladat mappánál az utoljára kiválasztott mappa
  címénél nyíljon meg, hogyha az nem érhető el akkor menjen a mostanira." = "For the new job
  folder, it should open at the address of the last selected folder; if that is not available,
  it should go to the current one."
- T2, the job page at step 1 "Fájlok" (buttons "Kijelölés szerkesztése | Tovább az
  ellenőrzéshez | Törlés"): "Tovább az ellenőrzéshez gomb jobb oldalt legyen." = "The 'Continue
  to review' button should be on the right side."
- T3, the same screen: "Bal oldali sávon is legyen a stepper lépései, tudjak köztük váltogatni."
  = "The stepper's steps should also be in the left sidebar, so I can switch between them."
- T4, the same screen: "Egy kicsit nem intuitív az előre vissza mozgás jelenleg." = "Moving
  forward and back is a bit unintuitive at the moment."
- T5, step 2 "Ellenőrzés és feltöltés" (buttons "Törlés | Ellenőrzés | Feltöltés", both
  Ellenőrzés and Feltöltés highlighted): "Itt egy következő lépés gomb legyen szerintem.
  Szerintem itt az az ellenőrzés." = "I think there should be one next-step button here. I think
  here that is the check."
- T6, the check and upload screen of step 2: "Szerintem fixálni kell a flow-t, visszalépés után
  ellenőrzés, majd a következő képernyőn az ellenőrzés legyen kikényszerítve." = "I think the
  flow has to be fixed: after stepping back, a check; then on the next screen the check should
  be enforced."
- T7, the same screen during the upload: "Szerintem itt a feltöltés és video -> audio
  konvertálás váltogatása látható kellene, hogy legyen, mivel csak annyit látok, hogy néha
  megjelenik egy feltöltés csík" = "I think the alternation between uploading and video -> audio
  conversion should be visible here, because all I see is that an upload bar sometimes
  appears."
- T8, after the upload finished, still on the same screen: "Kész lett a feltöltés, de itt
  hagyott az oldalon. Mintha itt kéne valamit csinálnom." = "The upload finished, but it left
  me on the page. As if I had to do something here."
- T9, the same message: "Az audio kinyerés és feltöltésnek legyen egy külön lépése ami külön
  lépésként jelenik meg bal oldalon is." = "Audio extraction and upload should have a separate
  step of its own, which also appears as a separate step on the left side."
- T10: "Majd a menüt és a lépéseket nézd végig alaposan, hogy "make sense" legyen. Odavissza
  navigálásokkal, stb." = "Later, go through the menu and the steps thoroughly so that it 'makes
  sense'. With back-and-forth navigation, etc."
- T11, the Cloud page: "Szerintem ez az oldal is túl sok mindent tartalmaz magában. Régi
  futások új futás lehetőség lezárt futásokból média letöltés. Ez akár 3 vagy több külön lépés
  is lehetne." = "I think this page also contains too many things. Old runs, the new-run option,
  media download from closed runs. This could even be 3 or more separate steps."
- T12, the "Átírás indítása" dialog: "Ezt talán kicsit nagyobba kellene legalább, nem?" = "This
  should be at least a bit bigger, shouldn't it?"
- T13, the Cloud page right after the start (remaining time 13 h 7 min): "Ez a 13 óra honnan
  jött?" = "Where did these 13 hours come from?"
- T15, the Cloud page's run panel (the job shown by its id): "Nem a jó feladat nevet mutatja." =
  "It doesn't show the right job name."
- T16, watching the GPU graph during a run: "Miért látom, hogy leesik a GPU kihasználás? Biztos,
  hogy nem töltődik ki/be a model két leiratozás között?" = "Why do I see the GPU utilisation
  drop? Are you sure the model isn't unloaded/loaded between two transcriptions?"
  - On batched alignment and prefetching the next file's preparation (W2) *(architect,
    2026-12-01)*: "Írjuk fel a feladatok közé, most ne kezdjük el." = "Put it on the task
    list, don't start it now."

On how to build it *(architect, 2026-11-30)*:

- "Lehet, hogy nem várom meg a végét. Hogyha van olyan része amit a jóváhagyásom nélkül meg
  lehet csinálni, akkor azt majd csináld meg." = "I may not wait for the end. If there is a part
  that can be done without my approval, do it."
- "Amúgy, úgy csináld meg, hogy 2 PR: Ami biztosan kell. És ami lehet, hogy másképp jobb lenne.
  A navigációs modelt csináld meg úgy, hogy intuitív user friendly érthető legyen, stb. Aztán
  hogyha nem tetszik akkor visszatérünk rá." = "By the way, do it as 2 PRs: what is surely
  needed, and what might be better done differently. Make the navigation model intuitive, user
  friendly, understandable, etc. Then, if I don't like it, we come back to it."
- On extracting the audio in a step before the upload or together with it: "Jobb az egyből
  feltöltés" = "Uploading right away is better."
- "A többi menjen default-tal, nézzük meg mit hozol ki belőle, legyen végig kattintgatva." =
  "The rest go with the defaults; let's see what you make of it; it must be clicked through end
  to end."

The answers to the navigation questions:

- Jobs in the sidebar *(Q37, architect: "Q37 b")*: every unfinished job (any phase before
  downloaded or cleaned, not hidden) is listed under Jobs by its name; the open job is expanded
  with its five steps, the others are collapsed; clicking a job opens it at its current step.
  Finished jobs stay reachable through the jobs list.
- Back to the files after the check started *(Q38, accepted default)*: editing the selection
  stays possible until the upload starts; the job goes back to step 1 and the check runs
  again; the choices of files still selected are kept.
- After "Create job" *(Q39, accepted default)*: the job opens at step 2 and the check starts.
- Step 2's next button *(Q40, accepted default)*: "Start upload" starts the upload and shows
  step 3 (one click); step 3 still offers Start or Resume when opened directly.
- Moving on by itself after the upload *(Q41, accepted default)*: only while the user is still
  on that job's step 3; the user is never pulled away from another page.
- Extraction progress *(Q42, accepted default)*: phase names and a busy bar now; the progress
  measured from ffmpeg in a separate backend change.
- Splitting the Cloud page *(Q43, accepted default)*: Cloud is the current run (Start…,
  Download…, Stop), with the children Earlier runs, Other computers' jobs and Cloud machines;
  starting a transcription stays a dialog.
- Back and Next *(Q44, accepted default)*: each step page's own action row has Back on the left
  and one primary on the right; the step bar has clickable step titles only.
- Download as a page *(Q45, accepted default)*: step 5 is a page inside the job; the download
  dialog goes.
- Duplicate progress *(Q46, accepted default)*: the step page shows the progress; the activity
  panel hides that job's row while the page is visible; the status bar drops the activity links.
- The remaining time and the cost *(Q47, accepted default)*: before the first result, 0.03 ×
  the audio (careful × 3) + 5 s per job + 7 min start-up, shown as "about … (estimate)"; the
  cost range tightened from 0.05–0.2 to 0.03–0.1.
- Maintenance actions *(Q48, accepted default)*: Retry, the cleanups and Hide/Show on step 5;
  Delete on steps 1–2, on the left, apart from the rest.

From the test of build 0.1.0+20261130.153405.af7243d on Windows *(architect, 2026-12-01)*:

- F52, the job's step 5 page (buttons "Vissza", "Elrejtés", "Minden törlése a felhőből",
  "Letöltés"): "6. lépésként a felhő takarítása legyen kint." = "The cloud cleanup should be
  shown as step 6."

## Credentials and the set-up wizard

After trying the set-up wizard on Windows *(architect, 2026-11-29)*:

- On the placeholder "Adja meg az értéket" ("Enter the value") in every field: "Instead of
  'enter a value', there should be an example input, e.g. https://asd.r2.cloudflarestorage.com
  and things like that."
- "The endpoint URL, for example, is not a password, so I don't know why it is masked."
- "Perhaps the secret key alone is what needs password formatting, but there should be an eye
  icon there too, visible / not visible, because when pasting you have to watch the
  whitespace."
- On the wizard's Test, with the four R2 fields typed in and not saved: "I pressed Test and
  then it says it is not filled in."
- "Below the Runpod API key it should be written what it needs access to." Then: "OK, then
  the required permissions should be under the Runpod API key in an expandable section, with
  an explanation."
- "The Runpod API key check is not right. It only got Pods Read and it said it is fine. There
  should be an itemised list of which permissions are still needed if not all of them are
  present."

## Runpod backup volume and read-only key

*(architect, 2026-11-29; plan m8 M8.10)*

- Deleting the backup volume: "Later there should be an option in the app to delete the Runpod
  backup volume. A pop-up window with a red delete button." (Hungarian: "Majd legyen egy olyan
  opció az appban, hogy a runpod backup volume törlése. Felugró ablak piros gombbal a delete.")
  Then, on Claude's proposal: "The proposal is good." ("Jó a javaslat.") *(accepted proposal)*:
  an action deletes the app's `transcribe-ui-backups` Global Volume through the Runpod API; a
  confirmation dialog says what is lost, with a red Delete button and Cancel as the default;
  it is refused while a cloud machine uses the volume; it needs the key's volume write
  permission; the CLI does the same through the same request, with a confirmation as for its
  other deletes.
- Several volumes with the app's name at the delete *(accepted default, 2026-11-29)*: every
  listed volume is deleted after one confirmation.
- Read-only Runpod key: "At Runpod there should be an option that someone who only uploads the
  files to R2/S3 enters a Read only key. So that they can watch the state." (Hungarian:
  "Runpodnál legyen olyan lehetőség, hogy Read only kulcsot ad meg az aki csak feltölti az
  R2-re/S3-ra a fájlokat. Tehát, hogy tudja nézni az állapotot") And: "At the permission check,
  should there be an 'are you sure you meant read-only?'" (Hungarian: "A jogosultság
  ellenőrzésnél legyen az, hogy biztos benne,hogy read-only-t akart?") The architect agreed to
  Claude's proposed defaults *(accepted proposal)*:
  - The Runpod key field accepts a "Read Only" key. The permission check recognises it (every
    read permission present, every write permission refused) and the app runs watch-only: the
    Cloud page shows the status, the cloud machines, the progress, the elapsed time and cost and
    other computers' jobs; start, stop, the volume delete and the other Runpod writes are
    disabled with one explanation line ("needs a Runpod key with write permission").
  - Settings, Accounts shows "Read-only key: status only" instead of a list of failed
    permissions.
  - The CLI refuses the same actions with the same message (the same refusal code of the
    backend).
  - When saving or testing finds a read-only key, a confirmation dialog explains what it allows
    (watching the state) and what not (start, stop, volume delete), with "Keep read-only key"
    and "Enter another key"; the latter does not store the new key, keeps the old one and
    returns the focus to the field. It is asked once per key.
  - The CLI does not ask: it prints the same notice after storing.
  - R2 downloads are not affected. A read-only user cannot stop a run, and the app does not
    suggest otherwise.
  - A key that lacks some write permissions but is not read-only keeps today's
    missing-permission behaviour.

## Cloud GPU types and Community Cloud

*(architect, 2026-11-30)*

- "Írjuk fel az A4500 támogatási tervét." = "Let's write down the plan for A4500 support."
- "Írjuk fel a Community Cloud támogatási lehetőségét is. (Ha jól tudom akkor ott a Global
  networking nem megy)" = "Let's also write down the possibility of Community Cloud support.
  (If I know correctly, Global networking does not work there.)"
  - "Global Volume-ra gondoltam." = "I meant the Global Volume."
- "3 terv legyen összesen: S3 általános kompatibilitás / Több gpu támogatása secure cloud-on /
  Community cloud támogatás / Github Issue-t nyissunk róluk." = "There should be 3 plans in
  total: general S3 compatibility; support for several GPUs on Secure Cloud; Community Cloud
  support. Let's open GitHub issues for them."

*(architect, 2026-11-30, answering A36)*

- "Több GPU-típus Secure Cloudon — Legyen olyan, hogy checkbox-szal lehessen kiválasztani
  GPU-kat, a legolcsóbb legyen legfölül és az mindig legyen kiválasztva és legyen odaírva
  melléjük, hogy 100 órányi hanganyag leiratozása átlagosan mennyibe kerül és a becsült össz
  költség is" = "Several GPU types on Secure Cloud — The GPUs should be selectable with
  checkboxes; the cheapest should be at the top and always selected, and next to each it should
  say how much transcribing 100 hours of audio costs on average, and the estimated total cost
  too."

*(architect, 2026-11-30, answering A35 and A38)*

- "The list above" is Claude's chat list (not human input; its figures are superseded by
  `docs/gpus.md`). Its top 7, the GPUs the answers name: RTX A5000, RTX A4500, RTX 4000 Ada,
  RTX A4000, RTX PRO 4500 (Blackwell), RTX 4090, RTX 3090.
- "Secure cloud legyen, a fenti listában szereplő top 6 kerüljön be az app-ba, később
  followup, hogy apiról lekérje az összeset és dinamikusan listázza elérhetőséggel együtt, 30%
  feletti költség többletű kijelölésnél kérdezzen vissza. Logba gyűjtsünk információt ami
  alapján pontosítani tudjuk az árazást." = "It should be Secure Cloud; the top 6 of the list
  above should go into the app; later a follow-up so that it fetches all of them from the API
  and lists them dynamically together with availability; when a selection has more than 30%
  extra cost, it should ask back. Let's collect information in the log on the basis of which
  we can refine the pricing."
- "A top 7 kerüljön be akkor ne a top 6" = "Then the top 7 should go in, not the top 6."

*(architect, 2026-11-30, answering A37)*

- "A37 4GB Vram-ot használt munka közben. Nem figyelted? Mind azonnal választható." = "A37: it
  used 4 GB of VRAM during the work. Didn't you watch it? All are selectable immediately."

*(architect, 2026-11-30)*

- "Legyen egy Runpod cikk alapú becslésünk, hogy mleyik GPU-tól milyen sebességet eredményt
  várunk. És akkor legyen egy saját mérésünk is. Ahogy próbálgatjuk a GPU-kat, tudjuk frissíteni
  majd a listát. Valahova kerüljön be a Readme-ről navigálható oldalra." = "Let's have an
  estimate based on a Runpod article of what speed we expect from which GPU. And then let's
  have our own measurement too. As we try the GPUs, we can update the list. It should go on a
  page reachable from the README."

*(architect, 2026-11-30)*

- "Bakker igazad van, Azt hittem, hogy ki lehet jelölni, hogy több GPU közül deploy when
  available" = "Damn, you're right. I thought you could mark deploy-when-available over several
  GPUs."
- "Nem tudunk olyan gép választó logikát csinálni, hogy mind a 6 kiválasztott deploy when
  available, hogyha az első körben nincs olyan amelyik el tudna indulni és valami atomic
  megoldással az első elinduló gép "befoglalja a feladatot"?" = "Can't we make a machine-choice
  logic where all 6 selected GPUs are deploy-when-available if in the first round none can
  start, and with some atomic solution the first machine that starts 'claims the job'?"

*(architect, 2026-11-30, answering A39 (a) to (d))*

- "a: Igen, javasolt. b: Az összes várakozzon. c: Igen. d: Próbálja meg lemondani, legyen log
  róla. Figyeljen oda, hogy csak erre a futásra vonatkozó többi versenyzőt mondja le (tehát
  például, hogyha majd lesz több pod efy fiókban akkor azokat ne.)" = "a: Yes, as proposed. b:
  All of them should wait. c: Yes. d: It should try to cancel them, with a log of it. Make
  sure it only cancels the other competitors of this run (so, for example, if there will be
  more pods in one account later, not those)."
  - (a) *(accepted proposal)*: an immediate create per checked GPU stays before the queued
    creates.
  - (c) *(accepted proposal)*: every queued create uses the launch's one expiry (the user's
    wait), so one name deadline covers all.

*(architect, 2026-11-30, answering A39 (e))*

- "Azon gondolkodtam, hogy mondja le self-test után és akinek nem sikerült a self- test arról
  tudjunk." = "I was thinking that it should cancel after the self-test, and that we should
  know about the one whose self-test failed."
- "Praktikusan soha nem szabadna hibás gpunak lennie mivel runpod saját image-et használjuk és
  a felület szerint kompatibilis a cuda. De, hogyha mégsem kompatibilis, akkor arról legyen
  rögzített valami amit utána majd vissza tudunk felületi visszajelzés alapján a fejlesztésbe
  csatornázni" = "In practice there should never be a faulty GPU, since we use Runpod's own
  image and according to the interface CUDA is compatible. But if it is not compatible after
  all, there should be something recorded about it that we can then channel back into
  development based on feedback from the interface."

*(architect, 2026-11-30, on the A39 design)*

- "A fentebb írt tervvel szerintem csak az a túlbonyolítás, hogy a claim-et az induláskor rakja
  fel és nem sikeres self-test után." = "With the plan written above, I think the only
  over-complication is that it puts up the claim at startup and not after a successful
  self-test."

*(architect, 2026-11-30, answering Q49)*

- "Q49 jó ott, ha nem tetszik majd módosítunk" = "Q49 is good there; if we don't like it, we'll
  change it later."
  - Q49 *(accepted proposal)*: the report of a graphics card that failed its check is opened
    with a **GPU report** button in the Cloud page's run history row, next to the existing
    **Worker log** button, shown only when the run has such a report. It opens the report as a
    text file in the computer's usual viewer, where it can be copied or saved.

*(architect, 2026-12-01, on the first Runpod run with the `-claim` image, which checks the
claim (A39) and gives the first measured pace per GPU)*

- "Ezt majd teljes flow tesztben csináljuk meg, hogyha olyan a helyzet, hogy kell." = "We'll
  do this in a full flow test, when the situation calls for it."

## Name

- "It comes across a bit silly that Transcribe UI has a CLI :D What would be a good name for
  the repo, for the app?" *(architect, 2026-11-29)*. After names were proposed (Subrun,
  Subforge, Cuewright and others): "Let it stay Transcribe UI."

## README

- Before MCP, once we are done, a README update should be planned too (architect,
  2026-11-28). It should have a nice picture of the app, a description of how it works, a
  link to the download of the latest version, a description, a feature list, a CLI
  description, a setup guide, what is needed before use, etc. It should be a complete
  software experience.
- There can be several pictures of the app; it does not have to be one (architect,
  2026-11-28).

## Documentation

- Documentation lives in `docs/`.
- Human input (what the architect/product says) goes to `docs/human/`; what Claude produces
  from inputs and discoveries goes to `docs/ai/`.
- Keep information that is useful later; do not write a history book.
- Answered questions are removed from the question files; the answers and what follows from
  them go to their place in the docs.
- `CLAUDE.md`, `README.md` and `.gitignore` are part of the repo. Docs handling rules are in
  `CLAUDE.md`.
