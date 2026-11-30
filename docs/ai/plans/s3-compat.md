# M9 plan: general S3-compatible storage

Milestone M9 of `architecture.md` §10: the app works with S3-compatible object storage in
general, not only Cloudflare R2. It serves `docs/human/requirements.md` "Architecture and code
quality" (S3 compatibility, 2026-11-29; "General S3 compatibility should be designed",
2026-11-30, after the architect asked about Backblaze B2). The design it builds on:
`architecture.md` §3.3 (upload, retry copies, cleanup), §3.6 (credentials), §3.7 (cloud setup),
§3.9 (several installations, leases and heartbeats), §4 (object layout), §5.3-5.4 (worker);
the provider facts are in `research/s3-providers.md` (cited there, not repeated here).

Open questions: A30-A34 (`questions-for-architect.md`). Each part names the questions it
waits for; the plan below follows their proposed defaults. Nothing in M9 starts anything on
Runpod; the architect's next Runpod run checks the worker image (M9.1).

## 1. Decisions taken for M9

The part that implements a decision writes it into `architecture.md` (§3.3, §3.6, §3.7, §4,
§5.3), `tooling.md` or the README; this plan changes afterwards only by the **(built)** markers.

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
  and every provider researched accepts path-style (DigitalOcean's is unverified: the probe
  shows it). A regression test pins it, so a botocore upgrade that changes the default fails
  CI. Dots in bucket names are then harmless (no wildcard certificate is involved).
- **Checksums**: `when_required` both ways stays (it avoided the 2025 checksum breakage at
  R2, B2, Hetzner, Scaleway and DigitalOcean); a regression test asserts that a `PutObject`
  and an `UploadPart` carry no `x-amz-checksum-*` or `x-amz-sdk-checksum-algorithm` header.
- **`LastModified` and the clock**: heartbeats and leases compare the store's `LastModified`
  with the desktop's clock with a 300 s margin (§3.9); every provider stamps server time. A
  SigV4 request more than 15 minutes off is refused (`RequestTimeTooSkewed`), which gets its
  own error code (below) instead of the generic failure.
- **Consistency**: the app needs strong read-after-write and list-after-write (manifest last,
  the lease's list-after-write check). AWS, R2, GCS state it; the others do not document it.
  The probe checks one write-then-list round; a provider that is only eventually consistent
  can still pass it, which is a documented risk (§4), not something the app can detect.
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
  (was `r2_set`). Old request field names are accepted as input aliases, so a saved CLI
  request file keeps working; responses use the new names only. Goldens and the `.po`
  catalogs are regenerated; `docs/cli.md` is rewritten for the new names.
- Not renamed (nobody sees them, and renaming them would cost a migration each): the keyring
  entries (`r2_*` under `transcribe-ui`), the Runpod secrets (`transcribe_ui_r2_*`) and the
  worker's environment variables (`R2_ENDPOINT_URL`, ...). Renaming the worker variables would
  make installations of two app versions on one Runpod account rewrite the shared template in
  turn (each sees the other's template as outdated). The code calls them by neutral constant
  names; a one-line comment at each says why the stored name keeps "r2".
- The desktop's environment fallback accepts `STORAGE_ENDPOINT_URL`, `STORAGE_BUCKET`,
  `STORAGE_ACCESS_KEY_ID`, `STORAGE_SECRET_ACCESS_KEY`, `STORAGE_REGION`, and the old `R2_*`
  names when the new one is unset (the `.env` of existing set-ups keeps working;
  `credentials_status` names the variable that was used).
- Modules: `storage/r2.py` becomes `storage/s3.py` (`S3ObjectStore`), `R2Credentials` becomes
  `StorageCredentials`, `r2_client` becomes `s3_client` on both sides; the worker's
  `R2Settings` becomes `StorageSettings`.

### Credential model (A31)

- `storage_endpoint_url` (required): unchanged rule, an https URL with a host (and port)
  only; the rule's text gives no provider. Plain `http` stays refused: the pod must reach the
  endpoint over the internet, and integration tests build their clients directly.
- `storage_bucket` (required): the general S3 rule instead of R2's: 3-63 characters, lower-case
  letters, digits, hyphens and dots, starting and ending with a letter or digit, no `..`, not
  shaped like an IPv4 address. Provider-specific limits (B2's 6-character minimum) come back
  as the provider's own error at the check.
- `storage_access_key_id`, `storage_secret_access_key`: unchanged.
- `storage_region` (optional, new, shown like the endpoint; non-secret): empty means derived
  from the endpoint's host by `transcribe_contracts.storage.signing_region`:
  - `*.r2.cloudflarestorage.com` and `storage.googleapis.com` → `auto`;
  - `s3.<region>.amazonaws.com`, `s3.dualstack.<region>.amazonaws.com` → `<region>`;
    `s3.amazonaws.com` → `us-east-1`;
  - `s3.<region>.backblazeb2.com`, `s3.<region>.wasabisys.com`, `s3.<region>.scw.cloud`,
    `s3.<region>.io.cloud.ovh.net`, `<region>.digitaloceanspaces.com`,
    `<region>.your-objectstorage.com` → `<region>`; `s3.wasabisys.com` → `us-east-1`;
  - anything else → `us-east-1` (MinIO's and most servers' default; R2 also accepts it).
  A given value: 1-32 characters of lower-case letters, digits and hyphens. The resolved
  region and whether it was derived are in `credentials_status`, so the GUI shows "Region:
  us-west-004 (from the endpoint)" under an empty field.
- A wrong region gets its own code, `storage_region_wrong`: an `AuthorizationHeaderMalformed`
  or a 301 `PermanentRedirect` whose error names a region; details `expected_region` when the
  response names one (a region is not secret), else none. The message asks to enter that
  region (or to check the endpoint). `RequestTimeTooSkewed` gets `storage_clock_skewed`
  ("this computer's clock is more than 15 minutes off").
- Addressing style: no field (see the feature inventory).
- `bucket_identity` stays a SHA-256 of the normalised endpoint and the bucket, without the
  region: existing `pending_cleanups` records keep matching their bucket, and the region is a
  signing detail of the same bucket. It moves to `transcribe_contracts.storage`, beside
  `signing_region`, so both apps share one implementation (pure functions, no boto3).

### Capability probe (Settings, Accounts, Test)

`check_credentials`' storage part keeps its first step (list one key; its failures stay the
check's outcome) and, when it passes, runs the probe (`storage/probe.py`) under a reserved
prefix `_probe/<ulid>/` (new in §4: never listed by the worker or the batch logic; a batch id
cannot start with `_`). Each step is one or two small requests; the probe stops at the first
hard failure, always tries to delete what it wrote, and a probe the check's time limit or
cancel stops leaves at most a few bytes under `_probe/`, which the next probe deletes first
(it lists `_probe/` and removes everything there older than an hour).

- Hard (the check fails with the step's `storage_*` code, so the wizard does not continue):
  write a small object, read it back, HEAD it (size, and `LastModified` within 15 minutes of
  the clock, else `storage_clock_skewed`), find it in a listing, a one-part multipart upload
  (create, upload, complete), delete, HEAD gives 404.
- Soft (the check passes with a warning per finding, code and fixed text):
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
  - `versioning`: `GetBucketVersioning` → `Enabled` or `Suspended`: the probe lists the probe
    keys' versions after the delete; when the app could remove them all: `versions_removed`
    (informational: "deleted files are also removed from the version history"); when a version
    delete is refused: `versions_kept` (warning naming the fix: a key that may delete versions,
    or a lifecycle rule that removes old versions; for B2 "Keep only the last version").
    Off, unknown or not implemented (R2): `unversioned`, no warning.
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

### Runtime fallbacks (no stored capability state)

- **Result marker (worker, A33).** At start, after reading its lease, the worker probes once:
  it writes `runs/<run_id>/write_probe.json` with `If-None-Match: *` twice. A 412 on the
  second write means `enforced`, and the result JSON keeps its conditional PUT; a 2xx means
  `ignored`; a 400 or 501 refusal of either write (B2: 501 `NotImplemented`) means `refused`,
  after which one plain PUT must succeed; in both cases the result JSON is written with a plain
  PUT for the whole run. Other failures of the probe are storage failures as today (the run
  fails). The outcome is logged once and goes into `status.json`'s log line, not into a
  contract. The object stays under the run prefix, which the desktop's collection deletes.
  - Why the plain PUT is safe: the worker already reads the result JSON before writing the
    SRT and skips a job whose JSON exists (`pipeline/results.py` `_upload_unless_done`), so
    the fallback is HEAD/GET-then-PUT. Two workers write one batch's results only when two
    runs process it at once, which A21 rules out: a run processes only the batches its lease
    lists; `check_activity` refuses a launch while any live lease, open run or fresh
    heartbeat exists, and a second launch that slipped through backs off on the lease
    re-listing (`concurrent_leases`). What remains is a worker that the desktop counts as dead
    (no heartbeat for 15 minutes, or past its deadline) but which still writes, for example
    one whose status uploads fail while its result uploads get through; the entry and the
    watchdog end it at `MAX_RUNTIME_S`, which lies before the lease's deadline (the pod name
    deadline adds `NAME_DEADLINE_MARGIN_S`). Even then the outcome is benign: a
    finished job's result is replaced by another complete result of the same job and audio
    (the SRT PUT is already unconditional, so the conditional JSON never protected the pair;
    §5.3 says so). A restarted container in the same pod is sequential, not concurrent.
  - The desktop never needs the conditional create (`write_new` goes, above).
- **Versioned deletes (desktop, A32).** `S3ObjectStore` learns the bucket's versioning once
  per store (`GetBucketVersioning`; `NotImplemented`, 501 or 405 mean unversioned, as on R2; an
  access refusal means unknown and is treated as versioned, so the deletes try; a refused
  version listing then leaves the plain delete, logged). On a versioned bucket:
  - `delete(key)` lists the key's versions and delete markers (`ListObjectVersions` with the
    key as prefix, exact key matches only, all pages) and deletes each by `VersionId`, then
    checks with HEAD; a missing key with no versions is success as today.
  - Prefix deletes (cleanup, exclusion, the orphan sweep, the withdrawal, the run collection
    of `runs/<run_id>/`) list versions by prefix, so overwritten objects (the heartbeat every
    30 s, the worker log, a rewritten manifest) leave nothing behind either.
  - A refused version delete (`AccessDenied`) does not fail the request: the current version
    is already hidden, which is what the app's logic needs; it is logged once per request and
    the response's existing counts stay "objects deleted". The probe's `versions_kept` warning
    is where the user learns it.
  - Listings for the app's logic stay `ListObjectsV2` (current versions only), so hidden
    versions never look like objects.
- **Multipart copy (desktop).** `copy` keeps boto3's managed copy; when it fails with
  `NotImplemented` or 501 on `UploadPartCopy`, an object of at most 5 GiB is copied again with
  one `CopyObject`, and a larger one fails with `storage_copy_unsupported` (its message says
  the provider cannot copy large files; re-uploading from the source is the way). The size
  comes from the HEAD the copy already makes.

### Worker settings delivery

- The worker gets the resolved region in a new plain (non-secret) template variable,
  `TRANSCRIBE_STORAGE_REGION`; unset means `auto` (an older template: today's R2 behaviour).
  The endpoint, bucket and keys stay the four Runpod secrets.
- The template also gets `TRANSCRIBE_STORAGE_FINGERPRINT`: a SHA-256 of the normalised endpoint,
  the bucket, the resolved region and the access key id (no secret), which the worker ignores.
  The cloud setup compares it like the other template variables, so after the user stores
  other storage settings `cloud_setup_status` shows the template `outdated` and
  `launch_worker` refuses with `cloud_setup_outdated` until `setup_cloud` writes the secrets
  again. Today a changed bucket reaches the pod only after a manual re-setup, and a pod with
  the old secrets finds no lease and fails after being billed; this closes that gap for every
  provider switch.
- Contracts: no major bump and no new stored object field. Template variables are not a
  contract; the worker accepts a template without the new variables (region `auto`), and an
  older worker image ignores them. `_probe/` and `runs/<run_id>/write_probe.json` are added to
  §4 as layout entries that no reader parses. The image is pushed by the M9.1 merge, before
  the desktop starts setting a non-`auto` region (M9.5).

### Migration of existing installations

- No data moves. An R2 installation keeps its keyring entries, environment and bucket; the
  derived region of its endpoint is `auto`, the same signing as today; its `bucket_identity` is
  unchanged, so pending cleanups and known leases stay attached.
- The first `cloud_setup_status` after the upgrade reports the template `outdated` (the two
  new variables); one Cloud setup run (the existing button) brings it up to date. The README's
  upgrade note says so.
- Switching provider is a new bucket: the README advises downloading and cleaning up the
  jobs in the old bucket first. Jobs left there behave as §3.9 describes for another bucket
  (marked removed from the cloud by the refresh, followed again after switching back). No
  copy tool is built (rclone is the general answer; one README sentence).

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
  region reaches both clients. The worker flows run the result-marker paths for `enforced`,
  `ignored` and `refused`; the desktop's cleanup, exclusion, sweep and run collection end with
  no versions left under the batch's or run's prefix on the versioned profile; the probe's
  findings are goldens per profile; the end-to-end flow runs once on the `b2` profile.
- Unit-level tests (few): `signing_region` over every pattern above, `bucket_identity` of an
  existing R2 endpoint unchanged (a fixed digest), the path-style and checksum-header pins, the
  bucket rule.
- Real providers: per A34 (proposed: a manually started, `main`-only workflow against
  dedicated test buckets on R2 and B2, plus AWS if the architect provides an account). No
  self-hosted S3 server in CI: MinIO's images are gone from Docker Hub and its repository is
  archived, and the alternatives (Garage, versitygw, SeaweedFS) differ from the real providers
  more than the moto profiles do (`research/s3-providers.md` §6). Nothing large is downloaded
  locally; the workflow's duration is measured in Actions.

## 2. Parts

Every part is one PR that leaves `main` green. "High effort" means the implementing agent runs
with `effort: "high"` (CLAUDE.md "Effort").

- **M9.1 Shared storage rules and the worker** (A31, A33; high effort: failure handling)
  - Scope: `transcribe_contracts.storage` (`signing_region`, `bucket_identity` moved from the
    desktop, the desktop re-exports nothing: callers import the new place); worker:
    `TRANSCRIBE_STORAGE_REGION` (default `auto`), `StorageSettings`, `s3_client`, the run's
    write probe and the plain-PUT fallback, the checksum and path-style pins;
    `architecture.md` §4 (`write_probe.json`), §5.3 (configuration, upload); the cache
    comment of §5.3 no longer says egress is free everywhere.
  - Files: `packages/contracts/src/transcribe_contracts/storage.py` (new) and its tests;
    `apps/worker/src/transcribe_worker/pipeline/{config,constants,storage,results,runner}.py`;
    `apps/desktop/src/transcribe_ui/storage/client.py` (import of `bucket_identity`); worker
    flow tests and `tests/support/providers.py` (worker side).
- **M9.2 Names, credentials and texts** (A30, A31)
  - Scope: the renames of "Names" (API, error codes, modules), `storage_region` with its
    validation, derivation display and environment fallbacks (new and old names), the
    general bucket rule, the region and clock error codes, the endpoint help texts with the
    R2, B2 and AWS forms, en/hu catalogs, README and `docs/cli.md`, every golden and schema
    snapshot that shows a renamed name; `architecture.md` §3.6.
  - Files: `credentials/*`, `storage/*`, `i18n/*`, `gui/settings/*`, `locale/*`, the CLI
    request docs, goldens. Mechanical but wide: no other M9 part runs in parallel with it
    except M9.1.
- **M9.3 Runtime fallbacks in the desktop** (A32; high effort)
  - Scope: versioned deletes in `S3ObjectStore` (single key and prefix), the copy fallback,
    removal of `write_new`, the moto provider profiles (desktop side) and the flow
    parametrisation; `architecture.md` §3.3 (deletes, copy).
- **M9.4 Capability probe** (A31, A32, A33)
  - Scope: `storage/probe.py`, `ServiceCheck.findings`, `_probe/` in §4, the Accounts page and
    wizard display, the probe goldens per profile; `architecture.md` §3.6.
- **M9.5 Cloud setup** (after M9.1 is merged and its image pushed)
  - Scope: `TRANSCRIBE_STORAGE_REGION` and `TRANSCRIBE_STORAGE_FINGERPRINT` in the desired
    template, the outdated detection, the README's upgrade note; `architecture.md` §3.7, §5.4.
- **M9.6 Real-provider checks** (A34)
  - Scope: the workflow or marker A34 decides, its `tooling.md` section, the README's list of
    tested providers. Needs the architect's test buckets and keys as GitHub secrets.

Order: M9.1 and M9.2 in parallel; then M9.3 and M9.4 (both on M9.2's names); M9.5 after M9.1's
image is on Docker Hub; M9.6 last. M9 is marked **(built)** when M9.6's first run passes on
the providers A34 names.

## 3. Risks

- **Provider behaviour the probe cannot see**: eventual list consistency, DigitalOcean's
  `ListObjectsV2` pagination, rate limits (Hetzner 750/s, DigitalOcean 800/s; the app is far
  below). Mitigation: the README's tested list; the `integration` checks on real accounts.
- **B2 facts rest on third-party reports** (501 for `If-None-Match`, `GetBucketVersioning`
  answering `Enabled`): the fallbacks do not depend on them being exact (the worker probes,
  the desktop handles both answers); M9.6 confirms them.
- **Cost surprises on other providers**: egress (AWS, GCS), minimum durations (Wasabi), kept
  versions (B2 without a key that may delete versions). Mitigation: README cost notes per
  provider, the probe's `versions_kept` warning.
- **botocore upgrades** (Dependabot) changing defaults again, as 1.36 did with checksums:
  the path-style and checksum-header pins fail CI first.
- **Mixed app versions on one Runpod account**: an older desktop's cloud setup rewrites the
  template without the two new variables; the newer desktop then reports it outdated and the
  worker signs with `auto` meanwhile (correct for R2, wrong for B2). Accepted: the outdated
  report says what to do, and the older desktop cannot use B2 anyway.
- **Region derivation guesses wrong** for an unknown host: the check fails with
  `storage_region_wrong` and, where the provider says, the expected region; the field is there
  to enter it.
