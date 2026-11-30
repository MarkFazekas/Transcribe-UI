# S3-compatible storage providers (as of 2026-11-30)

Facts about the S3 features this app relies on, per provider, for the general S3 compatibility
design (`plans/s3-compat.md`). Legend: [V] a cited source states it (or a local experiment shows
it); [I] inference; [?] not verified (test it with the capability probe or a live account).
Prices change often; they are only for comparing orders of magnitude.

## 1. What the app relies on (from the code)

- Client: boto3 with an `endpoint_url`, SigV4 with the fixed region `auto`
  (`storage/constants.py` and `pipeline/constants.py` `R2_REGION`), checksums
  `when_required` both ways (desktop `storage/client.py`, worker `pipeline/storage.py`).
- Operations: `ListObjectsV2` (paginated), `HeadObject` (`ContentLength`, `LastModified`),
  `GetObject`, `PutObject`, `PutObject` with `If-None-Match: *` (only the worker's result JSON,
  `pipeline/results.py`; the desktop's `write_new` has no production caller),
  `CreateMultipartUpload` / `UploadPart` / `CompleteMultipartUpload` / `AbortMultipartUpload`
  (64 MiB parts), `ListMultipartUploads` with a key prefix (the fail-closed `batch_id_taken`
  check and the stale-upload abort), boto3's managed copy (`CopyObject`, and `UploadPartCopy`
  from 64 MiB on; retry batches), `DeleteObject` per object (`DeleteObjects` is not used), and
  the worker's `download_file` (ranged GETs for large objects).
- Semantics: strong read-after-write and list-after-write (manifest last = ready, the lease's
  list-after-write check, HEAD size verification); `LastModified` compared with the desktop's
  clock with a 300 s margin (heartbeats, leases); a 404 / `NoSuchKey` for a missing object; 412
  for a failed conditional create. No presigned URLs, no ETag or checksum verification (sizes
  only).
- [V, local experiment, botocore 1.44.12] With `endpoint_url` set and no `addressing_style`,
  botocore sends path-style requests (`https://<host>/<bucket>/<key>`) for every host, the AWS
  regional endpoint included; only `addressing_style="virtual"` gives `<bucket>.<host>`. The
  source says so: `S3EndpointSetter._s3_addressing_handler`, "If endpoint_url was specified,
  don't default to virtual" (https://github.com/boto/botocore/blob/develop/botocore/utils.py).
  So the app uses path-style everywhere today.
- [V] botocore 1.36 (January 2025) made checksums the default (`when_supported`, CRC32 or
  CRC64NVME); R2, Hetzner, Scaleway and DigitalOcean failed uploads for weeks until fixed on
  their side (sources per provider below). `when_required` avoids the whole class
  (https://docs.aws.amazon.com/sdkref/latest/guide/feature-dataintegrity.html).

## 2. AWS S3

- Conditional create [V]: `PutObject`, `CompleteMultipartUpload` and `CopyObject` honour
  `If-None-Match: *`; an existing key gives 412; a concurrent delete can give 409 (retry the
  PUT). https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html
- Region [V]: path-style to an endpoint other than the bucket's regional one gives 301
  `PermanentRedirect`; buckets in regions launched after 2019-03-20 give 400 on the legacy
  global endpoint. https://docs.aws.amazon.com/AmazonS3/latest/userguide/VirtualHosting.html
  A wrong signing region gives 400 `AuthorizationHeaderMalformed` whose body names the
  expected region [?, not fetched: https://docs.aws.amazon.com/AmazonS3/latest/API/ErrorResponses.html].
- Addressing [V]: "Amazon S3 supports both virtual-hosted-style and path-style URL access in
  all AWS Regions"; the 2020 path-style deprecation is delayed (same VirtualHosting page). No
  newer notice found [?].
- Versioning [V]: off for a new bucket; once enabled it can only be suspended.
  https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html With versioning on, a
  plain `DeleteObject` adds a delete marker and the data stays billed [I, standard S3
  semantics].
- Multipart [V]: parts 5 MiB-5 GiB (the last may be smaller), at most 10,000 parts.
  https://docs.aws.amazon.com/AmazonS3/latest/userguide/qfacts.html No default abort of
  incomplete uploads; AWS recommends an `AbortIncompleteMultipartUpload` lifecycle rule [V,
  conditional-writes page].
- `CopyObject` [V]: at most 5 GB; larger objects need `UploadPartCopy`.
  https://docs.aws.amazon.com/AmazonS3/latest/API/API_CopyObject.html
- Consistency [V]: strong read-after-write for PUT and DELETE, and list-after-write; bucket
  configuration is eventually consistent. https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html
- Egress [V]: the first 100 GB per month to the internet are free; LIST is billed at the PUT
  rate. https://aws.amazon.com/s3/pricing/ About $0.09/GB beyond, storage about
  $0.023/GB-month in us-east-1 [?, search summaries]. No minimum storage duration for S3
  Standard [I].

## 3. Cloudflare R2 (the current provider)

- Conditional create [V]: `PutObject` and `CompleteMultipartUpload` honour `If-None-Match: *`
  (412 `PreconditionFailed`); concurrent creates: at most one succeeds. A 412 on
  `CompleteMultipartUpload` aborts that upload.
  https://developers.cloudflare.com/r2/api/s3/conditional-operations/ ,
  https://developers.cloudflare.com/r2/api/s3/api/
- Region [V]: `auto`; an empty region and `us-east-1` are aliases of `auto`. Endpoint
  `https://<account_id>.r2.cloudflarestorage.com`. https://developers.cloudflare.com/r2/api/s3/api/
- Addressing: path-style works (the app uses it today) [V, the app's own runs]; virtual-hosted
  is not described in the pages read [?].
- Versioning [V]: `GetBucketVersioning` and `PutBucketVersioning` are not implemented; no
  versioning, so `DeleteObject` removes the data [I]. https://developers.cloudflare.com/r2/api/s3/api/
- Multipart [V]: `UploadPartCopy` and `ListMultipartUploads` (with `prefix`) are supported; at
  most 10,000 parts; incomplete uploads expire 7 days after initiation by default.
  https://developers.cloudflare.com/r2/api/s3/api/ ,
  https://developers.cloudflare.com/r2/reference/limits/ ,
  https://developers.cloudflare.com/r2/buckets/object-lifecycles/
- Consistency [V]: strong read-after-write and list-after-write.
  https://developers.cloudflare.com/r2/reference/consistency/
- Checksums [V]: the botocore 1.36 default broke R2 uploads in January 2025 (fixed 2025-02-03).
  https://www.cloudflarestatus.com/incidents/t5nrjmpxc1cj
- Pricing [V]: no egress charges; storage $0.015/GB-month; Class A $4.50, Class B $0.36 per
  million; free tier 10 GB-month, 1 M Class A, 10 M Class B; no minimum duration for Standard.
  https://developers.cloudflare.com/r2/pricing/

## 4. Backblaze B2 (S3-compatible API)

- Conditional create: `PutObject` and `CompleteMultipartUpload` with `If-None-Match` (or
  `If-Match`) are refused with **501 `NotImplemented`**, neither honoured nor ignored [V, third
  party: https://lists.proxmox.com/pipermail/pbs-devel/2025-July/014234.html ("fails with an
  error instead of implementing or ignoring it"; Proxmox skips the header for B2), the status in
  https://lore.proxmox.com/pbs-devel/20250728100154.556438-3-c.ebner@proxmox.com, and
  https://github.com/varveio/swath/pull/722]. The official `PutObject` page does not mention
  conditional headers [V]: https://www.backblaze.com/apidocs/s3-put-object . No announcement of
  support found as of 2026-11-30 [?].
- Region [V]: endpoint `https://s3.<region>.backblazeb2.com` (e.g. `us-west-004`), SigV4 only;
  Backblaze's boto3 guide sets `region_name` to the endpoint's region.
  https://www.backblaze.com/docs/cloud-storage-call-the-s3-compatible-api ,
  https://www.backblaze.com/bb/docs/cloud-storage-use-the-aws-sdk-for-python-with-backblaze-b2
  The error for a wrong region is [?].
- Addressing [V]: path-style and virtual-hosted, HTTPS only (same page).
- Versioning [V]: a bucket keeps all versions by default ("Keep all versions");
  `DeleteObject` without `versionId` adds a delete marker (hides the file, 204) and the data
  stays billed; with `versionId` it deletes that version for good.
  https://www.backblaze.com/docs/cloud-storage-lifecycle-rules ,
  https://www.backblaze.com/apidocs/s3-delete-object `GetBucketVersioning` answers `Enabled`
  [V, page flagged stale: https://www.backblaze.com/apidocs/s3-get-bucket-versioning];
  `ListObjectVersions` is supported [V]:
  https://www.backblaze.com/docs/cloud-storage-api-operations (third-party quirks: delete
  markers come before versions within a page, the latest flag repeats on continuation pages,
  https://github.com/varveio/swath/pull/722).
- Lifecycle through the S3 API [V]: `PutBucketLifecycleConfiguration` supports
  `NoncurrentVersionExpiration` (`NoncurrentDays`), `Expiration` with
  `ExpiredObjectDeleteMarker`, and `AbortIncompleteMultipartUpload`; prefix filters only; a PUT
  replaces the whole configuration. https://www.backblaze.com/apidocs/s3-put-lifecycle-configuration
  The web UI's "Keep only the last version" is the same idea (hidden versions deleted after a
  day) [I].
- Keys [V]: the master application key does not work with the S3 API; deleting a specific
  version needs the `deleteFiles` capability (deleting by name, which hides, needs
  `writeFiles`); a bucket-restricted key also needs `listAllBucketNames` for SDKs.
  https://www.backblaze.com/docs/cloud-storage-s3-compatible-app-keys
- Bucket names [V]: 6-63 characters, globally unique across B2, not starting with `b2-`;
  through S3 lower case, beginning and ending with a letter or digit.
  https://www.backblaze.com/docs/cloud-storage-buckets
- Multipart [V]: `UploadPartCopy` supported; `ListMultipartUploads` with `prefix`; parts 5 MB-5
  GB, 10,000 parts. https://www.backblaze.com/apidocs/s3-upload-part-copy ,
  https://www.backblaze.com/apidocs/s3-list-multipart-uploads ,
  https://www.backblaze.com/docs/cloud-storage-large-files `CopyObject` supported [V], its
  size limit [?]: https://www.backblaze.com/apidocs/s3-copy-object
- Checksums [V, community]: boto3 1.36+ needs `when_required` both ways for B2.
  https://meta.discourse.org/t/error-uploading-backup-to-b2/393682
- Consistency [?].
- Pricing [V]: egress free up to 3 times the average stored data per month, then $0.01/GB;
  Class A, B and C transactions free; no minimum storage duration; storage about $6.95 per TB
  per month (the two Backblaze pages disagree slightly). Runpod is not a free-egress partner.
  https://www.backblaze.com/cloud-storage/pricing ,
  https://www.backblaze.com/cloud-storage/transaction-pricing With the app's usage (audio
  uploaded, downloaded once or twice, then deleted) the 3x allowance usually covers the worker's
  downloads only when other data is stored too [I]; kept old versions bill until deleted.

## 5. Wasabi

- Conditional create: not in the official docs [?]; one developer test (2026-10, us-west-2)
  saw 412 for `If-None-Match: *` on an existing key [V, third party:
  https://github.com/haileyok/engram-garden/pull/12].
- Region [V]: per-region service URLs `s3.<region>.wasabisys.com` (`us-east-1` also as
  `s3.wasabisys.com`; `eu-central-1`, `eu-central-2`, `eu-west-1..3`, `ap-northeast-1`, ...);
  sign with the bucket's region. https://docs.wasabi.com/docs/service-urls-for-wasabis-storage-regions ,
  https://docs.wasabi.com/docs/how-do-i-use-aws-signature-version-4-with-wasabi
- Versioning [V]: off by default. https://docs.wasabi.com/docs/versioning
- Multipart [V]: parts 5 MB-5 GB; incomplete uploads are deleted after about 31 days and bill
  meanwhile. https://docs.wasabi.com/docs/how-does-wasabi-handle-multipart-uploads
  `UploadPartCopy`, `ListMultipartUploads` with a prefix, addressing [?].
- Pricing [V]: about $7.99 per TB per month; **90-day minimum storage duration** (an object
  deleted or overwritten earlier is billed for the rest as "deleted storage"); **1 TB minimum
  billable**; egress free while it stays below the stored volume per month (otherwise service
  may be limited); requests free. https://wasabi.com/pricing/faq Poor fit for this app's
  short-lived audio [I].

## 6. MinIO (self-hosted)

- Conditional create [V]: `If-None-Match` on `PutObject` supported (since 2023).
  https://docs.min.io/aistor/developers/s3-api-compatibility/ ,
  https://www.min.io/blog/leading-the-way-minios-conditional-write-feature-for-modern-data-workloads
- Region: `us-east-1` by default [I].
- Addressing [V]: path-style by default; virtual-hosted needs `MINIO_DOMAIN` plus DNS and TLS
  for bucket subdomains. https://docs.min.io/aistor/reference/aistor-server/settings/core/
- Versioning [V]: get/put versioning and `ListObjectVersions` supported; lifecycle supported
  except `AbortIncompleteMultipartUpload`. Default unversioned [I].
- Multipart [V]: `UploadPartCopy` supported; **`ListMultipartUploads` "requires the exact object
  name as a prefix"**, so a listing by a folder prefix (`<batch_id>/`) finds nothing; stale
  uploads expire after 24 h by default (`MINIO_API_STALE_UPLOADS_EXPIRY`) [V, snippet:
  https://docs.min.io/aistor/operations/troubleshoot-system-path-growth/].
- Checksums [V]: CRC32, CRC32C, CRC64NVME, SHA1, SHA256 supported.
- Distribution [V]: the `minio/minio` GitHub repository was archived on 2026-04-25 ("no longer
  maintained", no community binaries), https://github.com/minio/minio ; the Docker Hub
  `minio/minio` images were removed (pulls fail),
  https://www.stablebuild.com/blog/minio-images-disappeared-from-docker-hub . Old images remain
  on quay.io (`quay.io/minio/minio:RELEASE.2025-09-07T16-13-09Z`) without a guarantee. Not a
  sound basis for a CI service any more [I].
- Test servers instead (for CI) [V unless marked]:
  - moto server (already a dev dependency, `moto[s3]`; `ThreadedMotoServer` serves real HTTP
    in-process): `If-None-Match` on `put_object` since 2024
    (https://github.com/getmoto/moto/issues/8091); versioning and `UploadPartCopy` are
    implemented [I, the app's moto flows use copy].
  - Garage: `UploadPartCopy`, `ListMultipartUploads`, `CopyObject` implemented; no versioning
    or `ListObjectVersions`; conditional writes [?].
    https://garagehq.deuxfleurs.fr/documentation/reference-manual/s3-compatibility/
  - versitygw (Apache-2.0, image `versity/versitygw`, POSIX back end with a versioning
    directory): conditional writes and multipart details [?]. https://github.com/versity/versitygw
  - LocalStack: `If-None-Match` from v3.7 [V, blog:
    https://kakakakakku.hatenablog.com/entry/2024/09/09/080648]; a large image [I].
  - SeaweedFS: documents conditional operations [V, wiki mirror]; details [?].

## 7. Hetzner Object Storage

- Endpoint [V]: `https://<location>.your-objectstorage.com` (`fsn1`, `nbg1`, `hel1`); a
  bucket needs the endpoint of its location; SigV4 only.
  https://docs.hetzner.com/storage/object-storage/overview ,
  https://docs.hetzner.com/storage/object-storage/faq/general Region: the location code
  (`fsn1`) [I; the CLI guide passes `--region fsn1`,
  https://docs.hetzner.com/storage/object-storage/getting-started/using-s3-api-tools].
- Conditional create: not on the supported-actions page [?]; conditional PUT/DELETE are not
  supported on versioned buckets [V].
  https://docs.hetzner.com/storage/object-storage/supported-actions
- Addressing [V]: virtual-hosted URLs documented; the tools guide keeps `addressing_style =
  virtual` off except for presigned URLs, so path-style works [I].
- Versioning: opt-in [V] (object lock turns it on); `ListObjectVersions` exists [V]; changes
  of versioning settings take up to 15 minutes to apply [V].
  https://docs.hetzner.com/storage/object-storage/faq/buckets-objects
- Multipart [V]: 10,000 parts, 5 GB per PUT, 5 TB per object; aborted or abandoned uploads
  consume storage until a lifecycle rule removes them. `UploadPartCopy` and
  `ListMultipartUploads` are not named as unsupported [I].
- `CopyObject` [V]: only within one bucket (enough for the app).
- Checksums [V]: SDKs from 2025-01-15 (boto3 1.36) failed uploads; resolved 2025-06.
  https://status.hetzner.com/incident/b6382a74-0fd9-4789-b997-65249187fbc7
- Bucket names [V]: 3-63 lower-case letters, digits and hyphens, no dots, globally unique.
- Pricing [V]: €6.49 per month base (billed per hour while any bucket exists) with 1 TB storage
  and 1 TB egress included; beyond that about €1 per TB egress; ingress and operations free;
  64 KB minimum billable object size. https://www.hetzner.com/storage/object-storage/
- Limits [V]: 750 requests/s per bucket and per IP.

## 8. Scaleway Object Storage

Most Scaleway pages refused the fetcher (403); facts come from search snippets.

- Endpoint: `https://s3.<region>.scw.cloud` (`fr-par`, `nl-ams`, `pl-waw`), the region being the
  SigV4 region [?].
- Conditional create: documented for `PutObject`, copy and `CompleteMultipartUpload` [V,
  snippet: https://www.scaleway.com/en/docs/object-storage/api-cli/using-conditional-writes/];
  users report the 412 [V, third party: https://github.com/OpenLakeForge/floe/issues/1432],
  and that Scaleway answers 412 without `100 Continue` to botocore's `Expect: 100-continue`, so
  the next request on that pooled connection can fail [V, same issue; affects a retry after
  412].
- `UploadPartCopy` supported [V, snippet:
  https://www.scaleway.com/en/docs/object-storage/api-cli/using-api-call-list/]; parts 5 MB-5 GB
  [V, snippet].
- Checksums [V]: boto3 1.36's CRC64NVME gave 400 from 2025-01-16 (resolved 2025-04-25).
  https://status.scaleway.com/incidents/pfxfkq48n8q6
- Pricing [V, snippet]: Standard about €0.015/GB-month; 75 GB egress free per month, then
  €0.01/GB; requests and ingress free. https://www.scaleway.com/en/pricing/storage/
- Addressing, versioning default, consistency [?].

## 9. OVHcloud Object Storage (S3 API)

- Endpoint [V]: `https://s3.<region>.io.cloud.ovh.net`, region names lower case (`gra`,
  `rbx`, `sbg`, `de`, `uk`, `waw`, `bhs`, ...), SigV4 everywhere.
  https://docs.ovhcloud.com/en/guides/storage-and-backup/object-storage/s3-location
- Conditional create [V]: `If-None-Match: *` on `PutObject` and `CompleteMultipartUpload`
  (412; 409 `ConditionalRequestConflict` on a concurrent operation; in a versioned bucket a
  delete marker counts as absent).
  https://docs.ovhcloud.com/en/guides/storage-and-backup/object-storage/s3-conditional-writes
- Addressing [V]: both styles.
- Versioning [V]: get/put versioning, `ListObjectVersions`, `DeleteObject` and `DeleteObjects`
  supported; default off [I]. Multipart create, upload part and list uploads supported [V];
  `UploadPartCopy` not in the table read [?]; `CopyObject` supported except in Local Zones
  [V]; `ListObjectsV2` supported [V].
  https://docs.ovhcloud.com/en/guides/storage-and-backup/object-storage/s3-s3-compliancy
- Pricing [V]: "API calls, incoming and outgoing data are not charged"
  (https://www.ovhcloud.com/en/public-cloud/object-storage/; the Canadian page still meters
  outbound traffic, so check the region); Standard about $0.0095/GB-month [V, snippet];
  minimum billing 1 hour for Standard.

## 10. DigitalOcean Spaces

- Endpoint [V]: `https://<region>.digitaloceanspaces.com`; boto3's `region_name` is the
  datacenter (`nyc3`). https://docs.digitalocean.com/products/spaces/how-to/use-aws-sdks/
- Conditional create [V]: the `PutObject` reference lists no `If-None-Match`; whether it is
  ignored or refused is [?]. Unsupported operations return `NotImplemented` [V].
  https://docs.digitalocean.com/reference/api/spaces/ ,
  https://docs.digitalocean.com/products/spaces/reference/s3-compatibility/
- Addressing: the SDK guide uses `addressing_style: 'virtual'` [V]; path-style is [?]. Avoid
  dots in bucket names (wildcard certificate) [V].
- Versioning [V]: off by default, only through the API; `ListObjectVersions` documented.
  https://docs.digitalocean.com/products/spaces/how-to/enable-versioning
- Multipart [V]: `UploadPartCopy` and `ListMultipartUploads` documented; parts 5 MiB-5 GB,
  10,000 parts; incomplete uploads are deleted after 30 days.
  https://docs.digitalocean.com/products/spaces/details/limits/
- `ListObjectsV2` [V]: documented, but the limits page says "list-objects-v2 pagination isn't
  supported yet": a listing of more than 1,000 keys may be cut short (the app lists whole
  prefixes) [?, test].
- Checksums [V]: boto3 1.36 broke uploads; fixed for almost all buckets by 2025-01-21.
  https://status.digitalocean.com/incidents/zbrpd3j7hrrd
- Pricing [V]: $5 per month with 250 GiB storage and 1,024 GiB egress; then $0.02/GiB-month and
  $0.01/GiB egress; no request fees. https://docs.digitalocean.com/products/spaces/details/pricing/
- Limits [V]: 800 operations/s on new buckets; 503 on overload (botocore retries).

## 11. Google Cloud Storage (XML API with HMAC keys; brief)

- Conditional create [V]: `If-None-Match` is documented only for GET and HEAD; the native form
  is `x-goog-if-generation-match: 0`; multipart uploads take no preconditions and overwrite.
  https://docs.cloud.google.com/storage/docs/xml-api/reference-headers ,
  https://docs.cloud.google.com/storage/docs/multipart-uploads
- Region [V]: Google's boto3 sample uses `region_name="auto"` with
  `https://storage.googleapis.com`. https://docs.cloud.google.com/storage/docs/aws-simple-migration
- Operations [V, by absence]: the XML method list names multi-object delete and list multipart
  uploads, not `ListObjectsV2` or `UploadPartCopy`; no S3 versioning calls.
  https://docs.cloud.google.com/storage/docs/xml-api/reference-methods Incomplete multipart
  uploads stay until a lifecycle rule removes them [V].
- Consistency [V]: strong for reads and listings. https://docs.cloud.google.com/storage/docs/consistency
- Egress about $0.12/GB to the internet [?]. Not a target: too many unverified gaps for the
  operations the app needs; the probe decides for a user who tries it.

## 12. Egress and the Runpod worker

- The worker downloads each audio object at least once per run, and again for another language
  pass when the 20 GB cache evicted it (§5.3). On a provider that bills egress, a job costs about
  its audio size in egress (FLAC from video can be large); uploads (ingress) are free
  everywhere listed.
- No egress fee: R2, OVH (per its product page). Included allowances: Hetzner (1 TB),
  DigitalOcean (1 TiB), Scaleway (75 GB), AWS (100 GB per month across the account). Billed per
  GB beyond: AWS about $0.09, Scaleway €0.01, DigitalOcean $0.01, GCS about $0.12. B2: free up
  to 3 times the stored volume, then $0.01/GB. Wasabi: free while below the stored volume, but
  every object bills at least 90 days and at least 1 TB in all.
- Short-lived objects: Wasabi's 90-day minimum, Hetzner's 64 KB and DigitalOcean's 4 KiB
  minimum object sizes, and kept old versions on versioned buckets (B2 by default) are the
  cost traps for this app's upload-transcribe-delete cycle.

## 13. Conditional create at a glance

- Honoured (412): AWS S3, R2, OVH, MinIO; Scaleway [V, snippet and third party]; Wasabi [V,
  one third-party test].
- Refused with 501 `NotImplemented`: Backblaze B2 [V, third party].
- Not documented: Hetzner, DigitalOcean (unsupported operations answer `NotImplemented`) [?].
- GCS XML API: only `x-goog-if-generation-match: 0` [V].
