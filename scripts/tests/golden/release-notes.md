Transcribe-UI 0.1.0+20261128.abc1234, built from commit [abc1234](https://github.com/owner/name/commit/abc1234def5678abc1234def5678abc1234def56).

> **Pre-release.** The transcription in the cloud (Runpod) has not yet had a full run with the
> real services, so this build is marked as a pre-release.

## Downloads

Each system has two files: the app with its window (GUI) and the command line (CLI). They run
as they are, with no installer.

| File | For | SHA-256 |
|---|---|---|
| `transcribe-ui-windows-x64-gui.exe` | Windows x64: app | `0000000000000000000000000000000000000000000000000000000000000000` |
| `transcribe-ui-windows-x64-cli.exe` | Windows x64: command line | `0000000000000000000000000000000000000000000000000000000000000001` |
| `transcribe-ui-macos-arm64-gui.dmg` | macOS, Apple silicon: app (disk image) | `0000000000000000000000000000000000000000000000000000000000000002` |
| `transcribe-ui-macos-arm64-cli` | macOS, Apple silicon: command line | `0000000000000000000000000000000000000000000000000000000000000003` |
| `transcribe-ui-macos-x64-gui.dmg` | macOS, Intel: app (disk image) | `0000000000000000000000000000000000000000000000000000000000000004` |
| `transcribe-ui-macos-x64-cli` | macOS, Intel: command line | `0000000000000000000000000000000000000000000000000000000000000005` |
| `transcribe-ui-linux-x64-gui` | Linux x64: app | `0000000000000000000000000000000000000000000000000000000000000006` |
| `transcribe-ui-linux-x64-cli` | Linux x64: command line | `0000000000000000000000000000000000000000000000000000000000000007` |
| `ffmpeg-1.2.tar.xz` | FFmpeg source (see below) | `ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff` |

To check a download against its SHA-256: `Get-FileHash <file>` in Windows PowerShell,
`shasum -a 256 <file>` on macOS, `sha256sum <file>` on Linux.

## System requirements

- **Windows**: Windows 10 version 1809 or later, x64.
- **Linux**: x64 with glibc 2.34 or later (for example Ubuntu 22.04, Debian 12, Fedora 35,
  RHEL 9). CI runs the files on Ubuntu 22.04 and 24.04.
- **macOS**: tested on macOS 15 (Apple silicon and Intel), where CI starts the app. Qt, which
  the app uses, declares macOS 14. Older versions may work but are untested.

## First start

### Windows

The files are not signed, so on the first start Windows SmartScreen may show "Windows protected
your PC": choose **More info**, then **Run anyway**. The app starts with a double-click; the
command line runs in a terminal, for example `.\transcribe-ui-windows-x64-cli.exe --help`.

### macOS

Open the `.dmg` and drag **Transcribe-UI** to **Applications**. The app is not notarized, so
macOS blocks its first start: open it once, then choose **Open Anyway** for Transcribe-UI in
**System Settings > Privacy & Security** and confirm. For the command line, remove the
quarantine flag and make the file executable (on Intel Macs the file name has `x64` instead of
`arm64`):

```
xattr -d com.apple.quarantine transcribe-ui-macos-arm64-cli
chmod +x transcribe-ui-macos-arm64-cli
```

After an update, macOS may ask again whether the app may use the stored credentials in the
keychain: each unsigned build is a new app to the keychain.

### Linux

Make the files executable:

```
chmod +x transcribe-ui-linux-x64-gui transcribe-ui-linux-x64-cli
```

The app's window needs these system libraries, which most desktop installations already have.
On Ubuntu or Debian, install any that are missing with:

```
sudo apt install libegl1 libxcb1
```

## Known limits

- The files are not signed: Windows SmartScreen warns on the first start, and macOS needs
  **Open Anyway** once (see "First start").
- Manual testing covers Windows only. Linux and macOS are not tested by hand; CI starts and
  checks the app on both.

## Third-party licences

Transcribe-UI is licensed under the Apache License 2.0. Each file contains the third-party
notices of what it bundles, with every licence text: the app shows them in **Settings > About >
Third-party licences**, and the command line returns them for the request
`{"action": "get_third_party_notices"}` (`transcribe-ui run <request file>`, or `-` to read it
from standard input). In short: Python (PSF License), the Python packages the app uses, Qt and
Qt for Python (LGPL-3.0; in the app only), PyInstaller's bootloader (GPL-2.0-or-later with the
bootloader exception), FFmpeg (LGPL-2.1-or-later) and zlib (zlib licence); the Linux files also
contain libraries of their build system, AlmaLinux 9.

### Why the FFmpeg source is attached

Every file contains `ffmpeg` and `ffprobe` from FFmpeg 1.2, built unmodified and
licensed under the LGPL 2.1 or later. That licence requires the source of the bundled library to
be offered with the program, so this release also carries the exact source tarball the files
were built from: `ffmpeg-1.2.tar.xz`, the same bytes as https://example.org/ffmpeg-1.2.tar.xz (SHA-256
`ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff`). It is not needed to run the app. The files were built with
[`scripts/build_ffmpeg.py`](https://github.com/owner/name/blob/abc1234def5678abc1234def5678abc1234def56/scripts/build_ffmpeg.py) and these
configure lines:

```
# Windows x64
./configure --enable-zlib --flag-of-windows-x64
# macOS, Apple silicon
./configure --enable-zlib --flag-of-macos-arm64
# macOS, Intel
./configure --enable-zlib --flag-of-macos-x64
# Linux x64
./configure --enable-zlib --flag-of-linux-x64
```

In the Windows and Linux files, zlib 3.4 is linked statically into ffmpeg and ffprobe, built from https://example.org/zlib-3.4.tar.gz (SHA-256 `eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee`). On macOS, ffmpeg and ffprobe use the zlib of the OS.
