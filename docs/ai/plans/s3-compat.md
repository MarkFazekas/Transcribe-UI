# M9 plan: general S3-compatible storage

Milestone M9 of `architecture.md` §10: the app works with S3-compatible object storage in
general, not only Cloudflare R2. It serves `docs/human/requirements.md` "Architecture and code
quality" (S3 compatibility, 2026-11-29; "General S3 compatibility should be designed",
2026-11-30, after the architect asked about Backblaze B2). The design it builds on:
`architecture.md` §3.3 (upload, retry copies, cleanup), §3.6 (credentials), §3.7 (launch,
cloud setup, collection), §3.9 (several installations, leases and heartbeats), §4 (object
layout), §5.3-5.4 (worker), §6 (the storage client), §7-§8 (tests, CI); the provider facts are
in `research/s3-providers.md` (cited there, not repeated here).

Open questions: A30-A34 (`questions-for-architect.md`). Each part names the questions it
waits for; the plan below follows their proposed defaults. Nothing in M9 starts anything on
Runpod; the architect's next Runpod run checks the worker image (M9.1).

## 1. Proposed decisions (A30-A34)

Every decision below is the proposed default of its question, or a design detail without a
question. The part that implements a decision writes it into `architecture.md`, `tooling.md`
or the README; this plan changes afterwards only by the **(built)** markers and by the
answers to A30-A34.

### Target providers

- **Supported** means: the app's capability probe (below) passes, and a provider's known gaps
  have a fallback. Checked against the research:
  - Cloudflare R2 stays the default and the recommendation (no egress fee, conditional create,
    no versioning to clean up).
  - Backblaze B2: works with two fallbacks: conditional create (501) and versioned deletes
    (all versions kept by default).
  - AWS S3: works as it is once the region is right.
  - OVH, Scaleway, Hetzner, DigitalOcean Spaces: expected to work; the probe tells the user.
    DigitalOcean's documented "list-objects-v2 pagination isn't supported yet" would cut
    listings above 1,000 keys: the probe cannot see it on a small bucket, so the README marks
    Spaces as untested.
  - Wasabi: works technically; the README warns that its 90-day minimum storage duration and
    1 TB minimum make the upload-transcribe-delete cycle expensive.
  - MinIO (self-hosted): works, except that `ListMultipartUploads` needs an exact key, so the
    stale-upload abort and the `batch_id_taken` check see no open uploads (MinIO expires them
    after 24 h); the probe reports it as a warning. A MinIO the pod can reach needs a public
    https endpoint.
  - Google Cloud Storage (XML API): not a target (no `If-None-Match` on PUT, `ListObjectsV2`
    and `UploadPartCopy` not documented); whatever the probe finds is what the user gets.
- Which providers the README calls tested: A34.

### Feature inventory (what must keep working)

Every S3 call the two apps make is listed in `research/s3-providers.md` §1. The ones that
differ between providers, and how M9 handles each:

- **Signing region**: fixed `auto` today; AWS, B2, Wasabi, Hetzner, Scaleway, OVH and
  DigitalOcean need their region (credential model below).
- **Conditional create** (`If-None-Match: *`), used only by the worker's result JSON: a run
  probe and a fallback (below). The desktop's `ObjectStore.write_new` has no production caller
  and is removed with its tests' uses (the interrupt support keeps its other wrappers).
- **Versioning**: a plain delete on a versioned bucket leaves billed versions; deletes remove
  every version there (below).
- **Multipart copy** (`UploadPartCopy`, through boto3's managed copy from 64 MiB on; retry
  batches): a fallback to one `CopyObject` (below).
- **`ListMultipartUploads` by prefix**: kept as it is; a provider that lists nothing by folder
  prefix (MinIO) is a probe warning, not an error (the checks it feeds are defence in depth,
  and such providers expire stale uploads on their own).
- **Addressing**: no change and no setting. botocore sends path-style requests whenever
  `endpoint_url` is set (verified locally with botocore 1.44.12; `research/s3-providers.md` §1),
  and the researched providers accept path-style (DigitalOcean's is unverified: the probe
  shows it). A regression test pins it, so a botocore upgrade that changes the default fails
  CI. Dots in bucket names are then harmless (no wildcard certificate is involved).
- **Checksums**: `when_required` both ways stays (it avoided the 2025 checksum breakage at
  R2, B2, Hetzner, Scaleway and DigitalOcean); a regression test asserts that a `PutObject`
  and an `UploadPart` carry no `x-amz-checksum-*` or `x-amz-sdk-checksum-algorithm` header.
- **`LastModified` and the clock**: heartbeats and leases compare the store's `LastModified`
  with the desktop's clock with a 300 s margin (`HEARTBEAT_MARGIN_S`, §3.9); every provider
  stamps server time. A SigV4 request more than 15 minutes off is refused
  (`RequestTimeTooSkewed`), which gets its own error code (below) instead of the generic
  failure; the probe warns from 300 s on, where the heartbeat and lease rules start to err.
- **Consistency**: the app needs strong read-after-write and list-after-write (manifest last,
  the lease's list-after-write check). AWS, R2, GCS state it; the others do not document it.
  The probe checks one write-then-list round; a provider that is only eventually consistent
  can still pass it, which is a documented risk (§3), not something the app can detect.
- Unchanged everywhere: `ListObjectsV2` pagination, `HeadObject`, `GetObject`, the 64 MiB
  multipart upload (every provider allows 5 MiB-5 GiB parts and 10,000 parts),
  `DeleteObject` per object (`DeleteObjects`, which needs a checksum header, stays unused),
  HEAD-size verification (no ETag or checksum comparison), no presigned URLs.

### Names (A30)

- User-facing texts say "cloud storage" (or "storage"), with "S3-compatible" where the kind
  of service matters (the Accounts group "Cloud storage (S3-compatible, required)", the wizard,
  the README). R2 stays named where it is the recommendation: the wizard's example endpoint,
  the README's set-up steps (R2 first, then a short "other providers" part with B2 and AWS
  examples), and the help text of the endpoint field, which shows the R2, B2 and AWS forms.
- The public API follows the texts: credential names `storage_endpoint_url`, `storage_bucket`,
  `storage_access_key_id`, `storage_secret_access_key` and the new `storage_region` in
  requests, responses and the CLI's request files; error codes `storage_*` instead of `r2_*`
  (`storage_auth_failed`, `storage_access_denied`, `storage_bucket_not_found`,
  `storage_unreachable`, `storage_object_missing`, `storage_object_too_large`,
  `storage_failed`, `storage_check_passed`); `credentials_status` field `storage_set`
  (was `r2_set`). Goldens and the `.po` catalogs are regenerated; `docs/cli.md` is rewritten
  for the new names.
- Old input names: the request models that carry credentials (`CredentialValues`, the
  `store_credentials` and check requests) declare each field with a Pydantic
  `validation_alias=AliasChoices("storage_bucket", "r2_bucket")` (and so on), so a saved CLI
  request file with `r2_*` keys keeps validating; serialisation uses the new names only, and a
  request giving both spellings of one field is `invalid_request`.
- Not renamed (nobody sees them, and renaming them would cost a migration each): the keyring
  entries (`r2_*` under `transcribe-ui`), the Runpod secrets (`transcribe_ui_r2_*`) and the
  worker's environment variables (`R2_ENDPOINT_URL`, ...). Renaming the worker variables would
  make installations of two app versions on one Runpod account rewrite the shared template in
  turn (each sees the other's template as outdated). `credentials/constants.py` maps each
  `CredentialName` to its keyring entry (`KEYRING_ENTRIES`: `storage_bucket` → `r2_bucket`,
  ...; the new `storage_region` → `storage_region`, a new entry that needs no migration) and
  to its environment variables; a one-line comment says why the stored names keep "r2".
- The desktop's environment fallback accepts `STORAGE_ENDPOINT_URL`, `STORAGE_BUCKET`,
  `STORAGE_ACCESS_KEY_ID`, `STORAGE_SECRET_ACCESS_KEY`, `STORAGE_REGION`, and for the first
  four the old `R2_*` names when the new one is unset (the `.env` of existing set-ups keeps
  working; `credentials_status` names the variable that was used).
- Modules: `storage/r2.py` becomes `storage/s3.py` (`S3ObjectStore`), `R2Credentials` becomes
  `StorageCredentials`, `r2_client` becomes `s3_client`, `R2ClientCache` becomes
  `S3ClientCache` and `Ports.r2_clients` `Ports.s3_clients`; the worker's `R2Settings` becomes
  `StorageSettings` and its `r2_client` `s3_client`.

### Credential model (A31)

- `storage_endpoint_url` (required): unchanged rule, an https URL with a host (and port)
  only; the rule's text gives no provider. Plain `http` stays refused: the pod must reach the
  endpoint over the internet, and integration tests build their clients directly.
- `storage_bucket` (required): the general S3 rule instead of R2's: 3-63 characters, lower-case
  letters, digits, hyphens and dots, starting and ending with a letter or digit, no `..`, not
  shaped like an IPv4 address. Provider-specific limits (B2's 6-character minimum) come back
  as the provider's own error at the check.
- `storage_access_key_id`, `storage_secret_access_key`: unchanged.
- `storage_region` (optional, new, shown like the endpoint; non-secret; keyring entry
  `storage_region`, environment `STORAGE_REGION`): empty means derived from the endpoint's host
  by `storage/regions.py` `signing_region` (desktop only; the worker receives the resolved
  value, below). The patterns are anchored on the whole host name, so
  `s3.eu-west-1.amazonaws.com.evil.example` matches nothing:
  - `<account>.r2.cloudflarestorage.com` and `storage.googleapis.com` → `auto`;
  - `s3.<region>.amazonaws.com`, `s3.dualstack.<region>.amazonaws.com` → `<region>`;
    `s3.amazonaws.com` → `us-east-1`;
  - `s3.<region>.backblazeb2.com`, `s3.<region>.wasabisys.com`, `s3.<region>.scw.cloud`,
    `s3.<region>.io.cloud.ovh.net`, `<region>.digitaloceanspaces.com`,
    `<region>.your-objectstorage.com` → `<region>`; `s3.wasabisys.com` → `us-east-1`;
  - anything else → `us-east-1` (MinIO's and most servers' default; R2 also accepts it).
  A region (given or derived) is 1-32 characters of lower-case letters, digits and hyphens;
  a derived one that breaks the rule falls back to `us-east-1`. The resolved region and
  whether it was derived are in `credentials_status`, so the GUI shows "Region: us-west-004
  (from the endpoint)" under an empty field.
- The region is a field of `StorageCredentials`, which is the client cache's key together
  with the thread and the limits (§6), so a changed region gets a new client.
- A wrong region gets its own code, `storage_region_wrong`: an `AuthorizationHeaderMalformed`
  or a 301 `PermanentRedirect` whose error names a region; details `expected_region` only when
  the named region passes the region rule (the error body is untrusted input), else none.
  The message asks to enter that region (or to check the endpoint). `RequestTimeTooSkewed`
  gets `storage_clock_skewed` ("this computer's clock is more than 15 minutes off").
- Addressing style: no field (see the feature inventory).
- `bucket_identity` stays where it is (`storage/client.py`) and as it is: a SHA-256 of the
  normalised endpoint and the bucket, without the region, so existing `pending_cleanups`
  records keep matching their bucket (the region is a signing detail of the same bucket).

### Capability probe (Settings, Accounts, Test)

`check_credentials`' storage part keeps its first step (list one key; its failures stay the
check's outcome) and, when it passes, runs the probe (`storage/probe.py`) under a reserved
prefix `_probe/<ulid>/` (new in §4: never listed by the worker or the batch logic; a batch id
cannot start with `_`). Each step is one or two small requests. The probe first removes what an
earlier, interrupted probe left: every object under `_probe/` older than an hour and every open
multipart upload there (on a versioned bucket, their versions too). It stops at the first hard
failure and always tries to delete what it wrote; a probe that the deadline or cancel stops
leaves a few bytes and at most one open upload under `_probe/`, which the next probe removes.

- Hard (the check fails with the step's `storage_*` code, so the wizard does not continue):
  write a small object, read it back, HEAD it (size, and `LastModified` within 15 minutes of
  the clock, else `storage_clock_skewed`), find it in a listing, a one-part multipart upload
  (create, upload, complete), delete, HEAD gives 404.
- Soft (the check passes with a warning per finding, code and fixed text):
  - `clock_offset`: `LastModified` more than 300 s from the clock (heartbeats and leases
    allow 300 s; §3.9).
  - `conditional_create`: a second create of the same key with `If-None-Match: *` → 412:
    `enforced`; 2xx: `ignored`; any other refusal (B2's 501): `refused`. Neither of the last two
    blocks anything (the worker falls back, below); the text says so.
  - `multipart_listing`: an open upload under the probe prefix is found by
    `ListMultipartUploads` with the folder prefix: `listed`; not found: `not_listed` (warning:
    stale uploads are not cleaned up by the app; set an abort rule if the provider has none).
    The upload is then aborted by key and upload id.
  - `multipart_copy`: a one-part `UploadPartCopy` of the probe object: `supported`;
    `NotImplemented` or 501: `unsupported` (warning: a retry batch copies files over 5 GB
    in one piece only, and fails for larger ones; rare for audio).
  - `versioning`: `GetBucketVersioning` → `Enabled` or `Suspended`: the probe removes the probe
    keys' versions (the order below); all removed: `versions_removed` (informational: "deleted
    files are also removed from the version history"); a version delete refused:
    `versions_kept` (warning naming the fix: a key that may delete versions, or a lifecycle
    rule that removes old versions; for B2 "Keep only the last version"). Off, or not
    implemented (R2): `unversioned`, no warning. `GetBucketVersioning` refused (403):
    `versioning_unknown` (warning naming the missing permission, AWS
    `s3:GetBucketVersioning`).
- Response: `ServiceCheck` gains `findings` (a tuple of `{code, outcome}`; texts from the
  catalog), so every frontend shows the same; the GUI's Accounts page lists the warnings
  under the storage result, and the wizard shows them before Continue. The probe uses the
  check's client limits and an overall deadline (`PROBE_BUDGET_S`, 30 s, checked before each
  step), so a hanging service still answers within about a minute in all (§3.6 gives 30 s for
  today's single step); a step that times out is `storage_unreachable`, and the cancel token
  is checked between steps.
- The probe changes nothing the app later relies on: runtime behaviour does not read stored
  probe results (below), so a provider that changes, or a second computer that never ran the
  check, behaves the same.
- Minimum permissions (README, M9.2): AWS IAM `s3:ListBucket`, `s3:GetObject`,
  `s3:PutObject`, `s3:DeleteObject`, `s3:ListBucketMultipartUploads`,
  `s3:AbortMultipartUpload`, and on a versioned bucket `s3:GetBucketVersioning`,
  `s3:ListBucketVersions`, `s3:DeleteObjectVersion`; B2 an application key (not the master
  key) restricted to the bucket with `listBuckets`, `listAllBucketNames`, `listFiles`,
  `readFiles`, `writeFiles` and `deleteFiles`; R2 "Object Read & Write" on the bucket (as
  today).

### Runtime fallbacks (no stored capability state)

- **Result marker (worker, A33).** After reading its lease, inside `run_worker`'s `try` (so
  `_finish`, the final status and the pod's end run whatever happens), the worker probes once:
  it writes `runs/<run_id>/write_probe.json` with `If-None-Match: *` twice.
  - A 412 on either write means `enforced` (a 412 on the first write is a container restarted
    for the same run id, or botocore retrying after a lost first response), and the result
    JSON keeps its conditional PUT.
  - A 2xx on the second write means `ignored`; a 400 or 501 refusal of either write (B2: 501
    `NotImplemented`) means `refused`. In both cases the result JSON is written with a plain
    PUT for the whole run.
  - Any other failure of the probe (a timeout, a 5xx after the retries, an unexpected answer)
    keeps today's conditional PUT, is logged, and never fails the run: the `schema-1` image is
    replaced for every user at the M9.1 merge, before a real run has exercised the probe, so
    the probe must not be able to stop a run that works today.
  - The outcome is logged once (a worker log line), not stored in a contract. The object stays
    under the run prefix, which the desktop's collection deletes.
- **Why the plain PUT is acceptable, and what it changes.** The worker already reads the
  result JSON before writing the SRT and skips a job whose JSON exists
  (`pipeline/results.py` `_upload_unless_done`), so the fallback is read-then-PUT. Two workers
  write one batch's results only when two runs process it at once, which A21 and the launch
  rules keep out: a run processes only the batches its lease lists; `check_activity` refuses a
  launch while any live lease, open run, fresh heartbeat or app pod in the Runpod lists exists;
  a second launch that slipped through backs off on the lease re-listing
  (`concurrent_leases`); and a run becomes final only once its pod is verified gone (§3.7).
  What remains is a straggler: a pod that is still writing although no list shows it any more
  (list lag) or whose heartbeat looks dead while its result uploads get through, racing a new
  run inside the gap between the new worker's read and its PUT. Its effect, stated plainly:
  - a straggler can replace an `ok` result JSON with its own `failed` or `no_speech` one, or
    with one carrying its own run id, possibly after the desktop placed the subtitle;
  - it can leave the SRT of one run next to the JSON of the other (already true today: the SRT
    PUT is unconditional, §5.3).
  With the conditional PUT the JSON of the first writer wins instead; the SRT pairing risk is
  the same. Accepted as a rare, visible outcome (a later download shows the replaced result);
  M9.1 rewrites the contract sentences that promise more: §4 "Result write order" ("an
  existing result is never overwritten, even if two workers overlapped"), §5.3 "Idempotent"
  ("never redone or overwritten (conditional PUT)") and §5.3 "Upload".
- **Versioned deletes (desktop, A32).** `S3ObjectStore` learns the bucket's versioning once
  per store and keeps the answer, a refusal included (one call per store, never one per
  delete): `GetBucketVersioning` → `Enabled` or `Suspended` is versioned; `NotImplemented`,
  501 or 405 is unversioned (R2); a refusal (403) is unknown, handled as versioned so the
  deletes try, and when the version listing is refused too the plain delete stands (logged
  once per store). On a versioned bucket every delete runs in this order, so an interruption
  never brings back an old version (an old manifest or `status.json` would be read as current):
  1. a plain `DeleteObject`, whose delete marker hides the key at once;
  2. the key's versions that are not delete markers, oldest first, by `VersionId`;
  3. the delete markers, newest last.
  Versions are listed with `ListObjectVersions` (the key as prefix, exact key matches only,
  all pages). A key that is gone with no versions is success, as today.
  - Resume: a hidden key is invisible to `ListObjectsV2`, so on a versioned bucket every
    "what is left" listing of a delete path (the cleanup stages, the exclusion, the orphan
    sweep, the withdrawal, the run collection) lists versions instead, and its counts count
    keys that still had a current version. An interrupted delete of any of them is finished by
    the next attempt.
  - Overwritten objects leave versions too (the heartbeat every 30 s, the worker log, a
    rewritten manifest), so a run's prefix holds hundreds of versions: a 3-hour run about 360
    of `status.json` and as many of `worker.log`, roughly 700 single deletes, about a minute
    at 50-100 ms each. The run collection, which runs in `refresh_status` under the runs lock,
    therefore deletes at most `COLLECT_DELETES_PER_REFRESH` (200) versions per refresh and
    marks the run collected only when nothing is left; the next refreshes continue. The user's
    own cleanup (`cleanup_cloud`) deletes everything in one request, with progress and the
    cancel token per delete, and for a known batch holds only the batch lock across the
    deletes (§3.3).
    `DeleteObjects` stays unused: it requires a checksum header, which is where providers
    broke in 2025.
  - A refused version delete (`AccessDenied`) does not fail the request: the key is already
    hidden, which is what the app's logic needs; it is logged once per request and the
    response's counts stay "objects deleted". The probe's `versions_kept` warning is where the
    user learns it.
  - Listings for the app's logic stay `ListObjectsV2` (current versions only), so hidden
    versions never look like objects.
- **Multipart copy (desktop).** `copy` keeps boto3's managed copy; when it fails with
  `NotImplemented` or 501 on `UploadPartCopy`, an object of at most 5 GiB is copied again with
  one `CopyObject`, and a larger one fails with `storage_copy_unsupported` (its message says
  the provider cannot copy large files; re-uploading from the source is the way). The size
  comes from the HEAD the copy already makes.

### Worker settings delivery

- The desktop passes the resolved region per launch as a plain pod variable,
  `TRANSCRIBE_STORAGE_REGION`, beside `TRANSCRIBE_RUN_ID` in the pod body
  (`runs/pod_body.py`); unset means `auto` (a pod started by an older desktop: today's R2
  behaviour). The worker needs no derivation of its own. The endpoint, bucket and keys stay
  the four Runpod secrets of the template, which does not change, so no cloud setup is forced
  by M9 and an older image simply ignores the variable.
- Stale secrets after a storage change: today the template's secrets are written only by
  `setup_cloud`, and nothing notices when the user stores other storage settings later: the
  pod then starts with the old endpoint or bucket, finds no lease there and fails after
  being billed. M9 closes this for a changed endpoint or bucket (a provider switch) without a
  template variable: `setup_cloud` records the `bucket_identity` it wrote the secrets for in
  the local config, and `launch_worker` refuses with `cloud_setup_outdated` while the current
  identity differs from the recorded one. The check is per installation and needs no Runpod
  call. Not covered: a rotated key for the same bucket (§5.4 already says that rotating means
  running the cloud setup again), and another installation's cloud setup for a different
  bucket on the same Runpod account (installations sharing a Runpod account share the bucket,
  §3.9). The region needs no such check (it is sent per launch).
- Contracts: no major bump and no new stored object field. Pod variables are not a contract.
  `_probe/` and `runs/<run_id>/write_probe.json` are added to §4 as layout entries that no
  reader parses. The worker image with the region variable is pushed by the M9.1 merge; a
  desktop that sends a non-`auto` region to an older image would sign with `auto`, which only
  matters for non-R2 buckets that no older desktop could configure.

### Migration of existing installations

- No data moves. An R2 installation keeps its keyring entries, environment and bucket; the
  derived region of its endpoint is `auto`, the same signing as today; its `bucket_identity` is
  unchanged, so pending cleanups and known leases stay attached.
- The template is unchanged, so no cloud setup is needed after the upgrade. The recorded
  identity of the stale-secrets check starts empty: the first launch after the upgrade
  records the current identity without refusing (the secrets were written for it, as nothing
  could change them before), so only a later change refuses.
- Switching provider is a new bucket: the README advises downloading and cleaning up the
  jobs in the old bucket first, then running the cloud setup (the launch refuses until then).
  Jobs left in the old bucket behave as §3.9 describes for another bucket (marked removed from
  the cloud by the refresh, followed again after switching back). No copy tool is built
  (rclone is the general answer; one README sentence).

### Testing

- Every PR (moto, in-process, as today): flows parametrised over provider profiles, each a set
  of botocore event hooks on the moto client (`tests/support/providers.py`), so no test needs a
  network or a container:
  - `r2`: today's behaviour, `GetBucketVersioning` answers `NotImplemented`;
  - `b2`: `If-None-Match` answered 501, the bucket versioned (moto's real versioning);
  - `ignores_conditional`: the header removed before sending;
  - `no_part_copy`: `UploadPartCopy` answered 501;
  - `exact_upload_listing`: `ListMultipartUploads` by folder prefix answers empty.
  Every profile but `r2` signs with a region other than `auto` (moto accepts any), so the
  region reaches both clients. The worker flows run the result-marker paths for `enforced`
  (also a 412 on the first write), `ignored`, `refused` and a probe failure (the run goes on
  with the conditional PUT); the desktop's cleanup, exclusion, sweep and run collection end
  with no versions left under the batch's or run's prefix on the versioned profile; the probe's
  findings are goldens per profile; the end-to-end flow runs once on the `b2` profile.
- Interruptions on the versioned profile: the `Tripwire` loops of `support/interrupt.py`
  (a kill or cancel before and after every storage call) run for `cleanup_cloud`,
  `exclude_items`, the orphan sweep and the run collection on `b2`; each attempt must end, after
  re-sending, with no versions left and no old version ever current between the attempts.
- Unit-level tests (few): `signing_region` over every pattern above and against look-alike
  hosts (`s3.x.amazonaws.com.evil.example`), `expected_region` refused when it breaks the
  region rule, `bucket_identity` of an existing R2 endpoint unchanged (a fixed digest), the
  path-style and checksum-header pins, the bucket rule, the `r2_*` input aliases.
- Real providers: per A34 (proposed: a manually started, `main`-only workflow against
  dedicated test buckets on R2 and B2, plus AWS if the architect provides an account). No
  self-hosted S3 server in CI: MinIO's images are gone from Docker Hub and its repository is
  archived, and the alternatives (Garage, versitygw, SeaweedFS) differ from the real providers
  more than the moto profiles do (`research/s3-providers.md` §6). Nothing large is downloaded
  locally; the workflow's duration is measured in Actions.

## 2. Parts

Every part is one PR that leaves `main` green. "High effort" means the implementing agent runs
with `effort: "high"` (CLAUDE.md "Effort").

- **M9.1 The worker** (A33; high effort: failure handling)
  - Scope: `TRANSCRIBE_STORAGE_REGION` (default `auto`), `StorageSettings`, `s3_client`, the
    run's write probe inside `run_worker`'s `try` and the plain-PUT fallback, the worker's
    checksum and path-style pins, the worker's moto profiles; `architecture.md` §4 (the result
    write order, `write_probe.json`), §5.3 (idempotence, upload, configuration; the audio cache
    no longer says egress is free everywhere), §6 (the worker's client), §7 (worker flow tests).
  - Files: `pipeline/{config,constants,storage,results,runner}.py` of
    `apps/worker/src/transcribe_worker/`, worker flow tests, `apps/worker/tests/support/providers.py` (new). No desktop file, so it
    runs in parallel with M9.2.
- **M9.2 Names, credentials and texts** (A30, A31)
  - Scope: the renames of "Names" (API with the input aliases, error codes, modules, the client
    cache and its port), `storage_region` with its keyring entry, environment variable,
    validation, derivation (`storage/regions.py`) and display, the environment fallbacks (new
    and old names), the general bucket rule, `storage_region_wrong` and
    `storage_clock_skewed`, the endpoint help texts with the R2, B2 and AWS forms, en/hu
    catalogs, every golden and schema snapshot that shows a renamed name; the README (storage
    set-up for R2 and other providers, the minimum permissions per provider, cost notes:
    egress, Wasabi's minimum duration, B2's kept versions and its lifecycle rule, MinIO's
    upload listing) and `docs/cli.md`; `architecture.md` §3.6, §6 (client, codes, cache key).
  - Files: `credentials/*`, `storage/*`, `i18n/*`, `gui/settings/*`, `locale/*`, `api/ports.py`,
    the CLI request docs, goldens. Mechanical but wide: no other desktop part runs in parallel
    with it.
- **M9.3 Runtime fallbacks in the desktop** (A32; high effort)
  - Scope: versioned deletes in `S3ObjectStore` (order, single key and prefix, version-aware
    "what is left" listings), the bounded run collection, the copy fallback, removal of
    `write_new`, the desktop's moto provider profiles, the flow parametrisation and the
    interruption loops on `b2`; `architecture.md` §3.3 (deletes, copy), §3.7 (collection),
    §6 (`ObjectStore` operations), §7.
- **M9.4 Capability probe** (A31, A32, A33)
  - Scope: `storage/probe.py`, `ServiceCheck.findings`, `_probe/` in §4, the Accounts page and
    wizard display, the probe goldens per profile; `architecture.md` §3.6, §4.
- **M9.5 Launch** (after M9.1 and M9.2)
  - Scope: `TRANSCRIBE_STORAGE_REGION` in the pod body, the recorded identity of the cloud
    setup and the launch's `cloud_setup_outdated` refusal for a changed bucket;
    `architecture.md` §3.7, §5.4.
- **M9.6 Real-provider checks** (A34)
  - Scope: the workflow or marker A34 decides, its `tooling.md` section and `architecture.md`
    §7-§8, the README's list of tested providers. Needs the architect's test buckets and keys
    as GitHub secrets.

Order: M9.1 and M9.2 in parallel; then M9.3 and M9.4 (both on M9.2's names; they touch
different modules of `storage/`, with `storage/s3.py` only in M9.3); M9.5 after M9.1 and
M9.2; M9.6 last. M9 is marked **(built)** when M9.6's first run passes on the providers A34
names.

## 3. Risks

- **Provider behaviour the probe cannot see**: eventual list consistency, DigitalOcean's
  `ListObjectsV2` pagination, rate limits (Hetzner 750/s, DigitalOcean 800/s; the app is far
  below). Mitigation: the README's tested list; the real-provider checks.
- **B2 facts rest on third-party reports** (501 for `If-None-Match`, `GetBucketVersioning`
  answering `Enabled`): the fallbacks do not depend on them being exact (the worker probes,
  the desktop handles every answer); M9.6 confirms them.
- **Scaleway's 412 without `100 Continue`**: Scaleway answers a refused conditional PUT with
  412 before botocore's `Expect: 100-continue` handshake ends, and the next request on that
  pooled connection can fail (`research/s3-providers.md` §8). The worker's probe and the
  desktop's probe provoke one 412 each; botocore's standard retries repeat the failed next
  request on a new connection. The real-provider checks do not cover Scaleway; a user report
  would be the signal.
- **Cost surprises on other providers**: egress (AWS, GCS), minimum durations (Wasabi), kept
  versions (B2 without a key that may delete versions). Mitigation: README cost notes per
  provider, the probe's `versions_kept` warning.
- **botocore upgrades** (Dependabot) changing defaults again, as 1.36 did with checksums:
  the path-style and checksum-header pins fail CI first.
- **Region derivation guesses wrong** for an unknown host: the check fails with
  `storage_region_wrong` and, where the provider says, the expected region; the field is there
  to enter it.
- **A straggler replacing a result** on a provider without the conditional write (above):
  rare, visible, accepted under A33.
