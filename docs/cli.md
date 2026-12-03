# Command-line reference

The Transcribe-UI command line runs the app's requests from JSON files. It is for scripts,
automation and for an LLM that writes the requests: every action of the app, from scanning a
folder to starting the cloud worker and placing the subtitles, is one JSON request document, and
every answer is one JSON response document. The window (GUI) builds the same requests, so the
command line can do everything it can.

The command line is a separate executable for each system, a file of the
[latest release](https://github.com/MarkFazekas/Transcribe-UI/releases/latest):

- Windows: [`transcribe-ui-windows-x64-cli.exe`](https://github.com/MarkFazekas/Transcribe-UI/releases/latest/download/transcribe-ui-windows-x64-cli.exe)
- macOS, Apple silicon: [`transcribe-ui-macos-arm64-cli`](https://github.com/MarkFazekas/Transcribe-UI/releases/latest/download/transcribe-ui-macos-arm64-cli)
- macOS, Intel: [`transcribe-ui-macos-x64-cli`](https://github.com/MarkFazekas/Transcribe-UI/releases/latest/download/transcribe-ui-macos-x64-cli)
- Linux: [`transcribe-ui-linux-x64-cli`](https://github.com/MarkFazekas/Transcribe-UI/releases/latest/download/transcribe-ui-linux-x64-cli)

If a macOS link does not work, the latest release lacks that file (its notes say so); take it from
the newest release on the [releases page](https://github.com/MarkFazekas/Transcribe-UI/releases)
that lists it.

The file runs as it is, with no installer. The release notes have the first-start steps: on
Windows, SmartScreen may ask you to choose **More info** and **Run anyway**; on macOS, remove the
quarantine flag with `xattr -d com.apple.quarantine <file>` and make the file executable with
`chmod +x <file>`; on Linux, `chmod +x <file>`. From a source checkout the same program is
`uv run transcribe-ui`.

The examples in this document write `transcribe-ui` for whichever form you use: the file you
downloaded (`./transcribe-ui-linux-x64-cli`, `.\transcribe-ui-windows-x64-cli.exe`), a copy you
renamed to `transcribe-ui` and put in a folder on your `PATH`, or `uv run transcribe-ui`. The
name of the file does not change what the program does.

The command line, the window and a second copy of either share the same settings, local job
database and stored credentials (see [Files and logs](#files-and-logs)). The window and the
command line cannot use the job database at the same time: while the window is open, the requests
that need the database answer `app_busy`, and the requests that do not (marked "no database"
below) still work.

The window calls a batch a "job" and a batch's job a "transcription"; this document and the JSON
use the names of the requests: a **batch** is one selection of files with its target languages,
and a **job** is one file in one language.

## Commands

```text
transcribe-ui [--help] [--version] <command> ...
```

The commands are `run`, `schema` and `credentials`. There is no command that opens the window;
the window is the separate GUI executable.

- `transcribe-ui --help` (or `-h`) prints the commands and options and exits with 0. Every command
  also has `--help`. The help texts are in the language of the `language` setting (`system`: the
  language of the operating system, English or Hungarian; see
  [`update_settings`](#update_settings)); the words `usage:`, `options:` and
  `positional arguments:` stay English.
- `transcribe-ui --version` prints `transcribe-ui <version>` and exits with 0.

```sh
transcribe-ui --version
```

- `transcribe-ui run <request> [--progress ndjson|text]` runs the request in a JSON file and
  prints the response as JSON. `<request>` is the path of the file, or `-` to read the request
  from stdin (a file that is really named `-` is given as `./-`). With
  `--progress ndjson` (the default) the progress of long requests goes to stderr as one JSON line
  per event; with `--progress text` as one readable line per event. See
  [Requests and responses](#requests-and-responses).

```sh
transcribe-ui run request.json
transcribe-ui run request.json --progress text
transcribe-ui run - < request.json
```

- `transcribe-ui schema [--response]` prints the JSON Schema of the requests, or with `--response`
  of the responses. A request document is valid when it matches the schema of the requests: an
  object whose `action` names one of the actions of the [request reference](#request-reference).

```sh
transcribe-ui schema > request.schema.json
transcribe-ui schema --response > response.schema.json
```

On Windows, read "Saving the output on Windows" under
[Requests and responses](#requests-and-responses) before redirecting output in PowerShell.

- `transcribe-ui credentials` asks for the credentials one by one at the terminal and stores them
  in the keyring, so no key sits in a file or in your shell history. It asks for the R2 endpoint
  URL, the R2 bucket name, the R2 access key ID, the R2 secret access key and the Runpod API key.
  The endpoint URL, the bucket name and the access key ID are shown as you type; the secret access
  key and the Runpod API key are not. Press Enter alone to skip a credential and keep what is
  stored; Enter alone at every prompt sends an empty `store_credentials`, which is refused with
  `invalid_request` (exit code 2) and changes nothing. A value the app refuses is explained and
  asked for again. The prompts appear at the terminal; stdout gets nothing but the response, the
  same as [`store_credentials`](#store_credentials) gives, with the same exit code. Ctrl+C, or the
  end of input (Ctrl+D; Ctrl+Z on Windows), stores nothing and answers `cancelled` (exit code
  130). The command needs a terminal on stdin: when stdin is a pipe or a file it answers
  `invalid_arguments` (exit code 2) and you store credentials with a request file instead.
  When a Runpod key was stored and it is a "Read Only" key (see
  [`check_runpod_key`](#check_runpod_key)), the terminal also gets a notice of what it allows
  (watching the transcription) and what not (starting or stopping it, the cloud setup, deleting
  the backup volume); the key stays stored and the response is unchanged.

For example (the endpoint and the bucket typed, the access key ID, the secret and the Runpod key
skipped with Enter; a typed secret or Runpod key would not be shown):

```text
Type each credential and press Enter; the secret access key and the Runpod API key are not shown as you type.
Press Enter alone to keep what is stored.
R2 endpoint URL: https://0123456789abcdef.r2.cloudflarestorage.com
R2 bucket name: my-transcripts
R2 access key ID:
R2 secret access key:
Runpod API key:
```

A command line that is not valid (no command, a missing argument, an unknown option) does not print
the usage text: stdout gets an `invalid_arguments` response and the exit code is 2.

```sh
transcribe-ui run
```

```json
{
  "status": "error",
  "action": null,
  "error": {
    "code": "invalid_arguments",
    "message": "the following arguments are required: request",
    "details": {}
  }
}
```

## Requests and responses

A request is a JSON object with an `action` and the fields of that action. The
[request reference](#request-reference) lists them all. Unknown fields are refused, so a typo is
an error and not silently ignored.

```json
{"action": "get_app_info"}
```

Save it as `request.json` and run it:

```sh
transcribe-ui run request.json
```

```json
{
  "status": "ok",
  "action": "get_app_info",
  "app_version": "0.1.0",
  "contracts_schema_version": "1.1"
}
```

Whatever happens, stdout gets exactly one JSON document, indented, UTF-8, with `\n` line ends on
every system (`--help`, `--version` and `schema` print text instead). Nothing else is written to
stdout; log records and warnings go to the [log file](#files-and-logs).

**The request file** must be UTF-8. A UTF-8 byte order mark at its start is ignored. A UTF-16 file
(Windows PowerShell 5.1 writes one with `>` and `Out-File`) is refused with `invalid_request`
("The request must be UTF-8"). In PowerShell 5.1, write the file with
`Set-Content -Encoding utf8 request.json` (which adds the byte order mark, ignored as said) or
`[System.IO.File]::WriteAllText("$PWD\request.json", $json)` (a full path: .NET does not use
PowerShell's current folder). PowerShell 7 writes UTF-8 without a byte order mark by default, and
`-Encoding utf8` there writes none either. The command line reads a request file itself, so only
the file's encoding matters, not the console's.

**Saving the output on Windows.** The command line writes UTF-8 bytes. PowerShell (5.1 and 7)
decodes a program's output with `[Console]::OutputEncoding`, the console's code page unless it is
65001, so `>` or `| Out-File` would turn an accented path (`Árvíztűrő`) into other characters.
Run `[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()` first in each PowerShell
window, then save with `| Out-File -Encoding utf8`, for example
`transcribe-ui schema | Out-File -Encoding utf8 request.schema.json` (`>` in PowerShell 5.1 writes
UTF-16). In PowerShell 5.1, `-Encoding utf8` starts the file with a byte order mark (7 writes
none), and `Out-File` ends lines with CRLF: the command line accepts such a request file, but
other JSON readers may not (Python's `json.load` with `utf-8`, for example), so use
`-Encoding utf8NoBOM` in PowerShell 7, or cmd. In cmd, `>` saves the bytes as they are.

**Stdin**: `transcribe-ui run -` reads the request from stdin up to its end, with the same rules
as a file and the same response and exit code.

```sh
echo '{"action": "get_app_info"}' | transcribe-ui run -
```

Windows PowerShell 5.1 pipes text to a program in `$OutputEncoding`, which is ASCII by default
and turns every other character (an accented path) into `?` before the app sees it. There, run
`$OutputEncoding = [System.Text.UTF8Encoding]::new($false)` first, or use the file form, which is
the recommended one on 5.1. PowerShell 7 pipes UTF-8.

**The response** is one of three shapes, told apart by `status`. The exit code tells the shape
too (see [Exit codes](#exit-codes)).

- `ok` (exit code 0): the request was carried out. The document has `action` (the request's
  action) and the fields of that action's response, described in the
  [request reference](#request-reference).

- `needs_confirmation` (exit code 3): nothing was changed. The request would delete or start
  something, and you must say that you mean it. See [Confirmations](#confirmations).

```json
{
  "status": "needs_confirmation",
  "action": "delete_batch",
  "confirmations": [
    {
      "code": "delete_batch",
      "field": "confirm",
      "set_to": true,
      "message": "The batch and its 3 file(s) will be deleted from this computer's job list.",
      "details": {
        "batch_id": "batch_20261128_101500",
        "phase": "reviewing",
        "items": 3
      }
    }
  ]
}
```

- `error` (exit code 1, 2 or 130): the request failed. `action` is the request's action, or
  `null` when the request could not be read. `error.code` is a stable code to program against,
  `error.message` an English text for people and logs, and `error.details` holds the values
  the message mentions. For most codes nothing was changed. See [Error codes](#error-codes).

```json
{
  "status": "error",
  "action": "set_batch_hidden",
  "error": {
    "code": "wrong_phase",
    "message": "This is not possible in the batch's current phase.",
    "details": {
      "batch_id": "batch_20261128_101500",
      "phase": "reviewing",
      "allowed": ["cleaned", "downloaded"]
    }
  }
}
```

A request document that is not valid JSON, names an unknown action, has an unknown or missing
field or a value that breaks a rule, is answered with `invalid_request` and the exit code 2.
`error.details.problems` lists each problem with its `location` in the document, a `message` and a
`type`. The value you sent is never repeated, because it may be a credential.

```json
{
  "status": "error",
  "action": null,
  "error": {
    "code": "invalid_request",
    "message": "The request is not valid (1 problem(s)).",
    "details": {
      "problems": [
        {
          "location": ["store_credentials", "r2_bucket"],
          "message": "Value error, must be 3-63 lower-case letters, digits and hyphens, not starting or ending with a hyphen",
          "type": "value_error"
        }
      ]
    }
  }
}
```

A request is checked only against rules that do not depend on the computer, so a request that is
valid is valid everywhere. The settings only pre-fill the window's fields; the command line does
not read them, except the `language` for the help texts and the ffmpeg and ffprobe paths.

**Progress.** Long requests (a scan, the review probe, the upload, the download, a cloud cleanup,
the retry copy) report their progress on stderr, one line per event, flushed at once. By default
the line is a JSON object (NDJSON), which scripts can read:

```json
{"action":"review_batch","stage":"probe","completed":1,"total":3,"path":"/home/anna/media/Films/film.mkv"}
```

`stage` names the step (`scan`, `probe`, `upload_file`, `extract_subtitle`, `convert_audio`,
`copy_audio`, `upload_item`, `upload_bytes`, `download`, `delete_objects`), `completed` and `total` count what is done (`total` is `null` when it is not
known) and `path` is the file or folder the event is about (`null` when there is none). The
JSON is never translated. With `--progress text` each line is readable, in the language of the
`language` setting: the stage, the numbers as that language writes them, and the path, with
characters that are not printable (a line break, a terminal escape) shown escaped:

```text
Checking files 1/3: /home/anna/media/Films/film.mkv
Checking files 2/3: /home/anna/media/Interviews/interview-01.wav
Checking files 3/3: /home/anna/media/Interviews/interview-02.wav
```

**Cancel and resume.** Ctrl+C asks the running request to stop. It checks between items, saves what
is done, and answers with the error `cancelled` and the exit code 130. A second Ctrl+C stops the
process at once; every step can be repeated, so the saved state is consistent either way. Long
requests are resumable: sending the same request again continues from the saved state, for
example the upload after a stop, or a download that could not place some files.

## Confirmations

A request that deletes or replaces something you made, or that starts paid work, is not carried
out the first time. The response is `needs_confirmation` (exit code 3), nothing was changed, and
`confirmations` lists what has to be confirmed. Each entry has:

- `code`: a stable code of what is confirmed.
- `field`: the request field that confirms it.
- `set_to`: the value to put in that field: `true` for a flag, or the plan's fingerprint for
  `confirm_fingerprint`.
- `message` and `details`: what will happen, for people to read.

To confirm, send the same request again with every listed `field` set to its `set_to`. For
example, `delete_batch` without `confirm`:

```json
{"action": "delete_batch", "batch_id": "batch_20261128_101500"}
```

answers with the response above (exit code 3). The confirmed request is the same request with the
field added:

```json
{"action": "delete_batch", "batch_id": "batch_20261128_101500", "confirm": true}
```

```json
{
  "status": "ok",
  "action": "delete_batch",
  "batch_id": "batch_20261128_101500"
}
```

A response can list several confirmations (for example `cleanup_cloud` with the scope
`everything` asks for `confirm` and `confirm_not_downloaded`); set every field. The
`launch_worker` confirmation sets `confirm_fingerprint` to the fingerprint of the plan, so you
confirm exactly the plan you saw: if the work changed in the meantime, the fingerprint differs
and you are asked again with the new plan. The confirmation codes are given with their requests
in the [request reference](#request-reference).

## Exit codes

| Code | Meaning |
| ---- | ------- |
| 0 | The request succeeded (`status` is `ok`), or `--help`, `--version` or `schema` printed its text. |
| 1 | The backend answered with an error response (`status` is `error`): the request was valid but could not be carried out. |
| 2 | The request file or the command line is invalid and nothing was run: `invalid_request`, `request_unreadable` or `invalid_arguments`. |
| 3 | The request needs a confirmation (`status` is `needs_confirmation`); nothing was changed. |
| 130 | Cancelled with Ctrl+C (`cancelled`); what was done is saved. |

An unexpected failure of the program itself is answered with `internal_error` and the exit code
1; the details are in the [log file](#files-and-logs).

## A typical flow

This is the order a script follows from nothing to subtitles next to the media files. Every step
is one `transcribe-ui run` call (exit code 0 unless the step says otherwise); a step that
returns `needs_confirmation` is sent again with the confirmations set.

1. **Store the credentials**, once. Run `transcribe-ui credentials` at a terminal, or send
   [`store_credentials`](#store_credentials) from a file. On a system without a keyring (a
   Linux server, WSL) set the environment variables `R2_ENDPOINT_URL`, `R2_BUCKET`,
   `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` and `RUNPOD_API_KEY` instead; they are used for a
   credential that is not in the keyring. [`check_credentials`](#check_credentials) tries them
   against the services.
2. **Set up the cloud**, once and after a key change: [`setup_cloud`](#setup_cloud) creates the
   Runpod objects the worker needs. [`cloud_setup_status`](#cloud_setup_status) shows whether
   they are in order.
3. **Look at the folder** (optional): [`scan_tree`](#scan_tree) lists the media files and their
   subtitles; [`preview_selection`](#preview_selection) shows what a selection would pick.
4. **Create the batch**: [`create_batch`](#create_batch) with the folder, the selection
   operations and the target languages (and `careful` or `careful_paths` for files known to be
   hard to transcribe, below). If a selected file already has a subtitle in a target
   language, the answer is `needs_confirmation` (exit code 3) with `confirm_existing_languages`;
   send the request again with it set to `true`. Keep `batch.summary.batch_id`.
5. **Review**: [`start_review`](#start_review), then [`review_batch`](#review_batch), which
   probes the files with ffprobe. When `review.complete` is `true` the review is done; if not, the
   `review.unresolved` files need a choice: [`resolve_review`](#resolve_review) sets which audio
   track to transcribe, or to extract an embedded subtitle, per file and language (or
   [`exclude_items`](#exclude_items) removes a file).
6. **Upload**: [`run_upload`](#run_upload) converts the audio of the files and uploads it to R2.
   It can take a long time; send the same request again after a stop and it continues. The batch
   is `ready` when the response says `"outcome": "ready"`.
7. **Plan and start the worker**: [`plan_launch`](#plan_launch) shows the audio, the runtime limit,
   the GPUs (the cheapest is always used; add others with `gpu_types`) and the estimated cost,
   with a `fingerprint`. Then [`launch_worker`](#launch_worker) with the same `gpu_types` and
   `confirm_fingerprint` set to that fingerprint starts one worker for every waiting batch.
   (Without the fingerprint it answers `needs_confirmation` with the plan; confirming is the
   same request again. A GPU more than 30% dearer than the cheapest also asks for
   `confirm_gpu_cost`.)
8. **Wait for the results**: send [`refresh_status`](#refresh_status) from time to time (every
   few minutes). It follows the run, and reads the results from R2 as they appear. The batch is
   `transcribed` once `batches[].phase` says so. `awaiting_results` is `true` while some batch
   still waits.
9. **Place the subtitles**: [`plan_download`](#plan_download) shows where each subtitle would go
   (optional), then [`run_download`](#run_download) downloads and places them. If it asks to
   confirm replacing existing files, set `confirm_overwrite`. Jobs that failed or found no speech,
   and finished jobs whose text repeats itself (`careful_advised` in
   [`get_batch`](#get_batch)), can be retried in careful mode with
   [`create_retry_batch`](#create_retry_batch), which goes through steps 7 to 9 again (place the
   retried subtitles with `overwrite` to replace the earlier ones).
10. **Clean up the cloud**: [`cleanup_cloud`](#cleanup_cloud) with the scope `audio` or
    `everything` deletes what the batch left in R2 (it asks for `confirm`).

A script reads the exit code first:

```sh
transcribe-ui run request.json > response.json
case $? in
  0) echo "ok" ;;
  3) echo "needs confirmation: see the confirmations in response.json" ;;
  *) echo "failed: see error.code in response.json" ;;
esac
```

## Request reference

Every request has an `action`. A request is "no database" when it never opens the job database, so
the command line can run it while the window is open (see
[`api/routes.py`](../apps/desktop/src/transcribe_ui/api/routes.py) for the table); all the other
requests need the database and answer `app_busy` while another process, such as the window, uses
it. Requests that reach R2 or Runpod need their credentials and answer `credentials_missing`
(or `credentials_invalid`) without them; the examples below that do are shown with their answer
without credentials only where it matters.

Types: a path is a string, absolute where the field says so (on Windows write the backslashes
twice in JSON, `"C:\\Users\\anna\\Videos"`); a language is a Whisper language code such as
`en`, `hu`, `de` (the full set the app lists in [`get_settings`](#get_settings), not only the
enabled ones); `batch_id` looks like `batch_20261128_101500` (the creation time, with `_2`,
`_3` appended for two in the same second); item ids and run ids are 26-character ULIDs such as
`01M8EE0VG07JXP9GC4Z94AFJ15`.

The groups, in the order of the sections: information, settings, credentials, cloud setup, scan
and selection, batches, upload, the batch lists, worker runs, download, retry and cleanup.

### `get_app_info`

The version of the app and of the data contract (no database).

- Request fields: none besides `action`.
- Response: `app_version`, `contracts_schema_version`.

```json
{"action": "get_app_info"}
```

```json
{
  "status": "ok",
  "action": "get_app_info",
  "app_version": "0.1.0",
  "contracts_schema_version": "1.1"
}
```

### `get_third_party_notices`

The licence notices of the third-party software a release build bundles (no database).

- Request fields: none besides `action`.
- Response: `notices`, the text; `null` when you run from source, because only a release build
  bundles the software.

```json
{"action": "get_third_party_notices"}
```

### `get_settings`

The stored settings and every language Whisper can transcribe (no database). Without a settings
file the defaults are returned.

- Request fields: none besides `action`.
- Response: `settings`, the complete [`Settings` document](#update_settings); `languages`, every
  Whisper language sorted by `code`, each with its `name`, whether it is `enabled` in the
  settings and whether WhisperX has an `alignment` model for it (word-level timing).
- Notable errors: `settings_invalid` when the settings file cannot be read (use
  [`reset_settings`](#reset_settings) or save settings again).

```json
{"action": "get_settings"}
```

```jsonc
{
  "status": "ok",
  "action": "get_settings",
  "settings": {
    "enabled_languages": ["hu", "en"],
    "video_extensions": ["3gp", "avi", "…"],
    "audio_extensions": ["aac", "ac3", "…"],
    "include_hidden": false,
    "ffmpeg_path": null,
    "ffprobe_path": null,
    "placement": {
      "strategy": "next_to_media",
      "output_folder": null,
      "folder_count": 1,
      "overwrite": false
    },
    "language": "system",
    "appearance": "system",
    "tinted_backgrounds": true
  },
  "languages": [
    {"code": "af", "name": "Afrikaans", "enabled": false, "alignment": false},
    "… 99 more"
  ]
}
```

### `update_settings`

Replaces the stored settings (no database; if two programs save at once the last one wins). The
settings pre-fill the window's request fields; the command line does not read them except as
noted below.

The `settings` document is complete: **every field is required**, and a document with a field
missing is refused with `invalid_request`, so a field you forgot is never silently reset. The
recommended way is to run [`get_settings`](#get_settings), take its `settings`, change what you
want and send it back.

- Request fields: `settings`, an object with these fields, all required:
  - `enabled_languages`: the languages the window offers, in your order; at least one, each a
    Whisper language, none twice (default `["hu", "en"]`).
  - `video_extensions`: file extensions scans treat as video, lower case without the dot, 1 to
    16 letters or digits (default: `3gp avi flv m2ts m4v mkv mov mp4 mpeg mpg mts ogv ts vob webm
    wmv`).
  - `audio_extensions`: the same for audio (default: `aac ac3 aif aiff amr ape dts eac3 flac m4a
    m4b mka mp2 mp3 oga ogg opus wav wma wv`). No extension may be in both lists, and none may be
    a subtitle extension (`ass`, `srt`, `ssa`, `sub`, `vtt`).
  - `include_hidden`: whether scans include hidden and system files and folders (default
    `false`).
  - `ffmpeg_path`: an absolute path of an ffmpeg to use instead of the bundled one, or `null` for
    the bundled one. The command line uses it too.
  - `ffprobe_path`: the same for ffprobe.
  - `placement`: the placement choices a download is pre-filled with: `strategy` (see
    [`plan_download`](#plan_download), default `next_to_media`), `output_folder` (a path or
    `null`), `folder_count` (1 or more, default 1) and `overwrite` (default `false`).
  - `language`: the language of the app's own texts, `system` (the language of the operating
    system), `en` or `hu` (default `system`). The command line reads it for its help texts and
    the `--progress text` lines; the JSON is never translated.
  - `appearance`: the colour scheme of the window, `system` (the operating system's), `light` or
    `dark` (default `system`); the command line has none.
  - `tinted_backgrounds`: whether the window tints its backgrounds with the accent colour
    (default `true`).
- Response: the same as [`get_settings`](#get_settings): `settings` as stored now and `languages`.
- Notable errors: `invalid_request` for a field that breaks a rule, `settings_unwritable` when the
  file cannot be written.

```json
{
  "action": "update_settings",
  "settings": {
    "enabled_languages": ["en", "hu", "de"],
    "video_extensions": ["3gp", "avi", "flv", "m2ts", "m4v", "mkv", "mov", "mp4", "mpeg", "mpg", "mts", "ogv", "ts", "vob", "webm", "wmv"],
    "audio_extensions": ["aac", "ac3", "aif", "aiff", "amr", "ape", "dts", "eac3", "flac", "m4a", "m4b", "mka", "mp2", "mp3", "oga", "ogg", "opus", "wav", "wma", "wv"],
    "include_hidden": false,
    "ffmpeg_path": null,
    "ffprobe_path": null,
    "placement": {"strategy": "mirror", "output_folder": "/home/anna/subtitles", "folder_count": 1, "overwrite": false},
    "language": "system",
    "appearance": "system",
    "tinted_backgrounds": true
  }
}
```

### `reset_settings`

Replaces the stored settings with the defaults (no database). It also works when the settings file
cannot be read.

- Request fields: none besides `action`.
- Response: the same as [`get_settings`](#get_settings), with the default `settings`.

```json
{"action": "reset_settings"}
```

### `get_recent_folder`

Returns the folder last chosen to scan (no database): the folder of the last
[`scan_tree`](#scan_tree) sent with `remember` that succeeded, on this computer. A frontend opens
its folder picker there. The folder is kept in the data folder, apart from the settings.

- Request fields: none besides `action`.
- Response: `folder`, the folder, or `null` when none was kept or it is no folder any more (a
  deleted folder, an unplugged drive, a network share that cannot be reached).

```json
{"action": "get_recent_folder"}
```

### `store_credentials`

Stores credentials in the keyring (no database). Fields you leave out keep what is stored. The
values are never echoed in a response, a log or an error.

- Request fields (all optional, but at least one must be given):
  - `r2_endpoint_url`: the R2 S3 API endpoint, an `https` URL with a host name only, such as
    `https://<account>.r2.cloudflarestorage.com`.
  - `r2_bucket`: the bucket name, 3 to 63 lower-case letters, digits and hyphens, not starting or
    ending with a hyphen.
  - `r2_access_key_id`: the access key ID of the R2 API token.
  - `r2_secret_access_key`: the secret access key of the R2 API token.
  - `runpod_api_key`: the Runpod API key.
- Keys, the secret and the API key are ASCII without spaces or control characters, at most
  1024 characters, and not only `*` characters (a masked value pasted back).
- Response: `stored`, the names of the credentials that were stored.
- Notable errors: `keyring_unavailable` when the system has no keyring (the message names the
  environment variables to set instead), `keyring_failed` when the keyring refuses (locked), and
  `invalid_request` for a value that breaks a rule.

```json
{
  "action": "store_credentials",
  "r2_endpoint_url": "https://0123456789abcdef.r2.cloudflarestorage.com",
  "r2_bucket": "my-transcripts",
  "r2_access_key_id": "EXAMPLEACCESSKEYID",
  "r2_secret_access_key": "EXAMPLESECRETACCESSKEY",
  "runpod_api_key": "EXAMPLERUNPODAPIKEY"
}
```

```json
{
  "status": "ok",
  "action": "store_credentials",
  "stored": [
    "r2_endpoint_url",
    "r2_bucket",
    "r2_access_key_id",
    "r2_secret_access_key",
    "runpod_api_key"
  ]
}
```

### `credentials_status`

Which credentials are set and where from, never their values (no database).

- Request fields: none besides `action`.
- Response: `keyring` (`available`, `unavailable` when the system has none, or `failed`);
  `credentials`, one entry per credential with its `name`, the `environment_variable` used when
  the keyring has no entry, and `source` (`keyring`, `environment` or `missing`);
  `runpod_key_set` and `r2_set`, whether the Runpod key and every R2 credential count as set.

```json
{"action": "credentials_status"}
```

### `check_credentials`

Tries the credentials against the services: it lists the bucket on R2 and, on Runpod, probes
every permission the app needs with a harmless call. It changes nothing (no database).

- Request fields: optionally any of the credentials of [`store_credentials`](#store_credentials)
  (`r2_endpoint_url`, `r2_bucket`, `r2_access_key_id`, `r2_secret_access_key`,
  `runpod_api_key`), with the same rules. A credential given here is tried instead of the stored
  one, for this check only, and nothing is saved, so values can be tested before they are
  stored; one left out is taken from the keyring or the environment. A credential that is
  neither given nor stored makes its service's check `missing`, with `credentials_missing`
  naming it in `details.missing` (the window shows its field label).
- Response: `checks`, one per service (`r2`, `runpod`), each with `outcome` (`ok`, `read_only`,
  `missing` or `failed`), a `code` (`r2_check_passed`, `runpod_check_passed`,
  `runpod_key_read_only` for a "Read Only" Runpod key, see
  [`check_runpod_key`](#check_runpod_key), or the error's code), a
  `message` and the error's `details`. A failed check is reported here, not as an error response,
  so the exit code is 0. A Runpod key that lacks permissions fails with
  `runpod_key_missing_scope`, listing every missing one in `details.missing_scopes` (and the first
  in `details.scope`); a key refused for every permission fails with `runpod_key_refused` (it
  may be blocked, the account restricted, or it has no permission at all).

```json
{"action": "check_credentials"}
```

With typed values (here the endpoint and the bucket; the keys come from the keyring or the
environment, and in this example none are stored):

```json
{"action": "check_credentials", "r2_endpoint_url": "https://0123456789abcdef.r2.cloudflarestorage.com", "r2_bucket": "my-transcripts"}
```

```jsonc
{
  "status": "ok",
  "action": "check_credentials",
  "checks": [
    {
      "service": "r2",
      "outcome": "missing",
      "code": "credentials_missing",
      "message": "Credentials not set: r2_access_key_id, r2_secret_access_key. …",
      "details": {
        "missing": ["r2_access_key_id", "r2_secret_access_key"],
        "variables": ["R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"],
        "keyring": "unavailable"
      }
    },
    {"service": "runpod", "outcome": "missing", "code": "credentials_missing", "message": "…", "details": {"…": "…"}}
  ]
}
```

### `check_runpod_key`

Tells what the Runpod API key may do, probing every permission the app needs with a harmless
call. It changes nothing (no database).

- Request fields: `runpod_api_key` (optional): a key to probe instead of the stored one, with the
  rules of [`store_credentials`](#store_credentials); it is not stored.
- Response: `access`: `full` (every permission the app needs), `read_only` (a "Read Only" key:
  every read permission, no write permission) or `limited` (some permissions are missing);
  `missing_scopes`: the missing permissions, in the order the app lists them. With a read-only
  key this computer can watch the transcription (runs, cloud machines, progress, cost), and
  every Runpod write is refused with `runpod_key_read_only`: [`setup_cloud`](#setup_cloud),
  [`launch_worker`](#launch_worker), [`cancel_worker`](#cancel_worker),
  [`terminate_pod`](#terminate_pod), [`cancel_queued_pod`](#cancel_queued_pod) and
  [`delete_backup_volume`](#delete_backup_volume). R2 is not affected.
- Notable errors: `credentials_missing`, `runpod_key_rejected`, `runpod_key_refused` (every
  permission refused), `cloud_unreachable`.

```json
{"action": "check_runpod_key"}
```

```json
{
  "status": "ok",
  "action": "check_runpod_key",
  "access": "read_only",
  "missing_scopes": ["pods:write", "templates:write", "secrets:write", "volumes:write"]
}
```

### `setup_cloud`

Creates or updates, by their fixed names, the Runpod objects the worker needs: the Global Volume
`transcribe-ui-backups`, four secrets that hold the R2 credentials, and the worker template
(no database). It is idempotent: run it again after an interruption or after you change a
credential. Duplicate secrets and templates are deleted; it never deletes a Global Volume
([`delete_backup_volume`](#delete_backup_volume) does, on request), so duplicates stop the
request with `cloud_volume_duplicated` and you remove the ones you do not need in the Runpod
console. Needs all five credentials and a Runpod key with write permission.

- Request fields: none besides `action`.
- Response: `cloud_objects`, in setup order, each with `kind` (`global_volume`, `secret`,
  `template`), `name`, `object_id`, `outcome` (`created`, `updated`, `unchanged`) and
  `duplicates_removed`.
- Notable errors: `credentials_missing`, `runpod_key_rejected`, `runpod_key_missing_scope`,
  `runpod_key_read_only`, `cloud_unreachable`, `cloud_volume_duplicated`, `cloud_object_in_use`,
  `cloud_setup_interrupted` (run it again in a minute).

```json
{"action": "setup_cloud"}
```

```jsonc
{
  "status": "ok",
  "action": "setup_cloud",
  "cloud_objects": [
    {"kind": "global_volume", "name": "transcribe-ui-backups", "object_id": "gsb_7919", "outcome": "created", "duplicates_removed": 0},
    {"kind": "secret", "name": "transcribe_ui_r2_endpoint_url", "object_id": "sec7919", "outcome": "created", "duplicates_removed": 0},
    "… 3 more secrets",
    {"kind": "template", "name": "transcribe-ui-worker-schema-1-claim", "object_id": "tpl7919", "outcome": "created", "duplicates_removed": 0}
  ]
}
```

### `cloud_setup_status`

Reports whether the Runpod objects of the setup are in order, without changing anything (no
database). It needs the Runpod API key.

- Request fields: none besides `action`.
- Response: `ready`, `true` when every object is `ok`; `worker_image`, the worker image the
  template has to pin; `cloud_objects`, each with `kind`, `name`, `state` (`ok`, `missing`,
  `outdated`, `duplicated`), `object_id` and `outdated_fields` (field names, never values).

```json
{"action": "cloud_setup_status"}
```

```jsonc
{
  "status": "ok",
  "action": "cloud_setup_status",
  "ready": false,
  "worker_image": "markfazekasgh/transcribe-ui-worker:schema-1-claim",
  "cloud_objects": [
    {"kind": "global_volume", "name": "transcribe-ui-backups", "state": "missing", "object_id": null, "outdated_fields": []},
    "… 5 more"
  ]
}
```

### `scan_tree`

Lists the media files below a folder, with their sidecar subtitles. It changes nothing (with
`remember`, it keeps the folder as the one last chosen) and never runs ffprobe, so even a large tree lists quickly (no database).

#### Scan options

The scan options are the fields of `scan_tree`, and the `scan` object of
[`preview_selection`](#preview_selection), [`create_batch`](#create_batch) and
[`edit_batch`](#edit_batch):

- `root`: absolute path of the folder to scan (required). It must exist and be a folder.
- `video_extensions`: extensions treated as video (default: the video extensions of
  [`update_settings`](#update_settings)).
- `audio_extensions`: extensions treated as audio (default: the audio extensions there). The same
  rules apply: lower case without the dot, no extension in both lists, none a subtitle extension.
- `include_hidden`: also scan hidden and system files and folders (default `false`).

Symbolic links and junctions are skipped (and reported as a warning). A subtitle file next to a
media file (`srt`, `vtt`, `ass`, `ssa`, `sub`) belongs to it by name: `film.en.srt` belongs to
`film.mkv`, with the language read from the name (`language` is `null` when it cannot be
recognised) and `forced` set for a forced subtitle.

- Request fields: `root`, `video_extensions`, `audio_extensions`, `include_hidden`, as above, and
  `remember` (default `false`): once the scan succeeded, keep `root` as the folder last chosen
  ([`get_recent_folder`](#get_recent_folder)); that is the one thing `scan_tree` writes. The GUI
  sends it for a folder the user chose.
- Response: `scan_id`; `root` and `path_flavor` (`posix` or `windows`); `folders`, in depth-first
  order, each with `name`, `path` and the index of its `parent` (the root has index 0 and parent
  `null`; folders without media files are left out); `files`, grouped by folder, each with `name`,
  `path`, the index of its `folder`, `kind` (`audio` or `video`), `size_bytes`, `mtime_ns` and its
  `subtitles`; `counts` (`folders`, `video_files`, `audio_files`, `subtitle_files`); `warnings`,
  each with a `code` (`invalid_name`, `link_skipped`, `unreadable`, `too_deep`), a `path` and a
  `message`.
- Notable errors: `root_not_absolute`, `root_not_found`, `root_not_a_folder`, `root_unreadable`.

```json
{"action": "scan_tree", "root": "/home/anna/media"}
```

```jsonc
{
  "status": "ok",
  "action": "scan_tree",
  "scan_id": "01M8J4DF9P8E8K295N8TP60ETC",
  "root": "/home/anna/media",
  "path_flavor": "posix",
  "folders": [
    {"name": "media", "path": "/home/anna/media", "parent": null},
    {"name": "Films", "path": "/home/anna/media/Films", "parent": 0},
    {"name": "Interviews", "path": "/home/anna/media/Interviews", "parent": 0}
  ],
  "files": [
    {
      "name": "film.mkv",
      "path": "/home/anna/media/Films/film.mkv",
      "folder": 1,
      "kind": "video",
      "size_bytes": 39113,
      "mtime_ns": 1795904909094998921,
      "subtitles": []
    },
    {
      "name": "interview-01.wav",
      "path": "/home/anna/media/Interviews/interview-01.wav",
      "folder": 2,
      "kind": "audio",
      "size_bytes": 64044,
      "mtime_ns": 1795904909102198921,
      "subtitles": [
        {
          "name": "interview-01.en.srt",
          "path": "/home/anna/media/Interviews/interview-01.en.srt",
          "extension": "srt",
          "language": "en",
          "forced": false
        }
      ]
    },
    "… 1 more"
  ],
  "counts": {"folders": 3, "video_files": 1, "audio_files": 2, "subtitle_files": 1},
  "warnings": []
}
```

### `preview_selection`

Scans, then applies the selection operations in order and returns the selected files. It changes
nothing (no database).

#### Selection operations

A selection is an ordered list of operations on the scanned tree; each one includes or excludes
the media files at or below a path, and later operations override earlier ones. With no
operation nothing is selected. An operation has:

- `operation`: `include` or `exclude` (required).
- `path`: an absolute path of a folder or a file inside the scan root (required). A path outside
  the root, relative, or with `..` is refused with `path_outside_root`; a path with no media file
  at or below it gives the warning `no_media_at_path`.
- `filters`: only the files that match every given part are affected (default: all files):
  - `media_kind`: `any` (default), `audio` or `video`.
  - `subtitles`: an object with `languages` (at least one Whisper language) and a `rule`:
    `all` (the file has a subtitle in every language), `any` (in at least one) or `missing_one`
    (lacks at least one). Only sidecar subtitles that are not forced count.
  - `name`: an object with `match` (`starts_with`, `ends_with`, `contains` or `regex`) and `text`
    (1 to 1000 characters; a regular expression at most 200). The name is the file name
    without its extension, compared ignoring case.

- Request fields: `scan`, the [scan options](#scan-options) (required); `scan_id`, to reuse a scan
  of the same options that this process still keeps (a command-line process starts empty, so it
  always scans again); `operations`, the list above (default: none).
- Response: `scan_id`, `root`, `path_flavor`; `files`, the selected files in scan order, each with
  `name`, `path`, `kind`, `size_bytes`, `subtitle_languages`, `forced_subtitle_languages` and
  `unknown_language_subtitles`; `folders`, each folder with a selected file below it, with its
  `path` and `state` (`all` or `partial`); `counts` (`files`, `video_files`, `audio_files`,
  `size_bytes`); `warnings`.
- Notable errors: the scan's, and `invalid_request` for a filter that breaks a rule (a regular
  expression that does not compile, an unknown language).

```json
{
  "action": "preview_selection",
  "scan": {"root": "/home/anna/media"},
  "operations": [
    {
      "operation": "include",
      "path": "/home/anna/media",
      "filters": {"subtitles": {"languages": ["en"], "rule": "missing_one"}}
    }
  ]
}
```

```jsonc
{
  "status": "ok",
  "action": "preview_selection",
  "scan_id": "01M8J4DG68FPYNRPFAM9R3WYQM",
  "root": "/home/anna/media",
  "path_flavor": "posix",
  "files": [
    {
      "name": "film.mkv",
      "path": "/home/anna/media/Films/film.mkv",
      "kind": "video",
      "size_bytes": 39113,
      "subtitle_languages": [],
      "forced_subtitle_languages": [],
      "unknown_language_subtitles": 0
    },
    "… 1 more"
  ],
  "folders": [
    {"path": "/home/anna/media", "state": "partial"},
    {"path": "/home/anna/media/Films", "state": "all"},
    {"path": "/home/anna/media/Interviews", "state": "partial"}
  ],
  "counts": {"files": 2, "video_files": 1, "audio_files": 1, "size_bytes": 103157},
  "warnings": []
}
```

### `create_batch`

Stores a new batch in the phase `composing` from a selection: the files the operations select,
each with the target languages. Nothing is uploaded yet. The request alone decides the selection
(the backend scans for itself). Needs the database.

#### Batch selection

The selection fields of `create_batch` and [`edit_batch`](#edit_batch):

- `scan`: the [scan options](#scan-options) (required).
- `scan_id`: reuse a kept scan, as in [`preview_selection`](#preview_selection) (optional).
- `operations`: the [selection operations](#selection-operations), at least one (required).
- `languages`: the target languages of every selected file, at least one, none twice (required).
- `item_languages`: other target languages for single files (default: none). Each entry has
  `path`, the file's path as the scan reported it, or any spelling of it that names the same file
  on this system (on Windows another case or separator), and `languages`, at least one language,
  none twice. A path that is not in the selection is refused with `path_not_selected`. The
  batch's `composition` keeps the paths as the scan spells them.
- `careful`: transcribe every selected file in careful mode (default `false`).
- `careful_paths`: single files to transcribe in careful mode (default: none), each path as the
  scan reported it or another spelling of it (as for `item_languages`), none twice; a path that is
  not in the selection is refused with `path_not_selected`. The batch's `composition` keeps them
  as the scan spells them.
- `confirm_existing_languages`: create jobs also for languages a file already has a (not forced)
  sidecar subtitle in (default `false`; without it such a request needs a confirmation).

Careful mode decodes more strictly (beam search, temperature fallback, a stricter voice
detection), so it repeats and makes up less over music, noise and long silences, but it takes
about three times the GPU time and cost; [`plan_launch`](#plan_launch) counts a careful job three
times. Normal mode is the default and right for most files; use careful mode for files known to
be hard, or the ones a finished batch advises (`careful_advised`, [`get_batch`](#get_batch)).

- Request fields: the batch selection above; `name`, the batch's name (default: empty, which gives
  the default name, the scan folder's name after the creation date: `20261127_Videos`; see
  [`rename_batch`](#rename_batch)).
- Response: `batch`, a batch with its `summary` (`batch_id`, `name`, `phase`, counts, `languages`,
  `stage`, `labels`, and `actions`, the batch requests that are possible now), `scan_root`,
  `path_flavor`, `composition` (the selection, which can be sent back as `edit_batch`) and
  `items`, each file with its `item_id`, `path`, `name`, `kind`, `phase` and its `jobs` (one per
  language, with `language`, `kind`, `mode`, `track_index`, `stream_index`, `status`, ...);
  `warnings`, the scan's.
- Confirmations: `existing_languages` (field `confirm_existing_languages`, `set_to` `true`):
  `details.files` lists the files and their languages.
- Notable errors: `nothing_selected`, `path_not_selected` (`details.field`, `item_languages` or
  `careful_paths`, and `details.index`, the entry), the scan's errors.

```json
{
  "action": "create_batch",
  "scan": {"root": "/home/anna/media"},
  "operations": [{"operation": "include", "path": "/home/anna/media"}],
  "languages": ["en", "hu"],
  "item_languages": [{"path": "/home/anna/media/Interviews/interview-02.wav", "languages": ["hu"]}],
  "confirm_existing_languages": true
}
```

```jsonc
{
  "status": "ok",
  "action": "create_batch",
  "batch": {
    "summary": {
      "batch_id": "batch_20261128_101500",
      "phase": "composing",
      "created_at": "2026-11-28T10:15:00.123456Z",
      "updated_at": "2026-11-28T10:15:00.123456Z",
      "items": 3,
      "jobs": 5,
      "languages": ["en", "hu"],
      "hidden": false,
      "audio_deleted": false,
      "adopted": false,
      "cleanup_pending": null,
      "extract_only": false,
      "stage": "files",
      "labels": [],
      "actions": ["edit_batch", "start_review", "delete_batch"]
    },
    "scan_root": "/home/anna/media",
    "path_flavor": "posix",
    "composition": {"scan": {"…": "…"}, "operations": ["…"], "languages": ["en", "hu"], "item_languages": ["…"], "careful": false, "careful_paths": []},
    "items": [
      {
        "item_id": "01M8EE0VG07JXP9GC4Z94AFJ15",
        "path": "/home/anna/media/Films/film.mkv",
        "name": "film.mkv",
        "kind": "video",
        "size_bytes": 39113,
        "phase": "composing",
        "subtitle_languages": [],
        "problem": null,
        "jobs": [
          {"language": "en", "kind": "transcribe", "mode": "normal", "track_index": null, "stream_index": null, "status": "pending", "resolved": false, "result_error": null, "result_error_code": null, "flagged": false, "repeats": [], "compression_ratio": null, "careful_advised": false},
          {"language": "hu", "kind": "transcribe", "mode": "normal", "track_index": null, "stream_index": null, "status": "pending", "resolved": false, "result_error": null, "result_error_code": null, "flagged": false, "repeats": [], "compression_ratio": null, "careful_advised": false}
        ]
      },
      "… 2 more"
    ],
    "careful_advised_jobs": 0
  },
  "warnings": []
}
```

### `edit_batch`

Replaces the selection of a batch in the phase `composing` or `reviewing` (not once the upload
has started). Needs the database. A batch in `reviewing` goes back to `composing` (its `stage` is
`files` again), so send [`start_review`](#start_review) and [`review_batch`](#review_batch) to
check it again. What was already decided is kept: a file still selected keeps its `item_id`, its
probe and, for each target language it still has, its choice (transcribe or extract, the track
or stream), in the mode the request now asks for (`careful`, `careful_paths`); a new language of
such a file is pre-selected from its probe, a dropped language loses its job, files no longer
selected are removed and newly selected files are added. A kept file that probes the same in the
next check keeps its choices; one that changed is pre-selected again. Files excluded in the
check (`exclude_items`) are still in the stored `composition`, so sending it back unchanged
selects them again: they come back as new items, checked and pre-selected afresh. While another
request works on the batch (the check, the upload), the edit gets `batch_busy` and nothing
changes.

- Request fields: `batch_id` (required), and the [batch selection](#batch-selection): `scan`,
  `scan_id`, `operations`, `languages`, `item_languages`, `careful`, `careful_paths`,
  `confirm_existing_languages`.
- Response: the same as [`create_batch`](#create_batch).
- Confirmations: `existing_languages`, as in `create_batch`.
- Notable errors: `batch_not_found`, `wrong_phase` (the batch is no longer `composing` or
  `reviewing`; nothing was changed), `batch_busy`, `nothing_selected`, `path_not_selected`.

```json
{
  "action": "edit_batch",
  "batch_id": "batch_20261128_101500",
  "scan": {"root": "/home/anna/media"},
  "operations": [{"operation": "include", "path": "/home/anna/media"}],
  "languages": ["en", "hu", "de"],
  "item_languages": [{"path": "/home/anna/media/Interviews/interview-02.wav", "languages": ["hu"]}],
  "confirm_existing_languages": true
}
```

### `start_review`

Moves a batch from `composing` to `reviewing`. Needs the database.

- Request fields: `batch_id` (required).
- Response: `batch`, the batch's summary, now in the phase `reviewing`.
- Notable errors: `batch_not_found`, `wrong_phase`.

```json
{"action": "start_review", "batch_id": "batch_20261128_101500"}
```

### `review_batch`

Probes the files that wait for review with ffprobe, then returns the review views. Needs the
database and ffprobe (bundled with the release builds). It reports progress (`probe`).

- Request fields: `batch_id` (required); `filters`, narrowing the views (default: no filter):
  `languages` (only jobs of these languages; all when empty) and `folder` (only files at or
  below this folder, or `null`).
- Response: `review`, with `batch_id`, `phase`, `items_in_review`, `items_unresolved` and
  `complete` (every file is resolved, so the upload can start); `subtitle_view`, the files with
  embedded subtitles, and `track_view`, the video files with several audio tracks, each with its
  `audio_tracks`, `subtitle_streams`, `jobs` and the `suggestions` the app would choose (the
  audio track tagged with the language, else the default one, else the first); `unresolved`, the
  files that still need a probe, a choice or to be excluded.
- Notable errors: `batch_not_found`, `wrong_phase`, `media_tool_not_found`, `media_tool_failed`,
  `batch_busy`.

```json
{
  "action": "review_batch",
  "batch_id": "batch_20261128_101500",
  "filters": {"languages": ["en", "hu"], "folder": "/home/anna/media/Films"}
}
```

```jsonc
{
  "status": "ok",
  "action": "review_batch",
  "review": {
    "batch_id": "batch_20261128_101500",
    "phase": "reviewing",
    "items_in_review": 3,
    "items_unresolved": 0,
    "complete": true,
    "subtitle_view": [
      {
        "item_id": "01M8EE0VG07JXP9GC4Z94AFJ15",
        "path": "/home/anna/media/Films/film.mkv",
        "name": "film.mkv",
        "kind": "video",
        "phase": "reviewed",
        "problem": null,
        "audio_tracks": [
          {"index": 0, "codec": "aac", "language": "hun", "title": null, "default": true, "channels": 1},
          {"index": 1, "codec": "aac", "language": "eng", "title": null, "default": false, "channels": 1}
        ],
        "subtitle_streams": [
          {"index": 0, "codec": "subrip", "kind": "text", "language": "eng", "title": null, "default": false, "forced": false}
        ],
        "jobs": ["…"],
        "suggestions": [
          {"language": "en", "track_index": 1, "stream_index": 0},
          {"language": "hu", "track_index": 0, "stream_index": null}
        ]
      }
    ],
    "track_view": ["…"],
    "unresolved": []
  }
}
```

### `resolve_review`

Sets the choices of jobs in review: all the choices are applied, or none. Needs the database.

- Request fields: `batch_id` (required); `choices`, at least one, each an item and language at
  most once. A choice has a `kind`:
  - `transcribe`: transcribe the file into the job's language from one audio track. Fields:
    `item_id`, `language`, `track_index` (the audio track of a video file; leave it out or `null`
    for an audio file, which is uploaded as it is).
  - `extract`: use an embedded text subtitle stream as the job's subtitle. Fields: `item_id`,
    `language`, `stream_index`. Picture-based subtitles (PGS, VobSub) cannot be extracted as
    text; they can only be transcribed.
- Response: `review`, as in [`review_batch`](#review_batch).
- Notable errors: `choice_invalid` (a choice does not fit its file; `details.reason` says why),
  `wrong_phase`, `batch_busy`.

```json
{
  "action": "resolve_review",
  "batch_id": "batch_20261128_101500",
  "choices": [
    {"kind": "extract", "item_id": "01M8EE0VG07JXP9GC4Z94AFJ15", "language": "en", "stream_index": 0},
    {"kind": "transcribe", "item_id": "01M8EE0VG07JXP9GC4Z94AFJ15", "language": "hu", "track_index": 0}
  ]
}
```

### `exclude_items`

Removes files from a batch in `reviewing` or `uploading`, deleting their audio that was already
uploaded. The last file of a batch cannot be removed (`last_item`); delete the batch instead.
Needs the database and, when audio was uploaded, R2.

- Request fields: `batch_id` (required); `item_ids`, the items to remove, at least one, none
  twice; `confirm` (default `false`).
- Response: `batch`, the batch with its items; `deleted_objects`, the audio objects deleted;
  `withdrawal_pending`, `true` when a leftover manifest could not be withdrawn from R2 yet (the
  next exclusion, review or `run_upload` finishes it).
- Confirmations: `exclude_items` (field `confirm`, `set_to` `true`): `details.items` is the
  number of files and `details.deletes_uploaded_audio` says whether uploaded audio goes too.
- Notable errors: `batch_not_found`, `wrong_phase`, `item_not_found`, `last_item`.

```json
{
  "action": "exclude_items",
  "batch_id": "batch_20261128_101500",
  "item_ids": ["01M8EE0VG05AY2BAYRKFB7WKCJ"],
  "confirm": true
}
```

### `delete_batch`

Deletes a batch in `composing` or `reviewing` from this computer's job list; nothing of it is in
the cloud yet. Needs the database.

- Request fields: `batch_id` (required); `confirm` (default `false`).
- Response: `batch_id`.
- Confirmations: `delete_batch` (field `confirm`, `set_to` `true`), as in
  [Confirmations](#confirmations).
- Notable errors: `batch_not_found`, `wrong_phase`.

```json
{"action": "delete_batch", "batch_id": "batch_20261128_101500", "confirm": true}
```

### `run_upload`

Starts or resumes a batch's upload: it extracts the embedded subtitles chosen for extraction,
converts the audio of each file with ffmpeg, uploads it to R2, verifies it, and at the end
publishes the batch's manifest, which makes the batch `ready` for the worker. It reports progress
per file: `upload_file` when a file starts (`completed` = the files done before it, `total`,
`path`), then its phases, `extract_subtitle` (an embedded subtitle), `convert_audio` (its audio
is converted; no total yet) or `copy_audio` (a retry copies the audio in the cloud), and
`upload_bytes` (the bytes sent of the current object), and `upload_item` when the file is done. Send the same request again to resume after a stop or a failure;
an interrupted file is uploaded again from its start. A file that changed since the review goes
back to review. Needs the database, R2 and ffmpeg.

- Request fields: `batch_id` (required).
- Response: `batch`, the summary; `outcome`: `ready` (the manifest is published),
  `transcribed` (a batch with only extracted subtitles needs no cloud run) or `items_in_review`
  (some files wait for review; their ids are in `items_in_review`); `uploaded_objects`;
  `extracted_subtitles`; `deleted_objects`, objects of an earlier interrupted attempt that were
  removed; `sweep_skipped`.
- Notable errors: `credentials_missing`, `review_incomplete`, `wrong_phase`,
  `audio_unusable`, `source_unreadable`, `upload_unverified`, `batch_id_taken`, `r2_*`
  (see [Error codes](#error-codes)), `cancelled`.

```json
{"action": "run_upload", "batch_id": "batch_20261128_101500"}
```

```jsonc
{
  "status": "ok",
  "action": "run_upload",
  "batch": {"batch_id": "batch_20261128_101500", "phase": "ready", "stage": "transcription", "…": "…"},
  "outcome": "ready",
  "items_in_review": [],
  "uploaded_objects": 3,
  "extracted_subtitles": 0,
  "deleted_objects": 0,
  "sweep_skipped": false
}
```

### `list_batches`

Lists the batches of this computer, newest first. Needs the database.

- Request fields: `include_hidden`: also list batches you hid (default `false`).
- Response: `batches`, each a summary: `batch_id`, `name` (the batch's name: the one given, or
  the default `YYYYMMDD_<folder>`), `phase` (`composing`, `reviewing`,
  `uploading`, `ready`, `transcribed`, `downloaded`, `cleaned`), `created_at`, `updated_at`, the
  counts `items` and `jobs`, `languages`, `hidden`, `audio_deleted`, `adopted`,
  `cleanup_pending`, `extract_only`, `stage` (`files`, `check`, `upload`, `transcription`,
  `download`, `done`: the step of the guided flow; `check` for `reviewing`, and for `uploading`
  while the upload sent files back to review; `upload` for the rest of `uploading`), `labels` and `actions` (the batch requests that are possible now).

```json
{"action": "list_batches", "include_hidden": false}
```

### `get_batch`

Returns one batch with its items and jobs. Needs the database.

- Request fields: `batch_id` (required).
- Response: `batch`, as in [`create_batch`](#create_batch): `summary`, `scan_root`,
  `path_flavor`, `composition` and `items` with the state of every job (`status` `pending`,
  `ok`, `no_speech` or `failed`; `result_error` when it failed; `flagged` for a job that failed or
  found no speech) and `careful_advised_jobs`.
- Careful advice: the worker reports what repeats in each transcript, and every job shows what
  of it may be a transcription error: `repeats`, each repeat that reaches a threshold (`kind`
  `words` or `segments`, `text`, `words`, `count` in a row, `start_s`), most repetitions first:
  one word 8 or more times in a row, a phrase of 2 to 6 words 5 or more times, or the same
  segment 4 or more times; and `compression_ratio` when the text compresses more than 2.4 times
  (it repeats itself). A finished `ok` job in normal mode with either is `careful_advised`: it
  may be better in careful mode (it can also be real speech), and
  [`create_retry_batch`](#create_retry_batch) takes it. Such a batch has the label
  `careful_advised`. A job a retry batch already retries is not advised again.
- Notable errors: `batch_not_found`.

```json
{"action": "get_batch", "batch_id": "batch_20261128_101500"}
```

### `set_batch_hidden`

Hides a finished batch from the default list, or shows any batch again. Needs the database.

- Request fields: `batch_id` (required); `hidden`, `true` to hide, `false` to show (required).
- Response: `batch`, the summary.
- Notable errors: `wrong_phase` when hiding a batch that is not `downloaded` or `cleaned`
  (`details.allowed`); a batch another computer removed from the cloud can be hidden in any
  phase. Showing a batch again works in every phase.

```json
{"action": "set_batch_hidden", "batch_id": "batch_20261128_101500", "hidden": true}
```

### `rename_batch`

Gives a batch a name, shown instead of its id (the GUI's jobs list and job page). Works in every
phase, also while the batch is uploading or downloading. Needs the database.

- Request fields: `batch_id` (required); `name` (required): one line of at most 80 characters,
  the spaces around it dropped; an empty name gives the batch its default name back, the scan
  folder's name after the creation date (`20261127_Videos`; a drive or share root gives its
  letter or name).
- Response: `batch`, the summary with its new `name`.
- Notable errors: `invalid_request` for a name over 80 characters, or with a control character
  (a line break, a tab), a line or paragraph separator, or a bidirectional control (directional
  marks, embedding, override and isolate controls); zero-width joiners are allowed;
  `batch_not_found`.

```json
{"action": "rename_batch", "batch_id": "batch_20261128_101500", "name": "Holiday 2025"}
```

### `list_cloud_batches`

Lists every batch in the cloud (R2 only): this computer's and other computers' that share the
bucket. Needs the database and R2.

- Request fields: none besides `action`.
- Response: `batches`, by batch id, each with `batch_id`, `known` (`false`: another computer's),
  `files`, `jobs`, `done_jobs` (jobs with a result), `audio_s` and `state` (`waiting`,
  `transcribing`, `transcribed`).

```json
{"action": "list_cloud_batches"}
```

### `adopt_cloud_batch`

Adds another computer's batch from the cloud to this computer's batches, so its subtitles can be
downloaded here. The batch is recorded as `ready`; retry, the audio cleanup and extracted
subtitles do not apply to it. Needs the database and R2.

- Request fields: `batch_id` (required), the id [`list_cloud_batches`](#list_cloud_batches) shows;
  `confirm` (default `false`).
- Response: `batch`, the summary of the adopted batch.
- Confirmations: `adopt_cloud_batch` (field `confirm`, `set_to` `true`): `details.files` lists
  the files.
- Notable errors: `batch_exists` (this computer has a batch with that id),
  `manifest_unreadable`, `manifest_path_invalid`, `credentials_missing`.

```json
{"action": "adopt_cloud_batch", "batch_id": "batch_20261101_090000", "confirm": true}
```

### `get_recent_gpus`

Returns the GPUs checked at the last start on this computer (no database): the `gpu_types` of the
last [`launch_worker`](#launch_worker) sent with `remember` that answered with a run (whatever its
`outcome`), the cheapest included, in that plan's order. Ids that are no longer candidates are
left out. A frontend opens its start with them checked; a script that wants the same GPUs as last
time passes them as `gpu_types` (a request without `gpu_types` always means the cheapest only).
The ids are kept in the data folder (`recent_gpus.json`), apart from the settings.

- Request fields: none besides `action`.
- Response: `gpu_types`, the GPU type ids (an empty list when none were kept or the file cannot be
  read).

```json
{"action": "get_recent_gpus"}
```

### `plan_launch`

Shows what a worker started now would process, its runtime limit, the GPUs it may start on and
its estimated cost. It changes nothing. Needs the database, R2 and the Runpod key (it reads the
Runpod price list).

The worker runs on one of seven GPU types on Runpod's Secure Cloud ([GPU speeds and
costs](gpus.md)). The plan lists all seven, ordered by what 100 hours of audio costs on each, the
cheapest first. The cheapest is always used; you choose the others with `gpu_types`. The machine
starts on the first checked GPU, from the top, that is free; if none is, Runpod waits for the
cheapest (the wait you give [`launch_worker`](#launch_worker)).

- Request fields: `test_mode`: a test run with a runtime limit of 2 hours and the machine kept
  until then (default `false`); `gpu_types`: the GPU type ids to use besides the cheapest (it may
  be named too; the order and repeats do not matter; default: none, so the cheapest only). An id
  that is not one of the seven is refused with `gpu_type_unknown`.
- Response: `plan`: `scope`, every batch the next run would process (`batches`, each with
  `batch_id`, whether this computer knows it as `known`, its `name` as the batch list shows it
  (`null` for a batch of another computer, whose name is not known here), its `files`, its `pending_jobs` and
  `pending_duration_s`), the manifests the worker cannot read (`unreadable`), the totals
  `pending_jobs` and `pending_duration_s`, and the scope's `fingerprint`; `test_mode`;
  `weighted_duration_s`; `max_runtime_s`; `cost`, the estimated cost range across the checked GPUs
  (`low_usd`, the least of their lows, and `high_usd`, the largest of their highs;
  `price_per_hour_usd`, the cheapest's; `price_source` `catalog`, or `fallback` when any checked
  GPU's price is not from the Runpod price list, with the `note` naming them); `gpu_options`,
  every GPU in the order above, each with `gpu_type_id`, `name`, `vram_gb`,
  `price_per_hour_usd`, `price_source`, `speed_factor` (relative to the RTX A5000) and
  `speed_source` (`measured`: this app's runs; `article`: Runpod's measurements; `derived`: a
  rough estimate from similar GPUs), `per_hundred_hours_usd` (what 100 h of audio costs on it on
  average: one typical start-up and 100 h at the typical pace), `cost_ratio` (that figure over the
  cheapest's, rounded), `extra_percent` (how many percent above the cheapest, rounded up),
  `above_cost_ratio` (more than 30% above the cheapest: a launch with it
  checked asks first), `cost` (the estimated cost range of these jobs on that GPU), `checked` and
  `required` (true for the cheapest only); `wait`, the bounds of the wait for a machine in seconds
  (`default_s`, `min_s`, `max_s`); and `fingerprint`, the value to give as `confirm_fingerprint`
  to [`launch_worker`](#launch_worker) (it covers the checked GPUs and their order too).
- Notable errors: `gpu_type_unknown` (`details.unknown`, `details.candidates`),
  `credentials_missing`, `cleanup_pending` (an interrupted cleanup must be repeated first;
  `details.batches` lists them, each `{batch_id, name}`), `cloud_unreachable`.

```json
{"action": "plan_launch", "test_mode": false}
```

```jsonc
{
  "status": "ok",
  "action": "plan_launch",
  "plan": {
    "scope": {
      "batches": [
        {
          "batch_id": "batch_20261128_101500",
          "known": true,
          "name": "20261128_media",
          "files": 3,
          "pending_jobs": [
            {"item_id": "01M8EE0VG0HA1MTS2ZMV8KRM9T", "language": "en", "mode": "normal", "duration_s": 60.0},
            "… 5 more"
          ],
          "pending_duration_s": 11040.0
        }
      ],
      "unreadable": [],
      "pending_jobs": 6,
      "pending_duration_s": 11040.0,
      "fingerprint": "8761016f0fd13a1f73b8087ada14638ac936b9f644e6e6347fce7640f32fab3e"
    },
    "test_mode": false,
    "weighted_duration_s": 11040.0,
    "max_runtime_s": 5976,
    "cost": {"low_usd": 0.05, "high_usd": 0.17, "price_per_hour_usd": 0.25, "price_source": "catalog", "note": null},
    "gpu_options": [
      {
        "gpu_type_id": "NVIDIA RTX A4500",
        "name": "RTX A4500",
        "vram_gb": 20,
        "price_per_hour_usd": 0.25,
        "price_source": "catalog",
        "speed_factor": 0.93,
        "speed_source": "derived",
        "per_hundred_hours_usd": 0.836,
        "cost_ratio": 1.0,
        "extra_percent": 0,
        "above_cost_ratio": false,
        "cost": {"low_usd": 0.05, "high_usd": 0.17, "price_per_hour_usd": 0.25, "price_source": "catalog", "note": null},
        "checked": true,
        "required": true
      },
      "… 6 more"
    ],
    "fingerprint": "55b28396774f17ecc66c6967828be39f5a70590a6d506fe821c70a549d7d7916",
    "wait": {"default_s": 3600, "min_s": 300, "max_s": 86400}
  }
}
```

### `launch_worker`

Starts one worker on Runpod for every batch that waits for transcription. This starts paid work,
so it needs the fingerprint of the plan you confirmed. One worker runs at a time: while a run
is active the request is refused with `run_active`. Needs the database, R2, the Runpod key and
the cloud setup ([`setup_cloud`](#setup_cloud)).

A Runpod pod request takes one GPU type, so the start sends one request per checked GPU, in the
plan's order: each checked GPU at once (only when more than one is checked), then the cheapest
again, waiting for a machine (`wait_s`). The first that gets a machine ends the sequence. A GPU
with no free machine (or one the account may not use) goes on to the next; a rate limit that
does not pass skips to the waiting request for the cheapest; any other refusal ends the start.
When the cheapest GPU's pool refuses the account (403), the waiting request goes to the next
checked GPU instead. The whole sequence normally takes seconds; it starts no request later than 4 minutes after it
began (2 minutes for the immediate ones), and when that time ran out before any request,
`launch_too_slow` says nothing was created.

- Request fields: `wait_s`: how long Runpod may wait for a free machine, in seconds, 300 to
  86400 (default 3600); `test_mode`, as in [`plan_launch`](#plan_launch) (default `false`);
  `gpu_types`, as in [`plan_launch`](#plan_launch) (default: the cheapest only, never the GPUs of
  the last start); `remember`: keep the checked GPUs for [`get_recent_gpus`](#get_recent_gpus)
  once the start answers with a run (default `false`; a failed write is only logged);
  `confirm_fingerprint`: the `plan.fingerprint` of the plan you confirmed, made with the same
  `test_mode` and `gpu_types` (default: none); `confirm_gpu_cost`: the same fingerprint again,
  needed only when a checked GPU costs more than 30% above the cheapest (default: none).
- Response: `outcome`: `pod` (the machine started at once), `queued` (waiting for a machine),
  `unconfirmed` (Runpod's answer was lost; [`refresh_status`](#refresh_status) or
  [`reconcile_cloud`](#reconcile_cloud) settles it) or `ended`; `adopted`; `run`: `run_id`,
  `status`, `pod_name`, `pod_id`, `queued_pod_id`, `test_mode`, `max_runtime_s`,
  `queue_expires_at`, `name_deadline`, `covered_batch_ids`, `created_at`, `queued_pods`. When
  no checked GPU is free, the start queues on every checked GPU and the first machine to start
  takes the run: `queued_pods` lists each queued request (`queued_pod_id`, and `gpu_type_id`,
  the GPU it waits for; `null` for one found by the run's name after a lost answer) in the
  plan's order, and `queued_pod_id` is the first one's.
- Confirmations:
  - `launch_plan` (field `confirm_fingerprint`, `set_to` the plan's fingerprint):
    `details.plan` is the current plan, `details.changed` says whether it differs from the plan
    you confirmed (the work, the runtime limit, the test mode, or the GPUs and their order, as
    after a price change), and `details.gpu_types` and `details.gpu_names` list the checked GPUs
    in order;
  - `launch_gpu_cost` (field `confirm_gpu_cost`, `set_to` the plan's fingerprint), asked at every
    start whose checked GPUs include one more than 30% above the cheapest per 100 h of audio:
    `details.gpu_names`, `details.per_hundred_hours_usd` and `details.extra_percent` (rounded
    up) for each such GPU, `details.cheapest_name`, `details.cheapest_per_hundred_hours_usd` and
    `details.ratio_percent` (30). With neither field set, both are listed, `launch_plan` first.
- Notable errors: `run_active`, `nothing_to_launch`, `gpu_type_unknown`, `cloud_not_set_up`,
  `cloud_setup_outdated`, `cloud_volume_duplicated`, `launch_refused` (the last answer's
  `http_status`), `launch_too_slow`, `cleanup_pending`, `credentials_missing`,
  `runpod_key_rejected`, `runpod_key_missing_scope` (also when every pod request was refused for
  lack of access), `runpod_key_read_only` (a "Read Only" key: refused before it is asked to
  confirm or anything is recorded, or, when the key's probes could not be made, by the pod
  request, which then ends the run `launch_failed`), `cloud_unreachable`.

```json
{
  "action": "launch_worker",
  "wait_s": 3600,
  "test_mode": false,
  "gpu_types": ["NVIDIA RTX A5000"],
  "remember": true,
  "confirm_fingerprint": "55b28396774f17ecc66c6967828be39f5a70590a6d506fe821c70a549d7d7916"
}
```

```jsonc
{
  "status": "ok",
  "action": "launch_worker",
  "outcome": "pod",
  "adopted": false,
  "run": {
    "run_id": "01M8EE0VG0SF0HC9WMQZPAKEPH",
    "status": "running",
    "pod_name": "transcribe-ui-01M8EE0VG0SF0HC9WMQZPAKEPH-until-20261128T1450Z",
    "pod_id": "pod7919",
    "queued_pod_id": null,
    "test_mode": false,
    "max_runtime_s": 5976,
    "queue_expires_at": "2026-11-28T13:00:00Z",
    "name_deadline": "2026-11-28T14:50:00Z",
    "covered_batch_ids": ["batch_20261128_101500"],
    "created_at": "2026-11-28T12:00:00Z",
    "queued_pods": []
  }
}
```

### `refresh_status`

Follows the runs that are not final, and looks for the results of `ready` batches in R2. A run
past its deadline is stopped; a run whose machine is gone is ended. A batch becomes `transcribed`
once all its results are there. Send it from time to time while you wait. Needs the database and
R2; with the Runpod key it also follows the runs on Runpod (without it only the results are
read).

- Request fields: `recheck`: the fuller check the window sends at start-up: also look again for
  batches marked as removed from the cloud, and finish interrupted cleanups of other computers'
  batches (default `false`).
- Response: `runs`, every run that was not final before, as it is now, each with its `run`, its
  `stage` (`launching`, `waiting`, `starting`, `transcribing`, `stopping`, `finished`, `failed`,
  `cancelled`, `launch_failed`), the `pod_status` Runpod reported, the `worker`'s own report
  (`state`, `current`: the job it works on, with its `batch_id`, `batch_name` as the batch list
  shows it (`null` for a batch of another computer), `item_id`, `language` and the file's `name`;
  `done_jobs`, `total_jobs`, `error`), the times, `end_reason`, and the
  estimate of the remaining time (`progress_fraction`, `remaining_estimate_s`,
  `estimated_finish_at`, `remaining_measured`: before the run's first result the remaining time
  follows the typical pace, a rough estimate, and `remaining_measured` is `false`; afterwards it
  follows the worker's measured pace). The elapsed time (`elapsed_s`) and the cost so far (`cost_so_far_usd`)
  count from the machine's creation (`pod_created_at`) at its `price_per_hour_usd` up to
  `elapsed_until`: the run's end, else this refresh. `gpu_name` is the GPU the machine got (its
  display name, such as `RTX A4500`, or its Runpod id when it is not one of the seven; `null`
  until Runpod reported it). `queued_gpu_names` names the GPUs the run still waits for (empty
  once it is final). `failed_gpus` has one entry per machine whose GPU failed before any
  machine took the run (in order): its `gpu_name` (`null` when unknown) and the `reason`
  (`self_test`: its GPU self-test failed; `engine_start`: the transcription engine could not
  start; other values may come later); the run's other queued machines keep waiting. `gpu_reports`
  lists the GPU report files kept in the log folder (once the run's cloud objects were
  collected, while each file exists): what the worker knew when its engine could not start on
  the GPU, to send as feedback. The response is a
  snapshot: it does not count on afterwards (the window counts a run that is not final on each second from `pod_created_at`
  by the same rule; a script can do the same). A final run shows nothing live: `pod_status` is
  `null`, the worker has no `current` job, and a worker that had not reported its end shows the
  state `stopped`; `downloadable_batches` lists the run's jobs whose subtitles can be
  downloaded now, each with its `batch_id`, `name` (as the batch list shows it), `created_at`,
  `files` and `languages` (see
  [`plan_download`](#plan_download)), empty while the run is not final ([`list_runs`](#list_runs)
  fills it for its newest final run only);
  `batches`, each `ready` batch with its `phase` and the counts of its jobs by result (`ok`,
  `no_speech`, `failed`, `pending`); `busy`, batches skipped because something else works on
  them; `awaiting_results`, `true` while a batch still waits for results; `finished_cleanups`.
- Notable errors: `credentials_missing`, `cloud_unreachable`, `runs_busy`.

```json
{"action": "refresh_status", "recheck": false}
```

```jsonc
{
  "status": "ok",
  "action": "refresh_status",
  "runs": [
    {
      "run": {"run_id": "01M8EE0VG0SF0HC9WMQZPAKEPH", "status": "finished", "…": "…"},
      "stage": "finished",
      "pod_status": null,
      "worker": {"state": "finished", "updated_at": "2026-11-28T12:20:00Z", "current": null, "done_jobs": 6, "total_jobs": 6, "error": null},
      "pod_created_at": "2026-11-28T12:00:00Z",
      "elapsed_s": 1260.0,
      "price_per_hour_usd": 0.27,
      "cost_so_far_usd": 0.09,
      "gpu_name": "RTX A4500",
      "elapsed_until": "2026-11-28T12:21:00Z",
      "ended_at": "2026-11-28T12:21:00Z",
      "end_reason": "worker_finished",
      "progress_fraction": 1.0,
      "downloadable_batches": [
        {"batch_id": "batch_20261128_101500", "name": "20261128_media", "created_at": "2026-11-28T10:15:00Z", "files": 6, "languages": ["en"]}
      ],
      "queued_gpu_names": [],
      "failed_gpus": [
        {"gpu_name": "RTX PRO 4500", "reason": "self_test"}
      ],
      "gpu_reports": ["/home/user/.local/state/Transcribe-UI/log/gpu-report-01M8EE0VG0SF0HC9WMQZPAKEPH-pod5838.txt"],
      "…": "…"
    }
  ],
  "batches": [
    {"batch_id": "batch_20261128_101500", "phase": "transcribed", "ok": 4, "no_speech": 1, "failed": 1, "pending": 0}
  ],
  "busy": [],
  "awaiting_results": false,
  "finished_cleanups": []
}
```

### `list_runs`

Lists the latest runs as stored, newest first. It reads only the database and makes no call to R2
or Runpod, so the elapsed time and cost are as of each run's end, or of its last
[`refresh_status`](#refresh_status) (`elapsed_until`), never of the request. Needs the database.

- Request fields: `limit`: how many runs to return at most, 1 to 1000 (default 20).
- Response: `runs`, each as in [`refresh_status`](#refresh_status).

```json
{"action": "list_runs", "limit": 5}
```

### `cancel_worker`

Stops a run: it cancels the run's queued machine request (terminating a machine that was deployed
meanwhile), or terminates its machine. Finished subtitles are kept; the jobs not done wait for the
next start. Needs the database and the Runpod key.

- Request fields: `run_id` (required); `confirm` (default `false`).
- Response: `run`; `terminated_pod_id`, the machine the cancel terminated, if any.
- Confirmations: `cancel_worker` (field `confirm`, `set_to` `true`): `details` has the `run_id`
  and its `stage`.
- Notable errors: `run_not_found`, `run_not_active`, `launch_unresolved`, `stop_unverified`,
  `credentials_missing`.

```json
{"action": "cancel_worker", "run_id": "01M8EE0VG0SF0HC9WMQZPAKEPH", "confirm": true}
```

### `reconcile_cloud`

Lists the app's machines and queued requests on Runpod (the ones named `transcribe-ui-*`), joins
them with the local runs and settles runs that are still `launching`. Use it to find a machine
that keeps running when nothing needs it. Needs the database and the Runpod key.

- Request fields: none besides `action`.
- Response: `entries`, each live pod or queued pod with its `kind` (`pod`, `queued_pod`),
  `entry_id`, `name`, `status`, the `run_id` and `deadline` from its name, `local_status`, `role`
  (`current`, or `straggler` when no active local run owns it) and `overdue`; `runs`, the local
  runs that were not final, as they are now; `attention`, `true` when an entry is a straggler or
  overdue (see [`terminate_pod`](#terminate_pod), [`cancel_queued_pod`](#cancel_queued_pod)).

```json
{"action": "reconcile_cloud"}
```

### `terminate_pod`

Terminates one of the app's machines on Runpod, a straggler or an overdue one. It is verified.
Needs the database and the Runpod key.

- Request fields: `pod_id`: the machine's id, the `entry_id` of a `pod` in
  [`reconcile_cloud`](#reconcile_cloud) (required); `confirm` (default `false`).
- Response: `pod_id`, `name`, `run_id`, `local_status`.
- Confirmations: `terminate_pod` (field `confirm`, `set_to` `true`).
- Notable errors: `pod_not_found`, `not_an_app_pod` (only `transcribe-ui-*` machines),
  `stop_unverified`.

```json
{"action": "terminate_pod", "pod_id": "pod7919", "confirm": true}
```

### `cancel_queued_pod`

Cancels one of the app's queued machine requests, terminating a machine it deployed meanwhile. It
is verified. Needs the database and the Runpod key.

- Request fields: `queued_pod_id`: the `entry_id` of a `queued_pod` in
  [`reconcile_cloud`](#reconcile_cloud) (required); `confirm` (default `false`).
- Response: `queued_pod_id`, `name`, `outcome` (`cancelled` or `pod_terminated`),
  `terminated_pod_id`, `run_id`, `local_status`.
- Confirmations: `cancel_queued_pod` (field `confirm`, `set_to` `true`).
- Notable errors: `pod_not_found`, `not_an_app_pod`, `stop_unverified`.

```json
{"action": "cancel_queued_pod", "queued_pod_id": "qpod7919", "confirm": true}
```

### `delete_backup_volume`

Deletes the Runpod Global Volume `transcribe-ui-backups`, which holds the cloud machine's backups
of the results (every volume with that name). The backups on it are lost for good; subtitles in
R2 and those already downloaded stay. The next start of transcription needs
[`setup_cloud`](#setup_cloud) again, which creates a new, empty volume. Needs the database and the
Runpod key with write permission.

- Request fields: `confirm_volume_ids` (default none): the ids the question listed, its `set_to`.
  They must be exactly the volumes found when the request runs; otherwise you are asked again
  with the new list (`details.changed` is `true`), so nothing is deleted that you were not
  shown.
- Response: `name` and `deleted_volume_ids`; an empty list when there was no volume to delete
  (then nothing is asked).
- Confirmations: `delete_backup_volume` (field `confirm_volume_ids`, `set_to` the list of ids;
  `details.volume_ids`).
- Notable errors: `cloud_volume_in_use` (a run of this computer has not ended, or a cloud machine
  or a machine request of the app may still use it; `details.run_ids`, `details.pod_ids`,
  `details.queued_pod_ids`, or `details.volume_ids` when Runpod says the volume is still
  mounted), `runpod_key_read_only` (asked about nothing), `runpod_key_missing_scope`
  (`volumes:write`), `runpod_key_rejected`, `credentials_missing`, `cloud_unreachable`. A failure
  part-way leaves the rest; send the request again and confirm what is left.

```json
{"action": "delete_backup_volume", "confirm_volume_ids": ["gsb_7919"]}
```

```json
{
  "status": "ok",
  "action": "delete_backup_volume",
  "name": "transcribe-ui-backups",
  "deleted_volume_ids": ["gsb_7919"]
}
```

### `plan_download`

Shows what a download of a batch's subtitles would do with a placement strategy; nothing is
written. Subtitles can be downloaded as soon as they exist, even while the batch is still `ready`.
Needs the database.

#### Placement options

The `placement` object of `plan_download` and [`run_download`](#run_download) (all fields
optional; the defaults are the values below, not your settings):

- `strategy`: where the subtitles go:
  - `next_to_media` (default): next to the media file.
  - `mirror`: into `output_folder`, in the same folder structure as below the batch's scan root.
  - `flat`: all into `output_folder`.
  - `flat_with_folders`: all into `output_folder`, with the names of some folders joined into the
    file name by `_` (`C:\A\B\C\D\e.mkv` with 2 folders gives `C_D_e.hu.srt`).
- `output_folder`: the absolute target folder; required for `mirror`, `flat` and
  `flat_with_folders`; ignored by `next_to_media`.
- `folder_count`: `flat_with_folders`: how many folders closest to the file are joined into the
  name (default 1).
- `folder_levels`: `flat_with_folders`: explicit folder levels instead, counted from the scan root
  (1 is the first folder below it), such as `[1, 3]`; not combined with a `folder_count` other
  than 1. The response's `folder_levels` tells which levels the batch's files have.
- `overwrite`: replace existing target files instead of skipping them (default `false`).
- `include_empty`: also place the empty subtitles of jobs where no speech was found (default
  `false`).

The file name is `<name>.<language>.srt`. When two names would collide, the names of the folders
(or, in the same folder, the source extension: `movie_mp4.hu.srt`) are added, and the plan says
why in `renamed_by`.

- Request fields: `batch_id` (required); `placement`, the options above (default: all defaults).
- Response: `batch`, the summary; `plan`: `entries`, one per job in order, each with `item_id`,
  `language`, `source_path`, `target_path` and `outcome` (`place`, `overwrite`, `skip_existing`,
  `skip_folder_missing`, `skip_empty`, `skip_failed`, `not_finished`) and `renamed_by`; `errors`,
  the problems that stop the plan (each with a `code` such as `name_too_long`, `duplicate_target`,
  `output_not_absolute`, `no_local_sources`, a `message` and the `item_id` and `language` it is
  about). Next to `plan`, not inside it: `folder_levels`, the folder levels below the scan root,
  each with its `level`, some `names` and the number of `folders`.
- Long paths on Windows: a target path longer than 259 characters, or a target folder longer than
  247, is the plan error `path_too_long` unless Windows' long paths are enabled and the app was
  started after that. Its `details.long_paths` is this computer's state: `disabled` (send
  [`enable_long_paths`](#enable_long_paths), then restart the app; the `message` says so too),
  `needs_restart` (long paths are enabled: restart the app), or `not_applicable`.
- Notable errors: `batch_not_found`, `wrong_phase`.

```json
{
  "action": "plan_download",
  "batch_id": "batch_20261128_101500",
  "placement": {"strategy": "mirror", "output_folder": "/home/anna/subtitles"}
}
```

```jsonc
{
  "status": "ok",
  "action": "plan_download",
  "batch": {"batch_id": "batch_20261128_101500", "phase": "transcribed", "…": "…"},
  "plan": {
    "entries": [
      {
        "item_id": "01M8EE0VG07JXP9GC4Z94AFJ15",
        "language": "en",
        "source_path": "/home/anna/media/Films/film.mkv",
        "target_path": "/home/anna/subtitles/Films/film.en.srt",
        "outcome": "place",
        "renamed_by": []
      },
      "… 4 more"
    ],
    "errors": []
  },
  "folder_levels": [{"level": 1, "names": ["Films", "Interviews"], "folders": 2}]
}
```

### `run_download`

Downloads the batch's finished subtitles and places them with a strategy. It is resumable: send it
again to try the files that failed. A job without a result yet is left for a later download. The
batch becomes `downloaded` once every job has an outcome. Each file is written to a temporary file
and moved into place, so an interrupted download never leaves a partial subtitle. It reports
progress (`download`). Needs the database and R2.

- Request fields: `batch_id` (required); `placement`, the [placement options](#placement-options);
  `confirm_overwrite`: confirm replacing the existing files the plan lists, when `overwrite` is
  set (default `false`).
- Response: `batch`, the summary; `download`: `placements`, what was done with each job (as in the
  plan's `entries`); `failures`, the jobs that could not be placed (`code` `subtitle_missing` or
  `download_write_failed`); `written`, `skipped` and `not_finished`, the counts.
- Confirmations: `overwrite_targets` (field `confirm_overwrite`, `set_to` `true`):
  `details.targets` names the files that would be replaced.
- Notable errors: `download_plan_invalid` (the plan has errors; see
  [`plan_download`](#plan_download)), `wrong_phase`, `credentials_missing`.

```json
{
  "action": "run_download",
  "batch_id": "batch_20261128_101500",
  "placement": {"strategy": "mirror", "output_folder": "/home/anna/subtitles", "overwrite": true},
  "confirm_overwrite": true
}
```

```jsonc
{
  "status": "ok",
  "action": "run_download",
  "batch": {"batch_id": "batch_20261128_101500", "phase": "downloaded", "stage": "done", "…": "…"},
  "download": {
    "placements": [
      {
        "item_id": "01M8EE0VG0HA1MTS2ZMV8KRM9T",
        "language": "hu",
        "source_path": "/home/anna/media/Interviews/interview-01.wav",
        "target_path": "/home/anna/subtitles/Interviews/interview-01.hu.srt",
        "outcome": "place",
        "renamed_by": []
      },
      "… 5 more"
    ],
    "failures": [],
    "written": 4,
    "skipped": 2,
    "not_finished": 0
  }
}
```

### `export_custom_plan`

Returns the custom placement plan of a batch's jobs, pre-filled with the folders of the `mirror`
strategy and the default file names, so that you (or an LLM) can edit where each subtitle goes and
import it with [`import_custom_plan`](#import_custom_plan). Needs the database.

- Request fields: `batch_id` (required); `path`: also write the plan to this absolute file as JSON
  (an existing file is replaced); `null` or left out returns it only.
- Response: `batch`, the summary; `plan`: `version` (1) and `entries`, one per job, each with
  `item_id`, `language`, `source_path` and `original_folder` (both must not be changed),
  `output_folder` (relative to the folder chosen at import; empty means that folder itself) and
  `output_file_name` (ending with `.srt`); `path`, the file written, or `null`.
- Notable errors: `custom_plan_unwritable`, `batch_not_found`, `wrong_phase`.

```json
{
  "action": "export_custom_plan",
  "batch_id": "batch_20261128_101500",
  "path": "/home/anna/plan.json"
}
```

```jsonc
{
  "status": "ok",
  "action": "export_custom_plan",
  "batch": {"batch_id": "batch_20261128_101500", "phase": "transcribed", "…": "…"},
  "plan": {
    "version": 1,
    "entries": [
      {
        "item_id": "01M8EE0VG07JXP9GC4Z94AFJ15",
        "language": "en",
        "source_path": "/home/anna/media/Films/film.mkv",
        "original_folder": "/home/anna/media/Films",
        "output_folder": "Films",
        "output_file_name": "film.en.srt"
      },
      "… 4 more"
    ]
  },
  "path": "/home/anna/plan.json"
}
```

### `import_custom_plan`

Validates an edited custom plan file, then places the batch's finished subtitles as the plan
says. Every job must be in the plan exactly once, the file names must be valid on this system and
end with `.srt`, no two jobs may have the same target, and every target must be inside the chosen
output folder. Nothing is written if the plan has an error. Needs the database and R2.

- Request fields: `batch_id` (required); `plan_path`: the absolute path of the plan file
  (required); `placement` (required): `output_folder`, the absolute folder every target must be
  inside, `overwrite` and `include_empty`, as in the [placement options](#placement-options);
  `check_only`: only validate and return the plan, writing nothing (default `false`);
  `confirm_overwrite`, as in [`run_download`](#run_download) (default `false`).
- Response: `batch`; `plan`, the validated plan as in [`plan_download`](#plan_download) (`entries`,
  `errors`); `download`, the outcome as in [`run_download`](#run_download), or `null` when only
  checked.
- Confirmations: `overwrite_targets`, as in `run_download`.
- Notable errors: `download_plan_invalid` (`plan.errors` has `custom_plan_schema`,
  `custom_plan_missing_job`, `custom_plan_invalid_name`, `custom_plan_outside_root`, ...),
  `custom_plan_unreadable`.

```json
{
  "action": "import_custom_plan",
  "batch_id": "batch_20261128_101500",
  "plan_path": "/home/anna/plan.json",
  "placement": {"output_folder": "/home/anna/subtitles", "overwrite": false, "include_empty": false},
  "check_only": true
}
```

### `enable_long_paths`

Enables Windows' long paths for every program, so subtitles can be placed at paths longer than
259 characters (no database). Windows asks for administrator rights first (the User Account
Control prompt); the switch is the registry value `LongPathsEnabled` under
`HKLM\SYSTEM\CurrentControlSet\Control\FileSystem`. Windows reads it when a program starts, so the
app uses long paths only after it is restarted; then [`plan_download`](#plan_download) no longer
reports `path_too_long` for long targets. When long paths are already enabled, or the system is
not Windows, nothing is changed and no prompt appears.

- Request fields: none.
- Response: `state`, this computer's long-path state now: `needs_restart` (enabled; restart the
  app), `enabled` (the app already uses them), `not_applicable` (not Windows); `changed`, whether
  this request enabled them.
- Notable errors: `long_paths_declined` (the administrator prompt was declined; nothing changed),
  `long_paths_failed` (`details.reason`: a Windows error, `reg.exe`'s exit code, `timeout`).

```json
{"action": "enable_long_paths"}
```

```json
{
  "status": "ok",
  "action": "enable_long_paths",
  "state": "needs_restart",
  "changed": true
}
```

### `create_retry_batch`

Retries jobs that failed or found no speech, or are `careful_advised`, in a new batch with the
mode `careful` (slower and stricter, about three times the GPU time), copying the existing audio inside R2 instead of uploading it again. The
retry batch is created in `uploading` and finished like an upload. Sending the same request again
returns that retry batch and resumes it. It reports progress (`upload_item`). Needs the database
and R2; the source batch's audio must not be deleted yet.

- Request fields: `batch_id`: the source batch (required); `jobs`: the jobs to retry, at least
  one, none twice, each with `item_id` and `language`.
- Response: `source_batch_id`; `created`, `false` when the retry batch existed and was resumed;
  `batch`, the summary of the retry batch; `outcome` (`ready`, `transcribed`, `items_in_review`,
  or `past_upload` when the existing retry batch had already moved on); `copied_objects`;
  `deleted_objects`; `sweep_skipped`.
- Notable errors: `audio_deleted` (the audio was deleted, so it cannot be retried),
  `retry_job_invalid` (only failed, no-speech or careful-advised jobs; `details.reason`
  `not_flagged`, or `already_retried` for an advised job another retry batch already retries),
  `retry_copying`, `copy_source_missing`,
  `credentials_missing`.

```json
{
  "action": "create_retry_batch",
  "batch_id": "batch_20261128_101500",
  "jobs": [
    {"item_id": "01M8EE0VG0HA1MTS2ZMV8KRM9T", "language": "en"},
    {"item_id": "01M8EE0VG05AY2BAYRKFB7WKCJ", "language": "en"}
  ]
}
```

### `cleanup_cloud`

Deletes a batch's data from the cloud: the scope `audio` deletes only its uploaded audio (the
subtitles stay, but the jobs can no longer be retried), the scope `everything` deletes all of it
(audio, results and the batch's description). Deleting what is already gone is not an error.
Both scopes are refused while a run that covers the batch is live (`run_active`). `audio` is
refused while some jobs have no result yet (`results_pending`). A batch of another computer
that this computer does not know can be deleted with `everything`. Needs the database and R2.

- Request fields: `batch_id` (required); `scope`: `audio` or `everything` (required); `confirm`:
  you mean it (default `false`); `confirm_not_downloaded`: `everything` on a batch whose results
  may not be downloaded yet, when only the backup on the cloud volume would remain (default
  `false`); `confirm_unknown`: the cloud holds another computer's batch under the id of one this
  computer knows (default `false`).
- Response: `batch_id`; `scope`; `batch`, the summary (`null` for a batch this computer does not
  know); `deleted_objects`; `aborted_uploads`, unfinished uploads that were aborted.
- Confirmations, each with `set_to` `true`; a response can list several:
  - `cleanup_audio` (scope `audio`) or `cleanup_everything` (scope `everything`), field
    `confirm`; `cleanup_everything_uploaded_elsewhere` instead of `cleanup_everything` when
    another computer uploaded the batch (or its description does not say which one did), with a
    stronger warning: that computer may still need the subtitles.
  - `cleanup_not_downloaded`, field `confirm_not_downloaded`: `everything` deletes results that
    may not have been downloaded yet.
  - For a batch this computer does not know (its id is not in this computer's jobs): field
    `confirm`, with the code `cleanup_unknown_batch`, or `cleanup_unknown_batch_uploaded_elsewhere`
    when another computer uploaded it, or `cleanup_unknown_leftover` when an interrupted cleanup
    left part of it in the cloud. When the id is one of this computer's jobs but the cloud holds
    another computer's batch under it, the same codes come with the field `confirm_unknown`.
- Notable errors: `run_active`, `results_pending`, `retry_copying`, `manifest_unreadable`,
  `credentials_missing`, `wrong_phase`.

```json
{"action": "cleanup_cloud", "batch_id": "batch_20261128_101500", "scope": "audio", "confirm": true}
```

```jsonc
{
  "status": "ok",
  "action": "cleanup_cloud",
  "batch_id": "batch_20261128_101500",
  "scope": "audio",
  "batch": {"batch_id": "batch_20261128_101500", "phase": "downloaded", "audio_deleted": true, "…": "…"},
  "deleted_objects": 4,
  "aborted_uploads": 0
}
```

## Error codes

Every error response has a `code`. These are the ones you meet most; `error.message` and
`error.details` say more for each, and the response schema (`transcribe-ui schema --response`)
describes the document, whose codes are not an enumerated list: a code this document does not
mention can appear, so a script treats an unknown code as a plain failure.

Input and command line (exit code 2):

- `invalid_request`: the request is not valid JSON or breaks a rule; `details.problems` lists
  where.
- `request_unreadable`: the request file cannot be read.
- `invalid_arguments`: the command line is not valid, or `credentials` has no terminal.

Program and local state:

- `cancelled`: stopped with Ctrl+C (exit code 130); the work done is saved; send the request again.
- `internal_error`: an unexpected failure; the traceback is in the log file.
- `app_busy`: another process, such as the window, uses the job database; close it, or use
  requests that need no database.
- `state_unavailable`, `state_busy`, `database_too_new`: the job database cannot be opened, is busy
  for a moment (send again), or was written by a newer version (update the app).
- `batch_busy`, `runs_busy`: another task works on the same batch or on the runs; send again.
- `settings_invalid`, `settings_unwritable`: the settings file cannot be read or written.

Batches:

- `batch_not_found`: no batch with that id on this computer.
- `wrong_phase`: the request is not possible in the batch's phase; `details.phase` and
  `details.allowed` say which. `phase_conflict`: the batch moved on while the request ran.
- `nothing_selected`, `path_not_selected` (`details.field` and `details.index` name the entry),
  `item_not_found`, `last_item`, `choice_invalid`,
  `review_incomplete`: the selection or the review choices do not fit.
- `root_not_found`, `root_not_a_folder`, `root_unreadable`, `root_not_absolute`,
  `path_outside_root`: the folder to scan, or a selection path, is not usable.
- `media_tool_not_found`, `media_tool_failed`, `media_tool_timeout`: ffmpeg or ffprobe is missing
  or failed on a file; set its path in the settings (`ffmpeg_path`, `ffprobe_path`).
- `audio_unusable`, `source_unreadable`, `upload_unverified`, `batch_id_taken`: the upload
  stopped; most are fixed by removing a file or sending the request again.

Credentials, R2 and Runpod:

- `credentials_missing`, `credentials_invalid`: a credential is not set, or is not valid;
  `details.missing` or `details.invalid` names them and `details.variables` their environment
  variables.
- `keyring_unavailable`, `keyring_failed`: the system has no keyring, or it refused.
- `r2_auth_failed`, `r2_access_denied`, `r2_bucket_not_found`, `r2_unreachable`, `r2_failed`: R2
  refused the credentials or the token's permissions, the bucket or the endpoint is wrong, the
  network is down, or another R2 failure (the log has the details).
- `runpod_key_rejected`, `runpod_key_missing_scope`, `runpod_key_refused`, `cloud_unreachable`:
  Runpod rejected the key, the key lacks permissions (`details.scope`; from `check_credentials`
  also `details.missing_scopes`, every missing one), Runpod refused every request of the key, or
  Runpod cannot be reached.
- `runpod_key_read_only`: the key is a "Read Only" key, so starting or stopping a
  transcription, the cloud setup and deleting the backup volume are refused; store a key with
  write permission for them.
- `cloud_volume_in_use`: the backup volume is used by a run or a cloud machine of the app, so
  [`delete_backup_volume`](#delete_backup_volume) did not delete it.
- `cloud_not_set_up`, `cloud_setup_outdated`, `cloud_volume_duplicated`, `cloud_object_in_use`,
  `cloud_setup_interrupted`: run [`setup_cloud`](#setup_cloud), or follow the message.
- `run_active`, `nothing_to_launch`, `launch_refused`, `launch_too_slow`, `run_not_found`,
  `run_not_active`, `launch_unresolved`, `stop_unverified`, `pod_not_found`, `not_an_app_pod`,
  `cleanup_pending`: starting, stopping and cleaning up runs.
- `gpu_type_unknown`: `gpu_types` names a GPU type that is not one of the seven
  (`details.unknown`; `details.candidates` lists the seven ids).

Download and cleanup:

- `download_plan_invalid`: the placement plan has errors; run
  [`plan_download`](#plan_download) to see them.
- `custom_plan_unreadable`, `custom_plan_unwritable`: the custom plan file.
- `long_paths_declined`, `long_paths_failed`: [`enable_long_paths`](#enable_long_paths) did not
  enable Windows' long paths.
- `audio_deleted`, `retry_job_invalid`, `retry_copying`, `results_pending`,
  `manifest_unreadable`: a retry or cleanup the batch's state does not allow.
- `batch_exists`, `adopted_batch`, `batch_removed_from_cloud`, `manifest_path_invalid`: sharing a
  bucket with other computers.

## Files and logs

The program keeps its files in per-user folders (the app name is `Transcribe-UI`; nothing is
created until the program first writes):

- Settings: `settings.json` in the config folder.
- The job database: `state.sqlite3` in the data folder, with `state.lock` (held while a process
  uses the database) and `installation_id`.
- Temporary audio of an upload: the cache folder.
- Log files, in the log folder: `transcribe-ui-cli.log` for the command line and
  `transcribe-ui-gui.log` for the window, so the two never rotate one file; the log of a worker
  run, `worker-<run_id>.log`, is kept there too. A log file is a readable text file of up to
  1 MiB, with three older copies. Log records and warnings go there and never to the terminal.
  A traceback of an `internal_error` is there.

The folders:

- Windows: data and config `%LOCALAPPDATA%\Transcribe-UI`, cache
  `%LOCALAPPDATA%\Transcribe-UI\Cache`, logs `%LOCALAPPDATA%\Transcribe-UI\Logs`.
- macOS: data and config `~/Library/Application Support/Transcribe-UI`, cache
  `~/Library/Caches/Transcribe-UI`, logs `~/Library/Logs/Transcribe-UI`.
- Linux: data `~/.local/share/Transcribe-UI`, config `~/.config/Transcribe-UI`, cache
  `~/.cache/Transcribe-UI`, logs `~/.local/state/Transcribe-UI/log` (the `XDG_DATA_HOME`,
  `XDG_CONFIG_HOME`, `XDG_CACHE_HOME` and `XDG_STATE_HOME` variables move them).

The credentials are not in these folders: they are in the system keyring (Windows Credential
Manager, macOS Keychain, Linux Secret Service) under the service name `transcribe-ui`. On macOS,
allow the program to use its stored credentials if the system asks.
