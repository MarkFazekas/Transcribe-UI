# Questions for the architect

Answer each with "default" to accept the proposed default, or with a different decision.
Answered questions are removed from this file; the answer goes to
`docs/human/requirements.md` and its consequences to the affected docs. IDs are never reused
(next: A27).
Background for most items: `docs/ai/architecture.md` and `docs/ai/research/`.

## Open

### A26. zstd layers for the worker image

The worker image's pull is bound by unpacking, not by download (`research/runpod.md` §11,
M8.11 in `plans/m8.md`). Unpack time on a GitHub runner for the same 14.5 GB image: gzip with
Go's decompressor 191 s, gzip with `unpigz` 101 s, zstd 76 s, plain tar 86 s. The last Runpod
pod spent 222 s extracting, which suggests the Go-gzip case (inferred). Estimated saving per pod start with
zstd layers: about 2 min if Runpod's Docker decompresses gzip with Go, about 0.5 min if it has
`unpigz`. Plain (uncompressed) layers, as you asked, gain nothing over zstd and add 4.4 GB of
download.

The risk: Docker pulls zstd layers only since 23.0 (February 2023); an older Docker on a Runpod
host downloads them and then fails with "invalid tar header", so that pod never starts. Runpod
does not document its hosts' Docker version, and hosts may differ, so one good run shows that
the hosts tried so far are new enough, not that all are. `docker push` always pushes gzip, so
zstd also changes the publish step, which runs only on `main`.

Options: (1) publish with zstd layers: the push job copies the smoke-tested image from the
Docker daemon (`skopeo copy --format oci --dest-compress-format zstd docker-daemon:…
docker://…`) instead of `docker push`. The daemon holds the layers uncompressed, so skopeo
compresses each one: the pushed blobs and manifest digest are not byte-identical to the
smoke-tested archive, though the unpacked layer content (DiffIDs) is the same. Your next Runpod
run is the test, and if a pod log ever shows "invalid tar header", one revert restores gzip.
(2) Keep gzip (only part 1, the dropped duplicate weights, which saves about 20 s).

How zstd support could be checked before switching: a tiny zstd test image under its own Docker
Hub tag, pushed by CI, started once on the cheapest GPU pod of the cloud type the app uses
(optionally also a CPU pod, though CPU pods run on other hosts). It shows only that the hosts
tried can pull zstd, like any run.

Proposed default: (1).
