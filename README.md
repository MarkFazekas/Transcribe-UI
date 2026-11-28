# Transcribe-UI

Batch subtitle generation for local video and audio libraries.

- **Desktop app** (Windows, macOS, Linux; GUI and JSON-driven CLI): browse a folder tree, filter
  and select media files (for example "has a Hungarian subtitle but no English one"), convert
  their audio losslessly and upload it to Cloudflare R2 in resumable batches, start the GPU
  worker, then download the subtitles next to the media or into a folder layout of your choice.
- **Worker** (Runpod, RTX A5000): a public Docker image that transcribes every ready batch with
  Whisper (`large-v3` via WhisperX, with word-level alignment), uploads the subtitles, keeps a backup on a Runpod
  Global Volume and terminates its own pod.

> Status: in development. The technical design is in
> [`docs/ai/architecture.md`](docs/ai/architecture.md); questions and decisions are in
> [`docs/ai/questions-for-product.md`](docs/ai/questions-for-product.md) and
> [`docs/ai/questions-for-architect.md`](docs/ai/questions-for-architect.md).

## Download

The desktop app is published on the
[releases page](https://github.com/MarkFazekas/Transcribe-UI/releases): each release has two
files per system (Windows x64, macOS on Apple silicon and Intel, Linux x64), the app with its
window (GUI) and the command line (CLI). Releases are marked as pre-releases until the cloud
transcription has had its full run with the real services, so take the newest release on that
page. Its notes list each file with its SHA-256, the system requirements and the licences.

## First start

The files are not signed:

- **Windows**: if SmartScreen shows "Windows protected your PC", choose **More info**, then
  **Run anyway**.
- **macOS**: open the `.dmg` and drag Transcribe-UI to Applications. macOS blocks the first
  start: open the app once, then choose **Open Anyway** in **System Settings > Privacy &
  Security**. For the command line, run `xattr -d com.apple.quarantine <file>` and
  `chmod +x <file>`.
- **Linux**: `chmod +x` the files. The app's window needs some system libraries that most
  desktop installations have; the release notes list them with the `apt` command to install
  any that are missing.

## Development

Requirements: [uv](https://docs.astral.sh/uv/), git, ffmpeg (for tests).

```
uv sync
uv run scripts/check.py   # lint, typecheck and tests of every member, in parallel
```

Conventions (commits, branches, docs, quality bar) are in [`CLAUDE.md`](CLAUDE.md) and
[`docs/ai/tooling.md`](docs/ai/tooling.md).

## Licence

Apache-2.0, see [`LICENSE`](LICENSE).
