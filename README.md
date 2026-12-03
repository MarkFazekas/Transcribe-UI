# Transcribe-UI

Subtitles for your video and audio library, made by Whisper on a rented cloud GPU.

![The New job page: a folder tree of videos and podcasts, ticked for English and Hungarian subtitles](docs/images/new-job.png)

Transcribe-UI is a desktop app for Windows, macOS and Linux. You pick files from a folder tree
(for example every video that has a Hungarian subtitle but no English one), the app sends their
audio to your own Cloudflare R2 storage, and a GPU machine it rents on Runpod for the job turns
the speech into `.srt` subtitles with Whisper `large-v3` and word-level alignment. The subtitles
then land next to your files, or in a folder layout of your choice. The machine stops itself
when the work is done, so you pay only for the time it ran. There is an app with a window (GUI)
for everyday use and a command line (CLI) that takes the same requests as JSON, for scripts.

## Contents

- [How it works](#how-it-works)
- [Features](#features)
- [Download](#download)
- [Before you start](#before-you-start)
- [Setting up](#setting-up)
- [Using the app](#using-the-app)
- [Command line](#command-line)
- [Several computers on one bucket](#several-computers-on-one-bucket)
- [Languages](#languages)
- [Privacy and security](#privacy-and-security)
- [Troubleshooting and FAQ](#troubleshooting-and-faq)
- [Licences and third-party notices](#licences-and-third-party-notices)
- [Building from source](#building-from-source)

## How it works

```mermaid
flowchart LR
    files["Your video and<br/>audio files"] -->|"audio, converted<br/>losslessly"| r2[("Your Cloudflare R2<br/>bucket")]
    r2 -->|audio| gpu["Runpod GPU machine<br/>Whisper large-v3"]
    gpu -->|subtitles| r2
    r2 -->|"subtitles (.srt)"| placed["Placed next to<br/>your files"]
```

1. **Choose** files on your computer and the languages you want subtitles in.
2. **Review and upload**: the app checks each file (length, audio tracks, subtitles inside the
   file), takes out the audio without re-encoding where it can, and uploads it to your R2
   bucket. Uploads resume where they stopped.
3. **Transcribe**: one press of **Start transcription** rents one GPU machine on Runpod's
   Secure Cloud, on the cheapest of seven GPU types for the work ([GPU speeds and
   costs](docs/gpus.md)). It runs the app's public worker image, transcribes every uploaded job language by
   language, writes the subtitles back to R2 (with a backup copy on a small Runpod volume) and
   terminates itself.
4. **Download**: the app places the subtitles (`movie.en.srt`, `movie.hu.srt`) next to the
   originals or in a folder you choose; then you delete the audio, or everything, from the
   cloud.

Your computer does no transcription and needs no GPU. Between your jobs nothing runs: there is
no server and no subscription, only your own R2 bucket, and the Runpod machine while it works.

## Features

- **Folder tree selection**: tick a folder to take every media file below it; filter by kind
  (audio, video), by subtitle languages (has all, has any, or is missing one of them) and by
  name (starts with, ends with, contains, regular expression). Hidden and system folders are
  left out unless you ask for them, and links are not followed, so no file appears twice.
- **Existing subtitles are recognised**: `movie.srt`, `movie.hu.srt`, `movie.en.forced.srt`,
  also `.vtt`, `.ass`, `.ssa` and `.sub`; the app warns before transcribing a file into a language it
  already has.
- **Several languages per job**, from Whisper's 100 languages (Hungarian and English are on by
  default), with other languages for single files if you want; each file's audio is uploaded
  once.
- **Review step**: for a text subtitle inside a video, transcribe or just extract it; for files
  with several audio tracks, pick the track per file.
- **Everything resumes**: conversion, upload, download and cleanup continue where they stopped,
  after a closed app or a crash too.
- **Cost shown before every start**: the total audio length, an estimated cost range and the
  machine's time limit; while it runs: progress, a countdown of the remaining time and the cost
  so far.
- **Failures do not block the job**: a file without speech or one that fails is marked with
  the reason, and **Retry** sends just those again with a slower, more careful setting.
- **Careful mode by your choice**: for files known to be hard (music, noise, long silences) you
  can choose careful mode from the start; after a run, the job page points out transcriptions
  whose text repeats itself, which careful mode may fix. Careful mode takes about three times
  the GPU time, so normal mode is the default.
- **Download options**: next to the originals, into a folder that mirrors the original tree,
  into one folder, into one folder with the closest folder names in the file name, or by a
  JSON plan you edit (or let an LLM fill in) and import. Existing subtitle files are skipped
  unless you choose to replace them.
- **Several computers, one bucket**: upload on one computer, start the transcription on
  another, download on a third.
- **English and Hungarian** texts, following your system's language or your choice.
- **Command line** with JSON requests and responses, exit codes and progress events, for
  scripts and automation.

## Download

The links below download the files of the
[latest release](https://github.com/MarkFazekas/Transcribe-UI/releases/latest); older ones are
on the [releases page](https://github.com/MarkFazekas/Transcribe-UI/releases). Each release has
two files per system, the app with its window and the command line; they run as they are, with
no installer. If a macOS link does not work, the latest release lacks that file (its notes say
so); take it from the newest release on the releases page that lists it:

| System | App (GUI) | Command line (CLI) |
|---|---|---|
| Windows x64 | [`transcribe-ui-windows-x64-gui.exe`](https://github.com/MarkFazekas/Transcribe-UI/releases/latest/download/transcribe-ui-windows-x64-gui.exe) | [`transcribe-ui-windows-x64-cli.exe`](https://github.com/MarkFazekas/Transcribe-UI/releases/latest/download/transcribe-ui-windows-x64-cli.exe) |
| macOS, Apple silicon | [`transcribe-ui-macos-arm64-gui.dmg`](https://github.com/MarkFazekas/Transcribe-UI/releases/latest/download/transcribe-ui-macos-arm64-gui.dmg) | [`transcribe-ui-macos-arm64-cli`](https://github.com/MarkFazekas/Transcribe-UI/releases/latest/download/transcribe-ui-macos-arm64-cli) |
| macOS, Intel | [`transcribe-ui-macos-x64-gui.dmg`](https://github.com/MarkFazekas/Transcribe-UI/releases/latest/download/transcribe-ui-macos-x64-gui.dmg) | [`transcribe-ui-macos-x64-cli`](https://github.com/MarkFazekas/Transcribe-UI/releases/latest/download/transcribe-ui-macos-x64-cli) |
| Linux x64 | [`transcribe-ui-linux-x64-gui`](https://github.com/MarkFazekas/Transcribe-UI/releases/latest/download/transcribe-ui-linux-x64-gui) | [`transcribe-ui-linux-x64-cli`](https://github.com/MarkFazekas/Transcribe-UI/releases/latest/download/transcribe-ui-linux-x64-cli) |

The release notes list the SHA-256 of each file. You need Windows 10 version 1809 or later,
or Linux x64 with glibc 2.34 or later (for example Ubuntu 22.04, Debian 12, Fedora 35); on
macOS the files are tested on macOS 15 (Apple silicon and Intel), and older versions may work.
FFmpeg is built in, so there is nothing else to install.

### First start

The files are not signed:

- **Windows**: the browser may warn that the `.exe` is not commonly downloaded; choose to keep
  it. If SmartScreen then shows "Windows protected your PC", choose **More info**, then **Run
  anyway**.
- **macOS**: open the `.dmg` and drag Transcribe-UI to Applications. macOS blocks the first
  start: open the app once, then choose **Open Anyway** in **System Settings > Privacy &
  Security**. For the command line, run `xattr -d com.apple.quarantine <file>` and
  `chmod +x <file>`.
- **Linux**: `chmod +x` the files. The app's window needs some system libraries that most
  desktop installations have; the release notes list them with the `apt` command to install
  any that are missing.

Each file holds the whole app in one file and unpacks it into a temporary folder at every start
(the macOS app excepted), so a start takes a few seconds, longer while an antivirus scans it the
first time.

## Before you start

You bring two accounts; the app sets up the rest.

- **Cloudflare R2**, the storage between your computer and the GPU machine: a
  [Cloudflare](https://dash.cloudflare.com/) account with R2, one bucket (for example
  `transcriptions`) and an R2 API token with the **Object Read & Write** permission for that
  bucket. The app needs four values: the endpoint URL
  (`https://<account id>.r2.cloudflarestorage.com`), the bucket name, and the token's access
  key ID and secret access key. The same token serves the app and the GPU machine.
- **Runpod**, the GPU machine: a [Runpod](https://www.runpod.io/) account with credit and an
  API key with these permissions: `pods:read`, `pods:write`, `templates:read`,
  `templates:write`, `secrets:read`, `secrets:write`, `volumes:read`, `volumes:write` and
  `catalog:read`. Computers that only upload and download need no key (see
  [Several computers on one bucket](#several-computers-on-one-bucket)).
- **The worker image**: the GPU machine runs the public Docker image
  [`markfazekasgh/transcribe-ui-worker`](https://hub.docker.com/r/markfazekasgh/transcribe-ui-worker),
  built by this repository with the Whisper model inside. You build and upload nothing: the
  app's cloud setup creates a Runpod template that uses the image, four Runpod secrets holding
  your R2 values, and one small Global Volume for the backup copies of the results.

### What it costs

The app is free; you pay Cloudflare and Runpod directly, at their prices.

- **Runpod** bills the GPU machine (one GPU, On-Demand, Secure Cloud) from the moment it is
  deployed until it terminates, its start-up included (pulling the image and loading the model
  take a few minutes). The app reads the current prices from Runpod; the seven GPU types it can
  use cost 0.25 to 0.89 USD per hour in November 2026, and it starts on the one whose 100 hours
  of audio cost least (the RTX A4500 at 0.25 USD per hour then). In the start dialog you can
  also tick dearer types (on the command line, `gpu_types`), tried when the cheapest is not
  free; it asks first when one costs more than 30% above the cheapest. Before every start the app shows the total audio length, an estimated cost
  range and the time limit, and asks you to confirm; for example, 15 h 50 min of audio was
  estimated at 0.15 to 0.51 USD. The estimate is not a promise: the real time depends on the
  audio. The small Global Volume and the machine's disk are billed by Runpod too. How fast each
  GPU type is, and what 100 hours of audio costs on it:
  [GPU speeds and costs](docs/gpus.md).
- **Limits**: the machine stops itself when the work is done, and at the latest at its time
  limit (worked out from the audio, at most 24 hours), even if the app is closed. You choose how
  long to wait for a free machine (in whole hours, 1 to 24, 1 hour by default; the command line
  takes 5 minutes to 24 hours); billing starts
  only once a machine is deployed. The app has no spending limit of its own: set one in your
  Runpod account if you want a hard cap.
- **Cloudflare R2** bills the storage the audio and subtitles take while they are in the
  bucket, and the requests; it charges no fee for downloads. Delete a job's audio (or
  everything) from the cloud once you have its subtitles, and see Cloudflare's R2 pricing for
  the current rates.

## Setting up

On the first start, the set-up wizard opens.

![The set-up wizard's first step: the R2 values and the optional Runpod API key](docs/images/setup-wizard.png)

1. **Accounts**: enter the four R2 values and, if this computer starts transcriptions, the
   Runpod API key. Each empty field shows an example of its value. The endpoint URL, the bucket
   name and the access key ID are shown as you type; the secret access key and the Runpod API
   key are hidden, and the eye button in the field shows or hides them. The R2 group names the
   permission the R2 token needs, and **Required permissions** under the Runpod key lists the
   key's permissions. **Test** tries the values as typed, before they are saved, against R2 and
   Runpod, and names every permission the Runpod key lacks. **Save** stores them in your
   system's keyring (see [Privacy and security](#privacy-and-security)).
2. **Cloud setup** (with a Runpod key): **Set up** creates the Runpod template, the four secrets
   and the volume, or brings them up to date. Run it again whenever you change the R2 token.
   **Settings > Cloud setup > Delete backup volume** deletes the volume with the backup copies
   of the results (asked first, with a red **Delete**; not while a transcription runs); the
   next start then needs **Set up** again.

You can close the wizard with **Set up later** and do the same any time in **Settings**
(**Accounts** and **Cloud setup**). **Settings > Preferences** holds the languages you work
with, the file types the scan lists, whether hidden files count, where subtitles go by
default, the language of the app, its appearance (the colour scheme, system, light or dark, and
whether the backgrounds are tinted with the accent colour) and an FFmpeg of your own if you
prefer it to the built-in one.

## Using the app

The app has four pages on the left (**New job**, **Jobs**, **Cloud**, **Settings**). Below
**Jobs** the unfinished jobs are listed by name; the open job has its five steps below it
(1 Files, 2 Check, 3 Extract audio and upload, 4 Transcription, 5 Download), and a click on a
step opens it. Below **Cloud** are **Earlier runs**, **Other computers' jobs** and **Cloud
machines**. The steps of the open job also span the window's full width at its bottom, the
steps done and the current one marked in the accent colour; a click on a step's title opens it.
Each step page ends in a row with **Back** on the left and the button of the next step on the
right (for example **Create job**, **Start upload**, **Start transcription...**,
**Download**), which stands out with a face and border in the accent colour (on Windows the
system's) and bold text. An activity panel above the steps follows long work such as uploads,
with Cancel and Resume, while the work's own step is not shown. The screenshots
here are taken on Linux with a fixed accent colour; on Windows the fonts and the system's accent
colour make the app look somewhat different.

### 1. Choose files

On **New job**, **Choose folder** scans a folder. Tick folders or single files, narrow the list
with the filters, tick the languages under **Transcribe into** and press **Create job**. Select
a file to give it other languages than the job's. If a file already has a subtitle in a chosen
language, the app asks before it creates the job.

**Careful transcription for every file**, or **Careful transcription** for the selected file,
transcribes more strictly: it repeats and makes up less over music, noise and long silences,
but takes about three times the GPU time (and cost). Use it for files known to be hard; normal
mode is right for most files.

### 2. Check, extract and upload

**Create job** goes on to the job's check, which looks at every file. Subtitles inside a video
are listed with a choice to transcribe or to extract the existing one (picture subtitles from
DVDs and Blu-rays can only be transcribed), and files with several audio tracks let you pick
the track. Until the upload starts, **Back** and **Edit selection** on step 1 change the
selection; the choices of the files still selected are kept, and the check runs again.
**Start upload** extracts and uploads the audio one file at a time on step 3, which shows the
file and whether its audio is being extracted or uploaded; meanwhile you can already choose
the files of the next job. When the upload is done, the job moves on to step 4 by itself
while you are still watching step 3.

![The review page: an embedded English subtitle and two audio tracks of a documentary](docs/images/review.png)

### 3. Transcribe

On the job's step 4, or on **Cloud**, **Start transcription...** shows what will be transcribed, the audio length, the
estimated cost, the GPU types it may use and how long to wait for a free machine. **Start** rents the machine, and the
page follows it: waiting for a machine, starting, transcribing (the file, the transcriptions
done, the elapsed time and the cost so far, counted each second, the remaining time), finished.
**Stop waiting** (while waiting for a machine) and **Stop** (later) end it and keep every
subtitle already made. Once the run has ended, **Download subtitles...** on the same page opens
step 5, the download, of the jobs it transcribed. You can close the
app: the machine keeps working and stops itself, and the app shows its results the next time it
starts.

![The start dialog: 18 transcriptions, 15 h 50 min of audio, the estimated cost](docs/images/start.png)

![The Cloud page during a run: 6 of 18 transcriptions done, 1 h 3 min left, 0.17 USD so far](docs/images/cloud.png)

While a run is open or results are awaited, the app checks the cloud every 5 minutes, and when
you press **Refresh now**.

### 4. Download, retry, clean up

A job is named after its date and the folder you chose its files in (`20261127_Videos`); type
another name at the top of its page and press **Rename** (an empty name gives the default back).
The job's step 5 has two tabs: **Download subtitles** places the subtitles with the option you
choose, and before anything is written it lists what will be placed and what is skipped (an
existing file, a missing folder, no speech); **Results** shows every transcription with its
result. You can download
again, with any option, as long as the subtitles are in the cloud. **Retry ticked files** makes
a new job of the ticked ones in careful mode (the audio already in the cloud is reused): failed
and empty transcriptions start ticked. When a finished transcription repeats a word or phrase
many times in a row, the page says so and names what repeats where; that is often a
transcription error over music or noise, but can be real speech, so such a file starts
unticked: tick it if careful mode is worth it to you, and download its retry job with
overwriting to replace the earlier subtitle. **Delete
audio from the cloud** and **Delete everything from the cloud** free the bucket; the job's
history stays on your computer.

![A finished job: one transcription failed and one found no speech, both ticked for Retry; a sung "la" repeated 12 times is pointed out for careful mode, unticked](docs/images/job.png)

![The download, step 5: next to the original files, 15 subtitles to place and 3 skipped](docs/images/download.png)

## Command line

The command line is a file of its own (`transcribe-ui-<system>-cli`, see
[Download](#download)); the examples call it `transcribe-ui`, so rename it to that
(`transcribe-ui.exe` on Windows) and put it in a folder on your `PATH`, or call it by its path.
On Windows, add the folder to your `PATH` under **Edit environment variables for your account**
(search for "environment variables" in Settings), then open a new terminal. It shares the
settings, the job history and the keyring with the app, and needs no display.

A request is a JSON document with an `action`: the same requests the app sends, so the same
request gives the same answer from both. Write it into a file, for example `scan.json` (with a
folder of yours as `root`), and run it; the answer is JSON on stdout:

```json
{"action": "scan_tree", "root": "/home/me/Videos"}
```

```sh
transcribe-ui run scan.json                     # the response as JSON on stdout
transcribe-ui run scan.json --progress text     # readable progress lines on stderr
transcribe-ui --version
transcribe-ui credentials                       # asks for each value; the keys are not shown
transcribe-ui schema > requests.schema.json     # the JSON Schema of every request
```

`transcribe-ui schema` also helps an LLM write requests. A request can come from stdin too
(`transcribe-ui run -`), for example
`echo '{"action": "credentials_status"}' | transcribe-ui run -` in a POSIX shell.

On Windows, the file form is the simplest (the quoting of JSON on the command line differs
between PowerShell and cmd):

- In JSON, a backslash is written twice:
  `{"action": "scan_tree", "root": "C:\\Users\\me\\Videos"}`.
- Save request files as UTF-8 (in Notepad: **Save as**, **Encoding: UTF-8**); the command line
  reads the file itself. Windows PowerShell 5.1 writes UTF-16 with `>` and `Out-File`, which
  the command line refuses for a request: write request files there with
  `Set-Content -Encoding utf8`.
- The command line writes UTF-8. PowerShell (5.1 and 7) reads a program's output in the
  console's code page, which garbles accented characters (in paths, for example), so run
  `[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()` first in each PowerShell
  window, then save output with `| Out-File -Encoding utf8 <file>`. In PowerShell 5.1 that file
  starts with a byte order mark (7 writes none), and `Out-File` ends lines with CRLF: the command
  line accepts such a request file, but other JSON readers may not (Python's `json.load` with
  `utf-8`, for example), so use `-Encoding utf8NoBOM` in PowerShell 7, or cmd. In cmd, `>` saves
  the bytes as they are.

Long requests (upload, download, cleanup) write progress events to stderr, one JSON line each
unless `--progress text` is given. Ctrl+C cancels and keeps what is done; sending the same
request again resumes. A request that deletes or replaces something first answers
`needs_confirmation` and changes nothing; send it again with the field it names set to the
value it gives.

| Exit code | Meaning |
|---|---|
| 0 | Success |
| 1 | The request failed (an `error` response) |
| 2 | The request file or the command line is invalid; nothing ran |
| 3 | The request needs a confirmation; nothing was changed |
| 130 | Cancelled with Ctrl+C; what was done is kept |

The full reference, with every request, its options, the responses and a typical flow from
files to subtitles, is in [`docs/cli.md`](docs/cli.md).

## Several computers on one bucket

Every installation that uses the same R2 bucket works on the same cloud jobs:

- A computer with only the R2 values (no Runpod key) can choose, upload, download and clean up;
  it shows the start of transcription as unavailable. A computer with the Runpod key starts
  it, and the machine transcribes every uploaded job, whoever uploaded it.
- A computer with a Runpod **Read Only** key also watches the transcription on the Cloud page
  (its state, the cloud machines, the progress, the elapsed time and the cost), but cannot
  start or stop it, run the cloud setup or delete the backup volume. Saving or testing such a
  key asks once whether you meant it (**Keep read-only key** or **Enter another key**).
- The computer that uploaded a job sees its results and places its subtitles as if it had
  started the run itself.
- **Cloud > Jobs of other computers** lists the jobs uploaded elsewhere; **Download** adds one
  to this computer's jobs and downloads its subtitles here.
- The start dialog lists the jobs of other computers it will transcribe, counts them in the
  audio length and the cost, and lets you delete one from the cloud first. Deleting another
  computer's job from the cloud asks with a stronger warning.

## Languages

- **The app's texts** are in English or Hungarian. By default the app follows your system's
  language (Hungarian if it is Hungarian, else English); **Settings > Preferences** can fix
  one, which applies after a restart. The command line's help follows the same setting; its
  JSON is never translated.
- **Transcription** can use any of Whisper's 100 languages. Turn on the ones you work with in
  **Settings > Preferences**; Hungarian and English are on by default. Word-level alignment is
  used where WhisperX has an alignment model for the language (the settings show which). You
  choose the spoken language; it is not detected.

## Privacy and security

- **Keys**: the R2 values and the Runpod API key are stored in your system's keyring (the
  Windows Credential Manager, the macOS Keychain, the Secret Service on Linux), never in a file,
  a log or a response. Where no keyring works (a headless Linux, for example) the app reads the
  environment variables `R2_ENDPOINT_URL`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`,
  `R2_SECRET_ACCESS_KEY` and `RUNPOD_API_KEY` instead.
- **What goes to the cloud**: the audio of the files you upload (no video), and per job a small
  JSON description with each file's name, its original path on your computer and the chosen
  languages. The subtitles come back the same way. The cloud copies stay until you delete them.
  The R2 values also go to your Runpod account as four secrets, so the GPU machine can reach the
  bucket.
- **Who sees it**: only your Cloudflare and Runpod accounts. The app has no server of its own,
  no account and no telemetry; it talks only to R2 and the Runpod API.
- **On your computer**: the job history (file names, paths, statuses; no audio) is kept in a
  database in your user data folder, and the converted audio of a file is kept in a temporary
  folder only until it is uploaded.

## Troubleshooting and FAQ

- **Windows says "Windows protected your PC"**, or macOS will not open the app: the files are
  not signed; see [First start](#first-start).
- **Where are the logs?** The app writes `transcribe-ui-gui.log` and the command line
  `transcribe-ui-cli.log` into your user log folder: `%LOCALAPPDATA%\Transcribe-UI\Logs` on
  Windows, `~/Library/Logs/Transcribe-UI` on macOS and `~/.local/state/Transcribe-UI/log` on
  Linux (more in [`docs/cli.md`](docs/cli.md#files-and-logs)).
- **"Waiting for a free machine" for a long time**: GPU machines of the chosen type are not
  always free. The machine starts as soon as one is, until the wait you chose runs out; **Stop waiting** on the
  Cloud page ends the wait.
- **Test fails in Settings > Accounts**: the message names the problem, such as a wrong key, a
  permission the Runpod key lacks, or a bucket that does not exist.
- **The app was closed during an upload or download**: open the job and press **Resume
  upload**, or **Download** again; each continues where it stopped. Nothing starts by itself.
- **A file found no speech or failed**: tick it on the job's page and press **Retry ticked
  files**; the retry uses a slower, more careful setting.
- **A subtitle repeats the same word over and over**: the job's page points such files out;
  tick them and press **Retry ticked files** to transcribe them in careful mode (about three
  times the GPU time). For files you know are hard, choose careful mode on **New job**.
- **Can I stop paying right now?** **Stop** on the Cloud page terminates the machine; the
  subtitles it finished are kept.
- **Does the app detect the spoken language?** No: you choose it per job or per file.
- **Does it work without a Runpod account?** Yes, on a computer that only prepares, uploads and
  downloads jobs, as long as another computer with the key starts the transcriptions.

## Licences and third-party notices

Transcribe-UI is licensed under the [Apache License 2.0](LICENSE). Each release file contains the
notices and licence texts of the third-party software it bundles (Python, the Python packages
the app uses, Qt and Qt for Python, FFmpeg and others): the app shows them in **Settings >
About > Third-party licences**, and the command line returns them for the request
`{"action": "get_third_party_notices"}`. Every release also carries the FFmpeg source it was
built from, as the LGPL asks; its notes say why.

## Building from source

Requirements: [uv](https://docs.astral.sh/uv/), git, and ffmpeg for the tests.

```sh
uv sync --all-packages
uv run transcribe-ui-gui            # the app, from source
uv run transcribe-ui --version      # the command line, from source
uv run scripts/check.py             # lint, typecheck and tests of every member, in parallel
```

CI builds the release files (`.github/workflows/release-desktop.yml`); the builds, the checks
and the screenshot script are described in [`docs/ai/tooling.md`](docs/ai/tooling.md). The
design is in [`docs/ai/architecture.md`](docs/ai/architecture.md), the requirements in
[`docs/human/requirements.md`](docs/human/requirements.md), and the conventions (commits,
branches, docs, quality bar) in [`CLAUDE.md`](CLAUDE.md).
