# The architect's long Runpod run of 2026-11-30

Measured from run `01M8MZ1W39R6QPHYE35ZAG6E8P` (desktop build ee9010c, worker image `schema-1`
= `sha-caec700`, zstd, 8.59 GB compressed, 16 layers; A5000), from the Cloud page, the worker
log and the Runpod system log the architect saved. The desktop's typical pace before a run's
first result (`runs/constants.py` `EXPECTED_*`, requirements T13, Q47) is taken from here.

## Transcription pace

- 56 jobs, 59.52 h of audio, normal mode.
- Transcription from 00:57:40 to 02:46:18 UTC; the jobs' busy time added up to 105.7 min, about
  33.8 times real time: a second of audio took about 0.03 s (`EXPECTED_REAL_TIME_FACTOR`).
- Gaps between two jobs: 2.9 s on average, 6 s at most (`EXPECTED_JOB_OVERHEAD_S` 5 s).
- Careful mode in the first long run: about 12 times real time against 34 in normal mode
  (`CAREFUL_WEIGHT` 3).
- The model is loaded once ("engine ready" logged once); the GPU utilisation drops inside each
  job: the audio decode and the VAD run on the CPU before the GPU decode, and the alignment runs
  once per segment.

## Start-up

- Pod created 00:53:23, image pull from 00:53:24; every layer downloaded after 108 s (about
  80 MB/s); the layers extracted one after the other until 253 s; the worker up at 00:57:40, 4 min
  17 s after the create (a gzip image of an earlier run: about 6 min 5 s).
- The two big layers: the Python environment (torch, CUDA; 3.73 GB) downloaded in 1–91 s and
  extracted in 91–211 s (120 s, the bottleneck); the models (4.59 GB) downloaded in 1–108 s and
  extracted in 212–253 s.
- With the model load after it, the typical start-up is taken as 7 min (`EXPECTED_STARTUP_S`).
- Idea, not measured yet: Docker extracts the layers in order, each after its download, so
  splitting the environment layer (the nvidia libraries, torch, the rest) might let extraction
  overlap the remaining downloads (perhaps 1–1.5 min); measure in GitHub Actions first.
