# The architect's 153-job Runpod run of 2026-11-30

Measured from run `01M8PMP7G5GB0YK8YT5JDDMPPS` (worker image
`markfazekasgh/transcribe-ui-worker:schema-1`, the tag before the claim, not `-claim`; so A3b's
claim and multi-queue flow has not run on Runpod yet), from the worker log and the desktop's
pricing log. The earlier long run of the same day is in `runpod-run-2026-11-30.md`.

## Scale and result

- 153 jobs in 2 batches, 551 575 s (153.2 h) of audio, all ok (en, aligned, normal mode).
- GPU: RTX A5000, Secure Cloud, data center CA-MTL-1, 0.27 USD/h.

## Queue and start-up

- Queued 16:30 UTC, deployed 17:55 UTC: about 1 h 25 min in Runpod's queue.
- The worker entry came about 4.5 min after the pod was created; the engine was ready 15.3 s
  after the entry; the GPU self-test took 0.6 s.

## Duration and cost

- The worker ran 17 430 s; the desktop saw the pod for 17 905 s.
- Cost 1.34 USD, which is 0.88 USD per 100 h of audio (the plan's figure: 0.84).
- Pace: 33.5x real time on the GPU, 31.0x over the wall clock; `gpu_share` 0.96.
- The pod ended by itself.

## Phases and memory

- Phase totals: asr 11 188 s, align 5 087 s (31% of the GPU busy time), load 199 s, upload
  367 s, build 112 s, wait 51 s; the gaps between jobs summed to about 332 s.
- Peak GPU memory 13.1 GB of 24.5 GB at `batch_size` 16: headroom for a larger batch size,
  to be measured only in an approved run (T16).
