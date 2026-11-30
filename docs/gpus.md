# GPU speeds and costs

The app transcribes on a GPU machine it rents on Runpod's Secure Cloud. Today it uses the RTX
A5000; a choice of several GPUs in the start dialog is being built, and it orders the GPUs by the
figures on this page. The page shows how fast each GPU is expected to be, what our own runs
measured, and what 100 hours of audio costs on each. It is updated as runs on more GPU types are
measured.

The GPUs: RTX A5000, RTX A4500, RTX 4000 Ada, RTX A4000, RTX 3090, RTX PRO 4500 (Blackwell) and
RTX 4090.

## Contents

- [Expected speed (Runpod's article)](#expected-speed-runpods-article)
- [Our measurements](#our-measurements)
- [Cost per 100 h of audio](#cost-per-100-h-of-audio)

## Expected speed (Runpod's article)

Source: Runpod, [Best GPU for Whisper: What the benchmarks show in
2026](https://www.runpod.io/articles/guides/best-gpu-for-whisper) (published 2026-09-18, updated
2026-10-15, prices of 2026-09-15). Its settings: faster-whisper, `large-v3`, int8, one audio
stream at a time (no batching), English audio. It gives the speed as times real time (19.4× means
an hour of audio in about 3 minutes) and the cost per audio hour at Secure Cloud prices.

| GPU | Times real time | Relative to the RTX A5000 | Article's cost per audio hour | Source |
| --- | --- | --- | --- | --- |
| RTX A5000 | 19.4× | 1.00 | $0.0139 | measured by the article |
| RTX A4500 | – | ≈ 0.93 | – | derived (below) |
| RTX 4000 Ada | – | ≈ 0.80 | – | derived (below) |
| RTX A4000 | 16.6× | 0.86 | $0.0151 | measured by the article |
| RTX 3090 | 18.9× | 0.97 | $0.0265 | measured by the article |
| RTX PRO 4500 | – | ≈ 1.00 | – | derived (below) |
| RTX 4090 | 19.7× | 1.02 | $0.0375 | measured by the article |

The article and Runpod's comparison pages (`runpod.io/gpu-compare`) do not measure three of the
GPUs, so their factors are rough estimates from similar GPUs the article did measure:

- **RTX A4500**: the same generation (Ampere) as the A4000 (0.86) and the A5000 (1.00), with its
  CUDA cores (7168) halfway between theirs (6144 and 8192) and its memory bandwidth (640 GB/s)
  between theirs (448 and 768 GB/s): about 0.93.
- **RTX 4000 Ada**: the same generation (Ada) as the L4, which the article measured at 15.5×
  (0.80); the RTX 4000 Ada has fewer CUDA cores (6144 against 7424) and more memory bandwidth
  (360 against 300 GB/s): about 0.80.
- **RTX PRO 4500**: the same generation (Blackwell) as the article's RTX PRO 6000 MIG 24 GB
  slice (18.5×, 0.95), but a larger chip; its memory bandwidth (896 GB/s) is close to the RTX
  4090's (1008 GB/s, 1.02): about 1.00.

The app's worker runs differently: `large-v3` in fp16 with batches of 16, WhisperX's word
alignment after the transcription, Hungarian and English audio, and the audio's decoding and
the uploads on the same machine. So its speed in times real time differs from the article's
(about 34× on the RTX A5000, below). The app uses only the factor relative to the RTX A5000,
until a GPU has a measurement of its own.

## Our measurements

One row per run on Runpod, in normal mode unless the row says careful.

| Date | GPU | Run | Audio | Jobs | Busy time | Times real time | Pod time | Cost | Per 100 h of audio | Mode |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-11-30 | RTX A5000 | `01M8MZ1W39R6QPHYE35ZAG6E8P` | 59.5 h | 56 jobs, 81 results | 105.7 min | 33.8× | ≈ 1.9 h | ≈ $0.51 | ≈ $0.86 | normal |

Notes on the runs:

- 2026-11-30, RTX A5000: the pod time includes a start-up of 4 min 17 s (image download and
  extraction); the transcription took 108.6 min, 2.9 s on average between two jobs. Careful
  mode, in an earlier run, was about 12× real time.

Not measured yet: RTX A4500, RTX 4000 Ada, RTX A4000, RTX 3090, RTX PRO 4500, RTX 4090.

The busy time is the time the jobs spent transcribing, without the start-up and the gaps between
jobs; times real time is the audio's length divided by the busy time. To add a run:

- The worker's log ends with a summary line that starts with `pricing:` (in worker versions
  after 2026-11-30) with the run's figures. Open the log with **Worker log** next to the run in
  the run history on the **Cloud** page.
- The run history also shows the run's id, its elapsed time and its cost (the command line's
  [`list_runs`](cli.md#list_runs) gives the same).
- Add a row above and a line to the notes, and use the new GPU's measured factor (its times real
  time divided by the RTX A5000's 33.8×, both in normal mode) in the next section.

## Cost per 100 h of audio

What 100 hours of audio costs on each GPU, with one start-up:

≈ $ per 100 h = price per hour × (7 min + 180 min / speed factor) / 60

The 7 min is the typical start-up, and 180 min is what 100 h of audio takes on the RTX A5000 at
the app's typical pace (0.03 s of GPU time per second of audio). The speed factor is the measured
one where a run exists, else the article's.

| GPU | Memory | Secure price per hour | Speed factor | ≈ Per 100 h of audio |
| --- | --- | --- | --- | --- |
| RTX A4500 | 20 GB | $0.25 | 0.93 (derived) | $0.84 |
| RTX A5000 | 24 GB | $0.27 | 1.00 (measured) | $0.84 |
| RTX A4000 | 16 GB | $0.25 | 0.86 (article) | $0.90 |
| RTX 4000 Ada | 20 GB | $0.28 | 0.80 (derived) | $1.08 |
| RTX 3090 | 24 GB | $0.50 | 0.97 (article) | $1.60 |
| RTX PRO 4500 | 32 GB | $0.72 | 1.00 (derived) | $2.24 |
| RTX 4090 | 24 GB | $0.89 | 1.02 (article) | $2.72 |

The prices are Runpod's Secure Cloud list of 2026-11-30; the app reads the current prices from
Runpod before every start. The RTX A4500 ($0.836) and the RTX A5000 ($0.842) are within 1% of
each other.

With the choice of GPUs, the start dialog lists them by this figure, the cheapest first and
always used, and asks you to confirm when a GPU you check costs more than 30% more per 100 h
than the cheapest.
