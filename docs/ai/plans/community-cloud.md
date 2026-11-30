# Plan: Community Cloud support

**Deferred, not built.** The architect decided on Secure Cloud only (A38,
`docs/human/requirements.md` "Cloud GPU types and Community Cloud", 2026-11-30). This plan is
kept for a later decision. Its examples use the RTX A5000 and A4500; the Secure candidates are
the seven of `plans/secure-gpus.md` §2.

One of the architect's three plans (`docs/human/requirements.md` "Cloud GPU types and Community
Cloud"; the others are general S3 compatibility and `plans/secure-gpus.md`). Today every pod is
created on Secure Cloud (`runs/constants.py` `POD_CLOUD`) with the backup Global Volume mounted
and `queue` for deploy when available. This plan covers what supporting Runpod's Community
Cloud would take, what it costs and what it gains.

The design it builds on: `architecture.md` §3.7 (launch, cloud setup, backup volume), §5.3
(backup), §5.4 (credentials in the pod), §9 ("Presigned R2 URLs"), `research/runpod.md` §3,
§12 (storage, cloud tiers) and `plans/secure-gpus.md` (the ordered candidate sequence this plan
extends).

Nothing in this plan starts anything on Runpod.

## 1. What differs on Community Cloud

- **The backup volume.**
  - Network volumes are documented as Secure only.
  - For Global Volumes, no docs page or spec text names a tier. Runpod says they mount "in any
    Runpod data center", and Community hosts are peer providers, not Runpod data centers.
  - So the plan assumes the backup volume cannot be mounted there. This is an unconfirmed
    assumption: it matches the architect's recollection (requirements "Cloud GPU types and
    Community Cloud"), but nothing verifies it yet. A Community create with `mounts.global`
    (a write, the architect's go needed) or Runpod support would settle it
    (`research/runpod.md` §12, item 10).
  - Until then, a Community create sends no `mounts.global`.
- **Deploy when available.** `queue` is Secure only, so a Community machine is an immediate
  create or nothing. Waiting for one means the desktop retries, which works only while the app
  is open, unlike today's queue.
- **Global Networking** (the private pod-to-pod network): the app does not use it, so it does
  not matter here.
- **SSH, secrets and the pod-scoped key**: [I] the same mechanisms on both tiers. The app uses
  only the proxied SSH, which every pod has.
- **Reliability**: Runpod rates it "Variable", and a host that goes away ends the pod mid-run.
  Runpod is no longer accepting new Community hosts, so the supply may shrink.
- **Image pull**: no figures. Small providers' uplinks are likely slower than the 80 MB/s
  measured on Secure, and no layer is cached on a new host. The 20 min start-up allowance of
  `MAX_RUNTIME_S` should still hold.
- **Price** per GPU hour, Community against Secure:
  - RTX A5000: $0.16 against $0.27;
  - RTX A4500: $0.19 against $0.25;
  - RTX 3090: $0.22 against $0.50;
  - RTX 4090: $0.34 against $0.89.

## 2. Security

- The host's operator controls the machine. The audio, the transcripts and the pod's
  environment are readable by a third party. The environment holds the bucket-scoped
  read-write R2 token that the desktop shares (A18) and the pod-scoped Runpod key.
- A leaked R2 token gives read, overwrite and delete over the whole bucket: every user's audio
  and subtitles, not only this run's. Runpod's own guidance puts "sensitive data" on Secure
  Cloud.
- So a precondition of Community support is that the pod no longer holds a long-lived,
  bucket-wide key. Options:
  - per-run presigned URLs (architecture §9 "Presigned R2 URLs"), covering the lease,
    manifests, audio, results, `_done.json`, `status.json` and the log;
  - [I, not researched] Cloudflare R2's temporary credentials scoped to a prefix and a time;
    these would need a Cloudflare API token on the desktop.
  That change is not planned yet: it is an idea in architecture §9 ("Presigned R2 URLs"). It
  would help Secure Cloud as well.
- Even then, the audio itself still sits on a third-party machine. That is the user's choice,
  so Community Cloud is opt-in.

## 3. What replaces the backup

- The backup protects one case: a result is transcribed but its R2 upload fails; the next run
  then uploads it from the volume instead of transcribing it again. R2 stays the primary copy.
- On a Community pod the worker runs with the backup off, through a new explicit value (for
  example `TRANSCRIBE_BACKUP_DIR=off`; today an empty value means the default path). It then
  writes no copies to the throw-away container disk and restores nothing.
- A result whose upload failed after the retries is then lost and transcribed again at the next
  run. The worker already ends such a run as failed, so the loss is visible. The cost is that
  file's GPU time.
- No other storage fits: a network volume is Secure only, R2 is the store whose failure the
  backup covers, and the container disk dies with the pod.

## 4. How the launch would use it

- An opt-in setting, off by default (a product question when it comes). Its text names the
  trade-off: cheaper, third-party hosts, no result backup, no waiting while the app is closed.
- With the setting on, the Community candidates come in as immediate steps after the Secure
  ones and before the Secure queue (`plans/secure-gpus.md` §5). An illustration with two
  types (not the current order or set): A5000 Secure → A4500 Secure → A5000 Community → A4500
  Community → queued A5000 Secure.
- A Community step sends `cloud: COMMUNITY`, no `mounts.global` and no `queue`, and the env
  turns the backup off. The outcome rules are the Secure sequence's.
- The sequence budget (`plans/secure-gpus.md` §5) stays as it is. With more creates, it
  matters more: a step that would start more than `LAUNCH_SEQUENCE_BUDGET_S` (240 s) after the
  budget started is not sent. The lease window covers the latest send, its list lag and the
  clock difference, so the lease does not lapse on another computer before the pod is listed.
  Later steps are simply skipped when the budget is spent. Normally all steps take seconds.
- The candidate entries gain a cloud field, and the estimate uses each entry's own price
  (Community prices from the catalog's `price.community`).
- Reaper, activity check, pod names, deadlines and the cancel paths are unchanged: they work on
  names and pod ids, not on the cloud tier.
- The run records the pod's cloud tier, and the Cloud page shows it next to the GPU.
- Later, not in the first version: while the Secure queue waits and the app is open, retry the
  Community steps every few minutes. A Community pod that places would cancel the queued pod;
  the two-pod race is handled by the verified stops.

## 5. Cost benefit

- On the measured run (about 1.9 h of pod time for 59.5 h of audio):
  - A5000 Secure: about $0.51;
  - A5000 Community: about $0.30 (−41%);
  - A4500 Secure: about $0.55;
  - A4500 Community: about $0.42 (estimated pace).
- So about $0.20 saved per 60 h of audio. Global Volume storage is negligible either way.
- The larger gain is availability: a further pool of machines when Secure has none.

## 6. Parts

- **C0 Prerequisite: no bucket-wide key in the pod** (§2; not planned yet, an idea in
  architecture §9 "Presigned R2 URLs"; it needs its own plan first).
- **C1 Worker: backup off**
  - Scope: an explicit value turns the backup off (no writes, no restore), and the log says so.
  - Docs: architecture §5.3.
  - Tests: a flow test without a backup directory.
  - Size: S. Contracts unchanged.
- **C2 Desktop: Community candidates**
  - Scope: the cloud field on candidates; Community steps in the sequence (§4); the estimate;
    the run's cloud tier; the setting in the backend and the CLI.
  - Docs: architecture §3.7.
  - Tests: as in `plans/secure-gpus.md` A3, plus a Community step after the Secure ones, a
    body without `mounts.global` and `queue`, and the backup-off env.
  - **High effort.** Size: M.
- **C3 GUI**: the setting with its explanation, and the tier on the Cloud page. Size: S.
- **C4 Verification** (an approved run): that a Community create with `mounts.global` is
  refused, and a full run on a Community pod.

Order: C0 first; C1 and C2 in parallel after `plans/secure-gpus.md` A3; then C3; then C4.

## 7. Recommendation

- Not now (the architect chose Secure Cloud only, A38). The saving is small in absolute terms.
  Until C0 exists, Community Cloud would put a read-write key to the whole bucket on
  third-party hosts, and it gives up the backup and the unattended wait.
- Build it when both hold:
  - the pod holds no long-lived bucket-wide key (C0);
  - the Secure candidates (`plans/secure-gpus.md`) still leave long waits, seen in the runs'
    `launch_attempts` and wait times.

## 8. Risks

- **Data exposure** on third-party hosts (§2). C0 limits it to one run's objects; the audio
  stays exposed by nature.
- **Host loss mid-run**: the pod ends, finished results are in R2, the in-flight job and any
  result whose upload failed are redone at the next run.
- **Slow image pulls**: a longer billed start-up, still within the start-up allowance.
- **No unattended wait**: with the app closed, only the Secure queue waits.
- **Shrinking supply**: Runpod takes no new Community hosts.
- **The Global Volume assumption** (§1) may be wrong. If a Community pod can mount it after
  all, C1 is not needed and the backup stays.
