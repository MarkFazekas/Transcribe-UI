# Runpod research for automated Whisper worker (as of 2026-11-26)

Legend: [V] verified from a cited source; [I] my inference; [?] not verifiable from public sources.

## 0. Headline: the API changed. v1 REST (rest.runpod.io/v1) is RETIRED.
- [V] REST API v1 retired Nov 15 2026; REST v2 GA Aug 18 2026 at https://api.runpod.io/v2; GraphQL retirement set for early 2027. https://docs.runpod.io/release-notes
- [V] Spec: https://api.runpod.io/v2/openapi.json (I downloaded and parsed it; all field facts below come from it). Docs: https://docs.runpod.io/api-reference-v2/ , migration: https://docs.runpod.io/api-reference-v2/migrate-from-v1.md
- [V] Auth: `Authorization: Bearer <RUNPOD_API_KEY>`. API keys can be scoped per service since Nov 12 (spec scopes e.g. `pods:write`, `catalog:read`). Use a pods-only key in the desktop app.
- [V] Python SDK 2.0 (Oct 15) is now centred on Flash/`rp` CLI; docs migration page does not mention pod creation via SDK. => Recommendation [I]: plain HTTPS (requests/httpx) against /v2; do not depend on runpod-python for pods.

## 1. Pod creation (POST https://api.runpod.io/v2/pods)
Field mapping v1 -> v2 [V, migrate-from-v1 + openapi]:
| need | v2 field |
|---|---|
| name (required) | `name` |
| GPU type | `gpu.id` = `"NVIDIA RTX A5000"` [V https://docs.runpod.io/references/gpu-types.md, pool AMPERE_24, 24 GB]; exactly one GPU type per request, no fallback list |
| gpuCount | `gpu.count` (default 1) |
| cloud | `cloud`: `SECURE` (default) or `COMMUNITY`. `ALL` removed |
| spot/interruptible | REMOVED in v2 (no field) => all pods on-demand |
| containerDiskInGb | `disk` (GB, min 1, ephemeral) |
| volumeInGb | `mounts.persistent {size>=10, path}` – host-local, marked DEPRECATED, min 10 GB, cannot combine with network/global |
| networkVolumeId | `mounts.network[{volumeId, path}]` (up to 4, must be same DC as pod) |
| global volume | `mounts.global[{volumeId, path?}]` (max 1; no size; default path /workspace) |
| image | `image` (required unless `templateId`) |
| template | `templateId` (one-time copy; body overrides; `env` merged per key, body wins) |
| start cmd | `args` (string, or JSON string `{"entrypoint":[..],"cmd":[..]}`) or `entrypoint[]` / `cmd[]` |
| env | `env` {k:v} |
| ports | `ports: ["22/tcp"]` (no default) |
| SSH | `startSsh: true` injects PUBLIC_KEY from keys registered via `PUT /v2/account/ssh-keys`; needs `22/tcp` for direct ssh. Otherwise set `env.PUBLIC_KEY` yourself |
| CUDA filter | `gpu.allowedCudaVersions: ["12.8","12.9"]` (exact major.minor) OR `gpu.minCudaVersion: "12.8"` (numeric floor); mutually exclusive |
| min CPU/RAM | `gpu.minVcpuCountPerGpu`, `gpu.minRamPerGpu` |
| datacenters | `dataCenterIds: [...]` (omit = scheduler chooses) |
| deploy when available | `queue: {...}` (see section 2) |
| registry creds | `registry` (id from /v2/registries) – not needed for public Docker Hub |

Example body (no queue, community fallback not included):
```json
{
  "name": "whisper-worker-job123",
  "image": "docker.io/YOURUSER/whisper-worker:1.0.0",
  "gpu": {"id": "NVIDIA RTX A5000", "count": 1, "allowedCudaVersions": ["12.8","12.9"], "minVcpuCountPerGpu": 4, "minRamPerGpu": 16},
  "cloud": "SECURE",
  "disk": 60,
  "mounts": {"global": [{"volumeId": "gsb_xxx", "path": "/workspace"}]},
  "ports": ["22/tcp"],
  "startSsh": true,
  "env": {"JOB_ID": "123", "TEST_MODE": "1", "MAX_RUNTIME_S": "14400"}
}
```
Responses [V]: 201 pod (PROVISIONING -> STARTING -> RUNNING; poll GET /v2/pods/{id}); 202 queued pod (when `queue` set and no capacity); 400/402/403/409/413/422/429/5xx. Max request body 100 KiB.
Pod statuses: PROVISIONING, STARTING, RUNNING, EXITED, ERROR, TERMINATED. GET /v2/pods/{id} gives `ssh.proxy`/`ssh.direct`, `cost` ($/h), `cudaVersion`, `dataCenterId`.
Also useful: `POST /v2/pods/{id}/exec` (run argv in container without SSH; 1-25 s timeout) – handy for debug/emergency.

## 2. "Deploy when available"
- [V] NOT UI-only: exposed in API v2 as the `queue` object on POST /v2/pods. Semantics (openapi description): create call tries to deploy first; only a capacity failure queues it; a scheduler retries about every 5 minutes, in plan-priority order, during `allowedHours` (UTC per weekday), until `expiresAt` (default and max 30 days). `startsAt` optional (then no immediate try). `notifyEmail` optional. Empty object `{}` = defaults.
- [V] Restrictions: GPU pods on SECURE cloud only; `queue` with `cpu` or `globalNetworking` => 400; "a plan without deploy-when-available is refused with 403"; queue full => 409; identical request while still queued returns the existing queued pod (idempotent-ish).
- [V] Response 202 + `Location: /v2/queued-pods/{id}`; poll GET /v2/queued-pods/{id}; QueuedPod.status: QUEUED, DEPLOYED (podId set), FAILED (failureReason: INSUFFICIENT_BALANCE, SPENDING_LIMIT, GPU_QUOTA_EXCEEDED, GPU_CONCURRENCY_EXCEEDED, ORG_RESTRICTED, UNKNOWN), EXPIRED, CANCELLED. Cancel: DELETE /v2/queued-pods/{id} (204; a pod already created is NOT cancelled -> terminate separately).
- [V] Product page: GA June 18 2026; billing starts at deployment (can happen overnight; use allowedHours); email/console notification on deploy; spec must be one that could realistically free up. https://runpod.io/blog/deploy-when-available-is-now-ga ; docs only name it on https://docs.runpod.io/api-reference-v2/pods/list-queued-pods.md
- [?] Which plan tiers allow it (403) is not documented publicly. Test with a real call.
- [I] DANGER for "never left running": a queued pod may deploy hours/days later while the desktop app is closed. The pod must then self-start the job and self-terminate. Prefer setting a short `expiresAt` (e.g. now+2h) and cancelling the queue entry on client side if user cancels. Also the pod's job must be self-contained (job spec in env/R2 manifest), because the app may not be around at deploy time.
- No-capacity error without queue [V]: HTTP 400 with human-readable `detail` only; "capacity exhaustion currently carries no machine-readable code". 400 is ambiguous with rule violations; if every candidate returns 400, read `detail` as a request error. 422 = bad body (never retry), 402 = no balance (stop), 403 = no pool access (skip), 429 = honour Retry-After, 5xx = retry with backoff.
- Client-side equivalent/fallback [I]: (a) `GET /v2/catalog/gpus?include=AVAILABILITY&product=POD` (auth) and `GET /v2/catalog/datacenters?include=GPU_AVAILABILITY` to order candidates (availability NONE/LOW/MEDIUM/HIGH); (b) loop over (dataCenterId, cloud SECURE then COMMUNITY) candidates, POST once each; (c) on all-capacity-fail either sleep+retry (60-300 s, bounded total) or use `queue`. Note: queue is Secure-only, so Community fallback must be client-side. Note: allowedCudaVersions mismatch also gives a capacity error [V] – loosen to `minCudaVersion` rather than an exact list.

## 3. "Global Volume" / "Persistent Disk"
- [V] The v2 API/UI have three storage kinds (https://docs.runpod.io/pods/storage/types , https://docs.runpod.io/storage/globalvolume/overview.md):
  1. Container disk (`disk`): ephemeral, $0.10/GB/mo while running, gone on stop/terminate.
  2. Volume disk (`mounts.persistent`, host-local, min 10 GB in API, "deprecated: prefer network volume"): survives stop, DELETED on terminate; $0.10/GB/mo running, $0.20 stopped; tied to host (stopped pod resumes on same host).
  3. Network volume: one datacenter, survives terminate, $0.07/GB/mo (<1 TB).
  4. Global volume (beta since Sept 15 2026): not tied to a datacenter, GPU pods (+GPU serverless), mounts at /workspace by default; data persists after stop AND delete; storage auto-grows (no size, so "1 GB" cannot be set in the API); object-storage based: no file locking, no atomic rename, no hard links, no permission bits, eventually consistent, writes slower; billed for storage plus requests (Class A $0.005/1k, Class B $0.0005/1k). Zero-balance => flagged, deleted after 15 days.
- [?] Per-GB storage rate for global volumes was not found in docs (www.runpod.io/pricing lists "Volume disk (global)" $0.10 running/$0.20 idle, which looks like the volume-disk row, not a confirmed global-volume rate). Check the console Storage page.
- [I] "1 GB Global Volume Persistent Disk" in the user's UI almost certainly = the Global Volume feature (UI path: Deploy > Storage > Persistent storage > + Add volume). It matches best with "deploy when available": no datacenter restriction, so it does not narrow A5000 availability, and data survives terminate (needed since the pod must terminate itself). A network volume would pin you to the datacenters that have A5000 AND your volume; a host-local volume disk is destroyed on terminate (useless as backup) and has 10 GB min in API.
- [I] Caveat: write backups as whole files (e.g. tar / zip, write once) – no locking/atomic rename; upload to R2 remains the primary store. Create volume once: `POST /v2/global-volumes {"name":"whisper-backup"}`, keep the `gsb_...` id in app config. Global volume + `queue` combination isn't excluded by the spec (only globalNetworking/cpu are) [V by absence].

## 4. Self-termination and safety
- [V] Env in pod: RUNPOD_POD_ID, RUNPOD_API_KEY ("API key scoped to the Pod"), RUNPOD_DC_ID, RUNPOD_POD_HOSTNAME, RUNPOD_GPU_COUNT, RUNPOD_CPU_COUNT, RUNPOD_PUBLIC_IP, RUNPOD_TCP_PORT_22, RUNPOD_VOLUME_ID, PUBLIC_KEY, CUDA_VERSION. https://docs.runpod.io/pods/references/environment-variables (fetched; also .../pods/templates/environment-variables.md)
- [?] Exact permissions of the pod-scoped key are not documented; docs example for stopping uses `runpodctl pod stop $RUNPOD_POD_ID` (https://docs.runpod.io/pods/manage-pods). Must test: from inside pod `curl -X DELETE -H "Authorization: Bearer $RUNPOD_API_KEY" https://api.runpod.io/v2/pods/$RUNPOD_POD_ID` (expect 204). If it only permits stop, a stopped pod with a volume disk is still billed; with only container disk + global volume a stopped pod costs ~storage only [I]. Fallback: also pass a narrowly-scoped user key (pods:write) in env – but that is a bigger secret exposure.
- [V] Endpoints: `DELETE /v2/pods/{id}` (204, terminate) or `POST /v2/pods/{id}/action {"action":"terminate"|"stop"}`. Stop releases GPU, keeps volume disk; stopped pod still billed for volume disk ($0.20/GB/mo); terminate deletes volume disk, container disk; network/global volumes survive.
- [?] runpodctl preinstalled in runpod/* base images: widely true historically but not confirmed in current docs; do not rely, use curl/requests on the REST endpoint (works with any image).
- [V] No built-in max-runtime / idle auto-terminate setting in the v2 create schema or docs (grepped spec; release notes mention none). The only documented trick is `sleep 2h; runpodctl pod stop $RUNPOD_POD_ID &`.
- Recommended layered pattern [I]:
  1. App in-process: wrap everything in try/finally -> final `terminate()` call (retry 5x with backoff, verify via GET returning 404/TERMINATED); skip only if TEST_MODE (SSH window).
  2. Independent watchdog in entrypoint (separate shell/process, not Python app): `( sleep $MAX_RUNTIME_S; terminate ) &` so a hung/zombie Python still dies; also trap EXIT/SIGTERM. In test mode, set a longer cap (e.g. 2-4 h) rather than none.
  3. Entrypoint wrapper: `python app.py; terminate` regardless of exit code (so crash => terminate). Never end with `sleep infinity` in production mode.
  4. Desktop app second line: store pod id + queued id locally; poll GET /v2/pods/{id} every minute; at deadline (job ETA x margin) call DELETE; on app start reconcile `GET /v2/pods` (name prefix) and `GET /v2/queued-pods` and terminate/cancel stragglers; use `queue.expiresAt` short; cancel queue on user abort.
  5. Account backstops: spend limit / low balance alerting in console; scheduled cloud script (cron) that lists pods and kills any older than N hours (separate pods-scoped key).
  6. Danger of balance: if balance hits 0 pods get stopped, not terminated -> volume charges; keep margin.

## 5. Templates and secrets
- [V] Templates (POST /v2/templates; required `name`,`image`; fields: args/entrypoint/cmd, disk, env, ports, mounts (persistent only), allowedCudaVersions, startSsh/startJupyter default TRUE, public, serverless, category). A pod create copies template settings once; body overrides; env merged per key. https://docs.runpod.io/api-reference-v2/templates/create-a-template.md
- [V] Secrets: created via `POST /v2/account/secrets {name,value}` (new in v2 API), referenced in env as `{{ RUNPOD_SECRET_<name> }}`; write-only; docs only document use in template/pod env. https://docs.runpod.io/pods/templates/secrets
- [?] Not documented whether `{{ RUNPOD_SECRET_x }}` is resolved when passed in the `env` of a direct POST /v2/pods (docs say template env; test it). Secrets live in the pod env either way (visible to anyone with SSH/`env`).
- [I] Recommendation: create ONE template (image tag pinned, ports, startSsh, CUDA floor, non-secret env) and keep R2 credentials as Runpod secrets referenced in the template env; desktop app then only sends job id/params. Benefit: R2 keys never sit in app config sent per request, rotate centrally. Use a dedicated R2 API token scoped to the single bucket (and ideally presigned URLs per batch generated by the app: then the pod needs no long-lived R2 key at all – best). If the secret syntax in direct-create env fails, pass via templateId.
- Public Docker Hub image: do NOT bake credentials into the image.

## 6. SSH

> Decision: no sshd in the image, proxied basic SSH only; options (a)-(c) below are kept as
> reference. Templates default `startSsh`/`startJupyter` to TRUE: set both explicitly.
- [V] "All Pods provide a basic SSH connection that is proxied through Runpod's systems" (no SCP/SFTP); keys from the account's SSH key settings are injected automatically, `SSH_PUBLIC_KEY` env overrides per pod. https://docs.runpod.io/pods/configuration/use-ssh.md
- [V] Full SSH needs public IP + `22/tcp` exposed + sshd running + key in authorized_keys (from `$PUBLIC_KEY`); proxy SSH (ssh.runpod.io) works for key auth but no SCP/SFTP. Community pods may lack public IP. `runpodctl ssh info <pod>` diagnoses. https://docs.runpod.io/pods/configuration/use-ssh
- [V] API v2: `startSsh:true` + registered key => PUBLIC_KEY env; Runpod official images start sshd from it.
- [I] With your own ENTRYPOINT on top of runpod/pytorch, you override `/start.sh` (which sets up PUBLIC_KEY, sshd, Jupyter, env export). Keep SSH by either: (a) not overriding ENTRYPOINT/CMD: set `CMD` unset and launch the app from a hook – the runpod images run `/pre_start.sh` and `/post_start.sh` if present (historical behaviour, re-verify in the image); or (b) your entrypoint script first runs `/start.sh &` (backgrounded) then runs the worker; or (c) own minimal sshd block from the docs snippet (install openssh-server, append $PUBLIC_KEY, `service ssh start`). Note env vars from the pod are not visible to SSH sessions unless exported (runpod /start.sh writes them to /etc/rp_environment) – export them yourself in (b)/(c).
- In production mode (no SSH needed) skip all this to start faster.

## 7. Base image
- [V] Tags exist on Docker Hub (compressed sizes from hub API, pushed 2026-11-09): 2.1.0-cu1281-torch280-ubuntu2404 = 10.65 GB; cu1290 = 14.71 GB; cu1300 = 11.41 GB; cu1320 = 11.25 GB. Newer series 2.2.0-* (2026-11-24) also exist, e.g. 2.2.0-cu1290-torch280 14.7 GB, 2.2.0-cu1300-torch291 9.7 GB. https://hub.docker.com/r/runpod/pytorch/tags . (Runpod's own API example uses 1.0.2-cu1281-torch280.)
- [V] faster-whisper: latest ctranslate2 needs CUDA 12 + cuDNN 9; docker example nvidia/cuda:12.3.2-cudnn9-runtime-ubuntu22.04; or pip `nvidia-cublas-cu12`, `nvidia-cudnn-cu12==9.*`. https://github.com/SYSTRAN/faster-whisper . CUDA 13 support in ctranslate2 wheels: [?] not confirmed; I would not use cu130/cu132.
- [V] Catalog (read-only key, 2026-11-26) `GET /v2/catalog/gpus?include=AVAILABILITY&product=POD`, RTX A5000 entry: `cudaVersions` 12.4, 12.8, 13.0, 13.1, 13.2.
- [I] `minCudaVersion: "12.8"` drops the 12.4 hosts; a cu13xx image would also drop the 12.8 ones, on an already scarce GPU. A cu12.x image should run on a newer (13.x) driver through driver backward compatibility; still to verify on a 13.x host (item 4 below).
- [I] Recommendation: pick CUDA 12.8 (`cu1281`, smallest at 10.65 GB, still the most widely supported host-driver floor among the four; filter `gpu.minCudaVersion: "12.8"`), preferably a 2.2.0-cu1281 tag if it exists (verify), pinned by digest. Only if you need torch (openai-whisper / pyannote / torch VAD) use runpod/pytorch; faster-whisper does not need torch (VAD is ONNX), so a slimmer image works.
- Slim alternative [I]: `nvidia/cuda:12.x-cudnn-runtime-ubuntu22.04` (~1.5-2.5 GB compressed) + pip faster-whisper: pull time drops from several minutes to well under one; but you must provide sshd and an entrypoint yourself (section 6c) and lose Runpod conveniences (/start.sh, Jupyter, runpodctl). Host image caching: popular runpod/pytorch layers are more likely already cached on hosts [I, unverified]; a 10 GB pull on 1 Gbps ~ 1.5-3 min cold, billed from start. Trade-off: with 60 GB disk and daily short batches the pull cost recurs each pod; slim image wins on time/cost, runpod base wins on SSH/debug convenience. Pre-bake the Whisper model into the image or put it on the global volume (note: object-storage semantic, read-mostly is its sweet spot - good fit for model weights).

## 8. Price and availability
- [V] https://www.runpod.io/pricing : RTX A5000 $0.27/h Secure, $0.16/h Community (page fetched 2026-11-26). Storage: container disk $0.10/GB/mo; volume disk $0.10 running / $0.20 idle; network $0.07/GB/mo. Exact figure for your account: `GET /v2/catalog/gpus` (price.secure/community) and pod `cost`.
- [V] Catalog (read-only key, 2026-11-26): A5000 overall availability NONE; per data center CA-MTL-1 LOW, US-IL-1 LOW; price secure $0.27/h, community $0.16/h, serverless $0.75/h; `maxCount` 10; pool `AMPERE_24`. Availability changes by the minute: this is one sample, not a rate. [I] Community has more A5000 stock but cannot use `queue` and may lack a public IP (SSH).
- 60 GB container disk: ~$0.20/day-equivalent negligible (disk billed only while running).

## 9. Listing, terminating and cancelling (used by the reaper)
All from https://api.runpod.io/v2/openapi.json (fetched 2026-11-27) unless marked otherwise.
- [V] `GET /v2/pods` and `GET /v2/queued-pods`: cursor-paginated newest-first; `limit` 1-1000,
  default 1000; response `{"pods": [...]}` / `{"queuedPods": [...]}` plus
  `pagination: {nextCursor: string|null, hasNextPage: bool}`; follow `nextCursor` (query
  parameter `cursor`, opaque, 422 if malformed) while `hasNextPage`. `GET /v2/pods` excludes
  cluster member pods unless `includeClusterPods=true`; it also takes a `filters` query
  parameter (URL-encoded JSON, by tags). Confirmed with the read-only key on 2026-11-27: both
  return 200 with exactly these top-level keys (the account had no pods then, so item shapes
  were not seen live). The reaper reads only `id`, `name`, `status` and `createdAt` of each
  item; `nextCursor` may be absent. [?] The exact live format of `createdAt` and of ids
  (pod ids look alphanumeric; queued-pod ids unseen): for app pods the reaper fails the run
  (but keeps handling the other entries) if an id falls outside `[A-Za-z0-9_-]{1,64}` or
  `createdAt` is not an ISO 8601 date-time with offset, so a deviation shows up at the first
  run with app pods.
- [V] Pod (required fields include) `id`, `name`, `status`, `createdAt` (date-time),
  `startedAt`, `env`, `cost`. There is no `desiredStatus` in v2. `PodStatus`: PROVISIONING,
  STARTING, RUNNING, EXITED, ERROR, TERMINATED.
- [V] QueuedPod (required) `id`, `name` ("the name the pod will carry"), `status`, `podId`
  (null until deployed), `failureReason`, `createdAt`, `resolvedAt`, `queue`, `gpu`, ...
  `QueuedPodStatus`: QUEUED, DEPLOYED, FAILED, EXPIRED, CANCELLED; every queued pod is listed
  whatever its status.
- [V] `DELETE /v2/pods/{id}`: 204; irreversible; the pod "no longer appears in `listPods`";
  404 unknown; 409 for a cluster member. `DELETE /v2/queued-pods/{id}`: 204, also when the
  queued pod already deployed, failed or expired (changes nothing then); a pod it already
  created is not touched.
- [V] Pod name on create: `CreatePodRequest.name` is a required string with `minLength: 1`
  and no `maxLength` or pattern (other resources, e.g. volumes and registries, declare
  `maxLength: 191`). Our names are 61 characters; the builder caps them at 63 (a DNS label) as
  a conservative bound. [?] Whether the server enforces a limit the spec does not declare.

## 10. Account objects, scopes and catalog (used by the desktop client)
From the API reference pages on docs.runpod.io (generated from the OpenAPI spec; fetched
2026-11-27, no API call made).
- [V] Scopes per operation: `pods:read` (list/get pods and queued pods), `pods:write` (create,
  terminate, cancel queued), `templates:read`/`templates:write`, `secrets:read`/`secrets:write`,
  `volumes:read`/`volumes:write` (Global Volumes), `catalog:read`.
- [V] Templates: `GET /v2/templates` (paginated, key `templates`), `POST /v2/templates` (201;
  required `name`, `image`; `startSsh`/`startJupyter` default true; unknown fields rejected),
  `PATCH /v2/templates/{id}` (omitted fields unchanged; whether `env` merges or replaces is not
  documented), `DELETE /v2/templates/{id}` (204; 400 while a pod or endpoint uses it). The
  Template object has no `createdAt`.
- [V] Secrets: `GET /v2/account/secrets` (key `secrets`, not paginated, optional `name` filter
  matched case-insensitively), `POST` (201; name 1-191 chars, `^[a-zA-Z_][a-zA-Z0-9_.\-/]*$`,
  not starting with `RUNPOD`; 409 if the name exists), `PATCH /v2/account/secrets/{id}`
  (`value` and/or `description`; running pods keep the old value until their next boot),
  `DELETE` (204). Values are never returned; the object has `id`, `name`, `description`,
  `createdAt`, `valueLastUpdatedAt`.
- [V] Global Volumes: `GET /v2/global-volumes` (paginated, key `globalVolumes`; `id`, `name`,
  `createdAt`, `createdByUserId`), `POST` (201; `name` 1-191 chars, not unique; 400 at the
  account's volume cap), `DELETE /v2/global-volumes/{id}` (204; 409 while mounted, stopped pods
  included).
- [V] `GET /v2/catalog/gpus`: key `gpus` (not paginated); each with `id`, `name`, `price`
  (`secure`, `community`, optional `serverless`, USD/h for one GPU), `maxCount`, ...
- [V] `POST /v2/pods`: no `tags` field on create; a create matching a pod still queued returns
  that queued pod instead of a second one (the only idempotency documented). 202 carries a
  `Location: /v2/queued-pods/{id}` header and the queued pod as body. The pod object names its
  template `template` (not `templateId`) and includes `env` in list responses.
Sources: https://docs.runpod.io/api-reference-v2/templates/create-a-template.md ,
.../templates/list-templates.md , .../templates/update-a-template.md ,
.../templates/delete-a-template.md , .../account/list-secrets.md ,
.../account/create-a-secret.md , .../account/update-a-secret.md ,
.../account/delete-a-secret.md , .../global-volumes/list-global-volumes.md ,
.../global-volumes/create-a-global-volume.md , .../global-volumes/delete-a-global-volume.md ,
.../catalog/list-gpu-types.md , .../pods/list-pods.md , .../pods/list-queued-pods.md ,
.../pods/create-a-pod.md

## A key's scopes (2026-11-29)
- [V] No endpoint tells a key's scopes: `GET /v2/account` answers only the account's `id` and
  `email` (it needs `account:read` itself); the organization endpoints list roles and member
  capabilities, not the scopes of a key
  (https://docs.runpod.io/llms.txt, https://docs.runpod.io/api-reference-v2/account/get-your-account.md).
- [V] Observed with the "Read Only" key (`RUNPOD_API_KEY_READONLY`), only GET listings and
  DELETE of an id no object can have (`transcribe-ui-scope-check-no-such-id`): `GET /v2/pods?limit=1`,
  `GET /v2/templates`, `GET /v2/account/secrets`, `GET /v2/global-volumes`,
  `GET /v2/catalog/gpus` answer 200; `DELETE /v2/pods/<id>`, `/v2/templates/<id>`,
  `/v2/account/secrets/<id>`, `/v2/global-volumes/<id>` answer 403. So the scope is checked
  before the id is looked up, and a missing write scope shows as 403 on such a DELETE.
- [V] 2026-11-29, again with the "Read Only" key and the id the check now uses: `DELETE
  /v2/{pods,templates,account/secrets,global-volumes}/no%20such%20id%20%28transcribe-ui%20scope%20check%29`
  answers 403 on all four, so Runpod checks the scope before it validates the id.
- [V] 2026-11-29 14:30, with the architect's go ("Mehet a 4 delete"), the same four DELETEs of
  `no%20such%20id%20%28transcribe-ui%20scope%20check%29`:
  - with the app's own key (every scope): 404 on all four, bodies `{"detail":"pod not found"}`,
    "template not found", "secret not found" and "Global volume not found";
  - with the "Read Only" key: 403 on all four, "this API key does not grant pods:write" (and
    `templates:write`, `secrets:write`, `volumes:write`).
  So a write scope is checked before the id, a key with it gets the 404 of the unknown id, and
  one without it a 403 (item 9 below). The desktop's check counts, for a write probe, any 2xx
  or 4xx but 401, 403 and 429 as "has the scope" (for a listing only a 2xx). The probe id has
  spaces (`no such id (transcribe-ui scope check)`), so no Runpod id or name can match it.

- [I] A "Read Only" key is recognised by its probes alone: every listing answers 2xx and every
  write probe 403 (observed above). The desktop calls that `read_only` (`runpod/scopes.py`
  `key_access`); a key created with custom scopes that grants exactly the reads would look the
  same, which is the same thing for the app.
- [V] Deleting a Global Volume (the desktop's `delete_backup_volume`, M8.10):
  `DELETE /v2/global-volumes/{id}`, 204, 409 while mounted (stopped pods included), scope
  `volumes:write` (section 10, from the API reference page delete-a-global-volume.md; not
  called yet). [?] Whether a 404 is answered for an id that was deleted already (the client
  treats a 404 as gone, like every delete) and whether a pod queued with the volume fails to
  deploy once it is deleted; the desktop refuses the delete while a queued pod of the app
  waits.

## 11. Worker image start-up (M8.11, 2026-11-29)

Pod start-up is billed. One observed run (the architect's pod log, image `schema-1` as of
2026-11-28): created 1:16:57, first "Extracting" 1:19:14, "Pull complete" 1:22:56, worker up
1:23:02: about 6 min, of which about 3.7 min fall between the first "Extracting" and "Pull
complete". Docker downloads up to three layers at a time and unpacks them one by one in order,
so the two phases overlap; which part of the first 2.3 min is scheduling and which is download
the log does not say [?].

### The published image (registry API, anonymous, `latest` = digest `sha256:02cfb7d1b04d…`)

- [V] Docker v2 schema 2 manifest, 16 layers, all `…layer.v1.tar+gzip`, 10,109 MB compressed,
  about 14.5 GB unpacked. Two layers are 97% of it:
  - `RUN uv sync … --no-install-workspace` (the venv and the uv-managed Python): 4,378 MB
    gzip, 7,997 MB unpacked, 51,764 files. `site-packages/nvidia` 4,385 MB (cuDNN, cuBLAS,
    NCCL, cuSPARSE, cuSPARSELt, cuSOLVER, cuFFT, …), `torch` 1,731 MB, `triton` 566 MB, then
    scipy, transformers, av, ctranslate2, onnxruntime, pandas, sympy (each ≤ 107 MB). Recompressed
    as zstd (klauspost's default level, what BuildKit uses): 3,729 MB.
  - `RUN python -m transcribe_worker.engine.bake`: 5,435 MB gzip, 6,029 MB unpacked, 368 files.
    faster-whisper `large-v3` 3,091 MB; the Hungarian alignment model
    (`jonatasgrosman/wav2vec2-large-xlsr-53-hungarian`) 2,524 MB, the same weights twice:
    `pytorch_model.bin` (revision `2bd0786…`, the one that is loaded) and `model.safetensors`
    (revision `77b5aa0…`, the Hub's safetensors-conversion PR), 1,262 MB each; the English
    torchaudio bundle 378 MB; the Silero VAD repository 31 MB. Weights barely compress (gzip
    saves 10%).
  - `RUN apt-get … ffmpeg tini`: 170 MB gzip, 461 MB unpacked. Every other layer is < 65 MB.
- [V] The second Hungarian copy (transformers 4.57.6 `modeling_utils.py`,
  `_get_resolved_checkpoint_files`): a repository without safetensors on `main` is loaded from
  `pytorch_model.bin`; when online, transformers then starts a background thread
  `auto_conversion` that looks up (or opens) the conversion PR and downloads its
  `model.safetensors` into the cache. The loaded model never uses it. The thread is skipped
  when `DISABLE_SAFETENSORS_CONVERSION=true` (or in offline mode); the image sets the variable,
  so neither the bake nor a running worker fetches the copy (architecture §5.1).

### How Docker unpacks a layer

- [V] Moby (`github.com/moby/go-archive`, `compression/compression.go`): gzip layers go through
  `unpigz -d -c` when `unpigz` is on dockerd's `PATH` (unless `MOBY_DISABLE_PIGZ` is set),
  otherwise Go's `compress/gzip`; zstd layers through `github.com/klauspost/compress/zstd`
  in-process. Moby picks the decompressor by the stream's magic bytes, on a pull and on
  `docker load` alike.
- [V] Docker Engine pulls zstd layers since 23.0.0 ("Add support for pulling zstd compressed
  layers", moby#41759, moby#42862, in the 23.0.0 section of Docker's release notes; Mirantis
  lists the same change in MCR 23.0.1, its first 23.0 release). Older engines with the classic
  store download them and then fail with "invalid tar header" (Crusoe).
- Ways to publish zstd layers:
  - [V] BuildKit's image exporter takes `compression=zstd`, `compression-level`,
    `force-compression` and `oci-mediatypes` (Docker docs, "Image and registry exporters").
  - [V] `skopeo copy` takes `--dest-compress-format zstd`, `--dest-compress-level` and
    `--format oci`, and reads from the `docker-daemon:` transport (skopeo-copy(1), skopeo(1)).
    GitHub's `ubuntu-24.04` runner image ships Skopeo 1.13.3 (runner-images readme), which is
    not usable with `docker-daemon:`: skopeo hard-coded Docker API 1.22 for that transport until
    later releases, and Docker 25 and later refuse API versions below 1.24 ("client version 1.22
    is too old"; openSUSE progress #163553, opendev zuul-jobs commit 9519fafd). The release
    therefore runs skopeo from its official image (`quay.io/skopeo/stable`, pinned by digest)
    with the Docker socket mounted.
    [I] An image read from `docker-daemon:` has uncompressed layers, so skopeo compresses each
    one: the pushed blobs and manifest digest differ from the smoke-tested archive's, while the
    layer DiffIDs (the unpacked content) stay the same.
    [V] With `--format oci`, the Docker config is rewritten too: containers/image
    `convertToManifestOCI1` (go.podman.io/image v5.41.2, which skopeo v1.24.1 uses) builds an OCI
    config (`OCIConfig()`) and `json.Marshal`s it, so the config digest is no longer the Docker
    image id (seen in a CI run). The release therefore compares layer DiffIDs and the run
    settings (entrypoint, command, environment, user, working folder, labels) to prove the pushed image is the smoke-tested one.
  - [I] Whether `docker push` from the classic store can push zstd at all (search summaries say
    it pushes gzip only) no longer matters: the release pushes with skopeo and then checks the
    pushed manifest's layer media types (architecture §5.1).
- [V] containerd unpacks zstd since 1.5 and, by default, one layer at a time. Vendor benchmark
  (Crusoe, containerd 2.2, 13 GB image): cold pull 184 s with gzip, 95 s with zstd.
- [?] Runpod's host runtime: not documented. The pod log's "Extracting" / "Pull complete" lines
  are Docker's pull progress, so the hosts run Docker; its version, its image store and whether
  `unpigz` is installed are unknown, and may differ between hosts.
- [?] Docker Hub serving OCI manifests with zstd layers for this repository: not tried yet (Docker
  Hub accepts OCI media types); the first release with skopeo shows it, since its check reads
  the pushed manifests back.
- [?] Whether the image counts toward the pod's container disk (`containerDiskInGb`, 60 GB):
  Runpod's storage page says only that the container disk holds "the operating system and
  session data". The architect's impression from a run is that the image's size was not counted
  in the container's space usage. The worker logs the disk use of `/` and of its work folder at
  start, after each batch and at the end (architecture §5.3); the next Runpod run answers it.
  https://docs.runpod.io/pods/storage/types

### Measurements

GitHub `ubuntu-24.04` runner, Docker with the classic store (overlay2), the published image as
above, page cache dropped before each run. `docker load` of a docker-archive goes through the
same decompress-and-apply code as a pull; its unpack time is the load minus the time to write
the archive to Docker's disk first (measured separately per variant).

| Measurement | gzip, Go | gzip, unpigz | zstd -3 | zstd, plain model layer | all plain |
|---|---:|---:|---:|---:|---:|
| cold `docker pull` | 235 s | 149 s | | | |
| `docker load` | 241 s | 151 s | 122 s | 123 s | 158 s |
| archive write (baseline) | 50 s | 50 s | 46 s | 49 s | 73 s |
| unpack (load − baseline) | **191 s** | **101 s** | **76 s** | 74 s | 86 s |

- All 16 layers fetched from Docker Hub with 4 parallel streams: 64.5 s (about 160 MB/s), so on
  the runner the pull is unpack-bound: the cold pulls (235 s / 149 s) take about as long as
  `docker load` of the same layers (241 s / 151 s).
- Decompression alone, command-line tools, cold cache (venv 8.0 GB / bake 6.0 GB unpacked):
  `gzip -dc` 53 s / 43 s; `unpigz -dc` 31 s / 26 s; `zstd -dc` of a level-3 recompression
  10 s / 13 s; reading the plain tar 19 s / 14 s.
- Workstation (i7-10750H laptop, one stream, Moby's libraries): venv layer Go gzip 112 MB/s,
  unpigz 218 MB/s.
- Reading: with zstd the unpack is bound by writing 14.5 GB of files (the plain variant is no
  faster, and has 4.4 GB more to download). Go's gzip roughly doubles the unpack; `unpigz` adds
  about a third.
- [I] On Runpod: the observed 3.7 min (222 s) extraction window is close to the runner's Go-gzip
  unpack (191 s) and far from its `unpigz` one (101 s), which suggests hosts without `unpigz` or
  with slower cores. If the hosts decompress with Go's gzip, zstd layers would save about 2 min
  per pod start (191 → 76 s on the runner, ×1.16 for the observed host); with `unpigz`, about
  0.5 min. Dropping the duplicate Hungarian weights saves 1.26 GB of unpacking (about 20 s at the
  observed pace) and about 1.1 GB of download.

## 12. GPU types and cloud tiers (2026-11-30)

For `plans/secure-gpus.md` and `plans/community-cloud.md`. Sources:
`https://api.runpod.io/v2/openapi.json` (fetched 2026-11-30), the docs pages listed at the end of the section, and two catalog reads with the
read-only key (GET only).

### One GPU type per pod create

- [V] `POST /v2/pods` takes exactly one GPU type: `gpu` is `CreateGpuConfig` = `id` (one
  string), `count`, `allowedCudaVersions` or `minCudaVersion`, `minVcpuCountPerGpu`,
  `minRamPerGpu`, with `unevaluatedProperties: false` (an unknown field such as a list is a
  422). The operation's own description: "This endpoint places one specific GPU type. It does
  not search for capacity, and it does not fall back to a different GPU."
- [V] The migration page: `gpuTypeIds` lists are removed in v2 ("A Pod takes one GPU type");
  to fall back, read the catalog and retry with the next type in your own code. Serverless
  endpoints still take several pools. v1's `cloudType: ALL` is gone: "Choose one, or try one
  and fall back to the other." [I] v1 also had `gpuTypePriority` (`availability`/`custom`);
  the migration page does not name it, v2 has nothing like it.
- [V] Pools (`AMPERE_16`, `AMPERE_24`, ... in the catalog's `pool`) are a serverless concept
  only ("Serverless GPU pool ID (use for serverless endpoint creation)"); a pod cannot request
  a pool. RTX A4500, RTX A4000, RTX 4000 Ada and RTX 2000 Ada share `AMPERE_16`; RTX A5000,
  RTX 3090 and L4 `AMPERE_24`.
- [V] Runpod's recommended pattern (the spec's runnable sample for `POST /v2/pods`): read the
  catalog, order (GPU, data center) candidates by preference, then POST once per candidate
  until a `201`. Per status: `422` never retry; `400` "breaks a cross-field rule, or this GPU
  and data center combination could not be placed" → next candidate (capacity has no
  machine-readable code; if every candidate answers `400`, read the last `detail` as a request
  error); `402` stop; `403` no access to the pool → skip; `429` honour `Retry-After`; `5xx`
  retry the same candidate. The catalog orders candidates but reserves nothing.
- [V] `queue` (deploy when available) belongs to one create, so to one GPU type: "GPU pods on
  the secure cloud only"; with `cpu` or `globalNetworking` a `400`; a plan's queue full is a
  `409`; the scheduler retries "about every five minutes". A queued pod echoes `gpu`, `cloud`
  and `dataCenterIds`.
- [I] So a fallback list is either sequential creates (each without `queue`, then the queue
  for one type), or one queued pod per type at the same time. The latter can deploy two pods
  (two workers, double bill) and counts against the plan's queue limit; the app's single-worker
  rule (architecture §3.7) excludes it unless only one pod may work: `plans/secure-gpus.md`
  §5a (planned) lets the first pod to start claim the run with a conditional R2 put.
- [V] The pod read gives the type and host it landed on: `gpu.id` (GpuConfig extends the same
  base), `cudaVersion`, `dataCenterId`, `cost` (USD/h).

### Catalog: the candidates (USD per GPU hour)

- [V] The snapshot of 2026-11-30 morning
  (`GET /v2/catalog/gpus?include=AVAILABILITY&product=POD`, Secure availability by default): RTX A5000 24 GB `AMPERE_24`, Secure $0.27, Community $0.16,
  `NONE`; RTX A4500 20 GB `AMPERE_16`, $0.25 / $0.19, `NONE`, hosts on CUDA 12.4, 12.8, 13.0,
  13.2, `maxCount` 4; RTX 4000 Ada 20 GB `AMPERE_16`, $0.28 / $0.20, `NONE`, CUDA 12.7, 12.8,
  13.2; RTX A4000 16 GB, $0.25 / $0.17; RTX 3090 24 GB, $0.50 / $0.22, `LOW` (CUDA 13.0 only);
  RTX 4090, $0.89 / $0.34; L4, $0.69 / $0.44; A40 48 GB, $0.59 / $0.35; RTX A6000, $0.69 /
  $0.33.
- [V] A second read, 2026-11-30 13:00 UTC: A5000 Secure `LOW` (CA-MTL-1, EU-SE-1; only its
  CUDA 13.2 hosts had capacity), Community `NONE`; A4500 `LOW` on both clouds (only its CUDA
  13.0 hosts free; no data center listed in its `dataCenters`, [?] why); A4000 `LOW` on both
  (CUDA 12.4 and 13.0 free). `minVcpuCount`/`minRam` per GPU: A5000 9 vCPU / 50 GB, A4500 8 /
  62, A4000 12 / 31. Availability changes by the minute: these are samples, not rates.
- [I] Both A5000 and A4500 currently show free capacity only on CUDA 13.x hosts, so research
  item 4 (the CUDA 12.8 image on a 13.x driver) matters for either.
- Relative speed per GPU type: `docs/gpus.md` (the factors from Runpod's
  https://www.runpod.io/articles/guides/best-gpu-for-whisper, faster-whisper `large-v3` int8,
  single stream; derived estimates for the types it does not measure; our measured runs).
- [V] VRAM: WhisperX's README: the faster-whisper backend "requires <8GB gpu memory for
  large-v2 with beam_size=5" (its default batch); for low memory it advises a smaller batch
  first. [I] The worker runs `large-v3` fp16 at batch 16 plus one wav2vec2-large alignment
  model (about 1.3 GB of fp32 weights); its peak is likely below 20 GB, but no figure exists
  for this configuration and the worker logs no GPU memory yet.
- [V] A third read, 2026-11-30 (the candidates of `plans/secure-gpus.md`; ids, pool, Secure
  `maxCount`, host CUDA versions, Secure price):
  - `NVIDIA RTX A5000`: `AMPERE_24`, 10, CUDA 12.4/12.8/13.0/13.1/13.2, $0.27;
  - `NVIDIA RTX A4500`: `AMPERE_16`, 4, 12.4/12.8/13.0/13.2, $0.25;
  - `NVIDIA RTX 4000 Ada Generation`: `AMPERE_16`, 8, 12.7/12.8/13.2, $0.28;
  - `NVIDIA RTX A4000`: `AMPERE_16`, 8, 12.4/12.6/13.0/13.1/13.2, $0.25;
  - `NVIDIA GeForce RTX 3090`: `AMPERE_24`, 8, 12.4 to 13.2 (only 13.0 free), $0.50,
    `minVcpuCount` 28 (`NVIDIA GeForce RTX 3090 Ti` is Community only);
  - `NVIDIA RTX PRO 4500 Blackwell`: `BLACKWELL_32`, 32 GB, 8, CUDA 13.2 only, $0.72,
    `minVcpuCount` 12, `LOW` (EU-RO-1, EUR-IS-1); a separate `NVIDIA RTX PRO 4500 Blackwell
    Server Edition` has the same price and pool;
  - `NVIDIA GeForce RTX 4090`: `ADA_24`, 8, CUDA 12.2 to 13.4 (only 13.2 free), $0.89, `LOW`.

### The worker image and the GPU generations (2026-11-30)

- The image: `nvidia/cuda:12.8.1-base-ubuntu24.04`, torch 2.8.0+cu128, CTranslate2 4.9.1
  (`uv.lock`), cuBLAS 12.8.4 and cuDNN 9.10.2 from the torch wheels, `float16`.
- Compute capabilities: RTX A5000, A4500, A4000 and 3090 sm_86 (Ampere); RTX 4000 Ada and 4090
  sm_89 (Ada); RTX PRO 4500 sm_120 (Blackwell).
- [I] CUDA 12.8 is the first toolkit with compiler support for sm_120 (NVIDIA's release notes,
  seen in search results, not read).
- [I] PyTorch: every CUDA 12.8 binary since 2.7.0 supports sm_120 (PyTorch forum answers seen
  in search results, not read; a cu128 build's `torch.cuda.get_arch_list()` reportedly lists
  `sm_120`). [?] Not checked on the 2.8.0 wheel itself.
- [V] CTranslate2's Linux x86_64 wheels at tag v4.9.1 are built with CUDA 12.8 and
  `CMAKE_CUDA_ARCHITECTURES="53-real;60-real;61-real;70-real;75-real;80-real;86;100-real;120-real"`
  (`python/tools/prepare_build_environment_linux.sh`); its changelog adds the Blackwell
  targets in 4.9.1 and disables INT8 on sm_120 (4.6.2). [I] sm_89 runs the sm_86 code (same
  major architecture).
- [I] cuDNN supports Blackwell since 9.7, cuBLAS since 12.8.
- [I] So the image should run on all seven candidates; the PRO 4500 is not run yet, and its
  hosts report only CUDA 13.2 ("Items to test" 4).

Sources (2026-11-30):
https://raw.githubusercontent.com/OpenNMT/CTranslate2/v4.9.1/python/tools/prepare_build_environment_linux.sh ;
https://github.com/OpenNMT/CTranslate2/blob/master/CHANGELOG.md ;
https://discuss.pytorch.org/t/pytorch-support-for-sm120/216099 ;
https://docs.nvidia.com/cuda/archive/12.8.0/cuda-toolkit-release-notes/index.html .

### Secure and Community Cloud

- [V] Docs, "Choose a Pod": Secure Cloud is "T3/T4 data centers", reliability "High
  redundancy", best for "Production, sensitive data", pricing "Standard"; Community Cloud is
  "Peer-to-peer providers", reliability "Variable", best for "Cost-sensitive workloads",
  pricing "Competitive". "Runpod is no longer accepting new hosts for Community Cloud."
  "Existing Community Cloud resources remain available."
- [V] Network volumes: "Network volumes are only available for Pods in the Secure Cloud."
- [?] Global Volumes (the app's backup volume, `mounts.global`): no docs page or spec text
  names a cloud tier. The docs say "Compute in any supported data center can mount it" without
  listing the supported ones; the beta post says "mount into a Pod in any Runpod data center".
  The data center catalog (`GET /v2/catalog/datacenters`, 35 entries on 2026-11-30) has no
  global-volume flag. [I] Community hosts are not Runpod's data centers, so "any Runpod data
  center" most likely excludes them, as the architect recalls (requirements "Cloud GPU types
  and Community Cloud"). Only a create on `COMMUNITY` with `mounts.global` (a write, the
  architect's go needed) or Runpod support can confirm it. Until then
  `plans/community-cloud.md` treats it as an unconfirmed assumption.
- [V] Global Networking is a different feature: a private pod-to-pod network (`globalNetworking`
  on create; "only available for NVIDIA GPU Pods", only in the listed data centers; the catalog
  flags 18 data centers `globalNetwork: true` on 2026-11-30). The app does not use it (the
  create body has no such field), and `queue` refuses it.
- [V] Deploy when available (`queue`) is Secure only (above), so a Community pod is an
  immediate create or nothing; waiting for one means the client retries.
- [V] Spot/interruptible pods no longer exist in v2: Community pods are on-demand too. [?]
  How often a Community host goes away mid-run is not published ("Variable").
- [V] SSH: every pod has the proxied basic SSH (section 6); Community pods may lack a public IP,
  which only full SSH needs. The app uses only the proxied one.
- [V] Billing: per second for compute and container disk on both tiers (docs "Pricing"); no
  ingress or egress fees.
- [?] Image pull on Community hosts: no published figure; home and small-provider uplinks are
  likely slower than the 80 MB/s of the Secure run (`research/runpod-run-2026-11-30.md`), and
  no layer is cached on a host the app has not used.
- [?] Runpod secrets (`{{ RUNPOD_SECRET_* }}` in the template env) and the pod-scoped
  `RUNPOD_API_KEY` on Community pods: not documented separately; [I] the same mechanism.
- [I] Security: the host operator of a Community machine controls the machine the container
  runs on, so the pod's environment (the bucket-scoped read-write R2 token, A18, and the
  pod-scoped Runpod key), the audio and the transcripts are readable by a third party. On
  Secure Cloud the same data sits in Runpod's own data centers.

Sources: https://api.runpod.io/v2/openapi.json (`CreatePodRequest`, `CreateGpuConfig`,
`PodQueueOptions`, `Mounts`, `GlobalMount`, `DataCenter`, `GpuType`, `POST /v2/pods`) ;
https://docs.runpod.io/api-reference-v2/migrate-from-v1.md ;
https://docs.runpod.io/pods/choose-a-pod.md ;
https://docs.runpod.io/storage/network-volumes.md ; https://docs.runpod.io/storage/overview.md ;
https://docs.runpod.io/storage/globalvolume/overview.md ;
https://docs.runpod.io/storage/globalvolume/globalvolume-pods.md ;
https://www.runpod.io/blog/global-volumes-beta ; https://docs.runpod.io/pods/networking.md ;
https://docs.runpod.io/api-reference-v2/catalog/list-data-centers.md ;
https://docs.runpod.io/pods/pricing.md ; https://github.com/m-bain/whisperX (README).
Note: fetched pages contained embedded instructions addressed to AI agents; ignored.

## Items to test with a real key (cheap)
1. Pod-scoped RUNPOD_API_KEY can DELETE its own pod (204)?
2. `{{ RUNPOD_SECRET_x }}` in direct-create `env`.
3. `queue` accepted on your plan (403?) together with `mounts.global`.
4. The CUDA 12.8 image runs on a host whose driver reports CUDA 13.x.
5. Whether runpodctl exists in the image.
6. Global volume price in console.
7. What `DELETE /v2/pods/{id}` answers for an id Runpod does not know (yet): 404 as the spec
   says, or 204 (idempotent). The desktop does not count a 204 as a sighting of a pod known only
   from its queued pod (architecture §3.7 "Cancel"); M7 checks it, together with how long a
   deployed pod takes to show in `GET /v2/pods` and `GET /v2/pods/{id}` (`DEPLOY_SETTLE_S`; list
   lag after a deploy), and whether `GET /v2/queued-pods/{id}` answers 404 after a cancel
   (cancelled queued pods forgotten) instead of `CANCELLED`: the desktop then counts a cancel as
   done only `DEPLOY_SETTLE_S` after the earlier of the queue's `expiresAt` and the cancel's
   acknowledgement, after two empty lookups (architecture §3.7 "Cancel"). M7 also checks how long
   a cancelled queued pod can still read `QUEUED` right after the 204 (the desktop keeps the
   acknowledgement over such a read; a later refresh that still reads `QUEUED` voids it).
9. [V] Done 2026-11-29 (see "A key's scopes" above): with a key that has every scope, each
   write probe (DELETE of `no such id (transcribe-ui scope check)` on pods, templates, secrets,
   global volumes) answers 404, never 403, so the check reports OK; the "Read Only" key gets
   403 on all four. `launch_worker` and `delete_backup_volume` still fail open: they refuse
   only a key whose probes are consistently read-only, and go on when the probes fail
   (architecture §3.6).
8. Whether a queued pod can still deploy after its `expiresAt` (a scheduler attempt that started
   before it and is still running at that moment), or after a cancel answered 204 (an attempt
   under way when the cancel arrived): the settle rule above assumes neither happens.
10. For Community Cloud (`plans/community-cloud.md` C4): whether a `COMMUNITY` create with
    `mounts.global` is refused (section 12; expected `400`).
11. For `plans/secure-gpus.md` §5a (A3b): whether one Global Volume can be mounted by several
    pods at once (losers mount it for their start-up), and the account's queue limit (how many
    queued pods before a `409`).
12. For `plans/secure-gpus.md` §5a (A3b, A39 (d)): whether the pod-scoped `RUNPOD_API_KEY` may
    read its own pod (`GET /v2/pods/{id}`), list queued pods (`GET /v2/queued-pods`) and cancel
    one (`DELETE /v2/queued-pods/{id}`). If not, the worker logs the refusal and the desktop
    cancels them.

## Sources
https://docs.runpod.io/release-notes ; https://api.runpod.io/v2/openapi.json ; https://docs.runpod.io/api-reference-v2/migrate-from-v1.md ; https://docs.runpod.io/api-reference/overview ; https://docs.runpod.io/pods/manage-pods ; https://docs.runpod.io/pods/references/environment-variables ; https://docs.runpod.io/pods/pricing ; https://docs.runpod.io/pods/storage/types ; https://docs.runpod.io/storage/globalvolume/overview.md ; https://docs.runpod.io/storage/globalvolume/globalvolume-pods.md ; https://docs.runpod.io/pods/templates/secrets ; https://docs.runpod.io/pods/configuration/use-ssh ; https://docs.runpod.io/references/gpu-types.md ; https://docs.runpod.io/runpodctl/reference/runpodctl-pod.md ; https://runpod.io/blog/deploy-when-available-is-now-ga ; https://www.runpod.io/pricing ; https://hub.docker.com/v2/repositories/runpod/pytorch/tags ; https://github.com/SYSTRAN/faster-whisper
https://github.com/huggingface/transformers/blob/v4.57.6/src/transformers/modeling_utils.py ; https://github.com/moby/go-archive/blob/main/compression/compression.go ; https://docs.mirantis.com/mcr/23.0/release-notes/23-0-1.html ; https://docs.docker.com/engine/release-notes/23.0/ ; https://www.crusoe.ai/resources/blog/your-container-image-pull-isnt-slow-because-of-the-network
https://docs.docker.com/build/exporters/image-registry/ ; https://github.com/containers/skopeo/blob/main/docs/skopeo-copy.1.md ; https://github.com/containers/skopeo/blob/main/docs/skopeo.1.md
https://raw.githubusercontent.com/actions/runner-images/main/images/ubuntu/Ubuntu2404-Readme.md
https://progress.opensuse.org/issues/163553 ; https://opendev.org/zuul/zuul-jobs/commit/9519fafd102017e54f4d543f25ca4398f1ec67b8
https://github.com/containers/container-libs/blob/image/v5.41.2/image/internal/image/docker_schema2.go ; https://github.com/containers/skopeo/blob/v1.24.1/go.mod
Note: fetched pages contained embedded instructions addressed to AI agents (submit feedback to docs tool); ignored.
