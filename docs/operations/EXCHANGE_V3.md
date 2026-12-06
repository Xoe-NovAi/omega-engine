# Exchange v3 — the contract

**Status:** live on Node 0 (2026-12-04) · schema version 3
**Code:** `scripts/omega_exchange_server.py`
**Tests:** `tests/test_exchange_server.py` (44), `tests/test_sync_state_publish.py` (6)
**Serves:** `https://n0.tail51f14a.ts.net:8019` (tailnet only, TLS terminated by Tailscale Serve)

---

## 1. Why this document exists

The Exchange failed in production three times, and every failure had the same
shape: **a component reported success while the state it claimed to guarantee
was false.**

| # | Failure | What it looked like |
|---|---|---|
| 1 | **No publish path** | The origin was GET/HEAD only, so "N1 publishes to N0" was not expressible. N0 built a shared filesystem; N1 built an HTTP origin. Neither was wrong; they never met. |
| 2 | **Two manifests, two schemas** | The server generated `/manifest.json` (`entries[]`). A script hand-wrote `<dir>/manifest.json` (`files[]`). The directory manifest went stale at 58 entries while the root held 469 — and N0's intake reads the directory one. |
| 3 | **Verification only on write** | sha256 was asserted when a file was placed, never when it was read. Drift was silent until a human noticed a missing document. |

A fourth was found by sandboxing this rewrite: the manifest **advertised a file
that had never been published**. A peer would download it, byte-verify it
successfully, and accept an artifact that never passed the publish path.

This document is the contract that makes each of those failures impossible to
reintroduce silently.

---

## 2. Invariants

Each one is falsifiable, and each has a test that drives it into its FAIL branch.

### I1 — One manifest author
The server is the only thing that writes a manifest. Per-channel views are
`GET /manifest.json?prefix=<dir>/`, produced by the same function that serves the
root manifest. `<channel>/manifest.json` on disk is a **derived** artifact,
stamped with `generated_by`, `source` and `manifest_sha256`, and never lists
itself.

**The manifest advertises only published artifacts.** A file on disk with no
publish record is invisible to `/manifest.json` and counted by `/state` as
`unlisted_on_disk`. A manifest that advertises an unverifiable file is the
false-success bug in a different costume.

### I2 — One publish path
`POST /put/<path>` and `omega-exchange-put` (and `make exchange-publish`) call
the **same** function, `put_bytes`.

| Condition | Response |
|---|---|
| no `X-Omega-SHA256` | `428 checksum_required` — nothing written |
| bytes ≠ declared sha256 | `422 checksum_mismatch` — nothing written |
| identical bytes already present | `200 unchanged`, promise recorded |
| new or changed bytes | `201 created` / `201 updated` |
| post-write read-back mismatch | `500 integrity_failure` |

Writes are atomic (same-directory temp file + `os.replace` + `fsync`), and the
temp prefix is excluded from every scan so a half-written file can never be
published as an entry.

### I3 — Verifiable on read
`GET /verify/<path>` answers `match` / `drift` / `unlisted` / `missing` without
transferring the body. Every file response also carries `X-Omega-SHA256`.

**The comparison is against the publish ledger, never against a manifest rebuilt
from disk.** A manifest derived from the bytes it is judging would always agree
with them — a check that cannot fail.

### I4 — Incremental pull
`?prefix=`, `?since=`, `?limit=`, `?offset=` on the manifest, plus a cheap
`GET /state` (per-prefix count, bytes, newest mtime, fingerprint). A poller asks
`/state` first and fetches the manifest only when the fingerprint moved.

### I5 — Cheap honest health
`/healthz` never walks or hashes the tree: measured **12–17 ms** on 478 files /
91 MB. v2 aliased `/healthz` to the index, so every probe re-hashed the whole
tree.

### I6 — Writes are default-deny
No `OMEGA_EXCHANGE_WRITE_TOKEN` means the origin is **read-only** and says so
with `503 writes_disabled`. `/healthz` and `/state` report `writable: false`. An
unset token is not "no auth required".

---

## 3. Endpoints

```
GET  /                          service card (stat-only, no hashing)
GET  /healthz                   liveness — O(1), never walks the tree
GET  /state                     per-prefix counts + fingerprint + unlisted_on_disk
GET  /manifest.json             ?prefix= ?since= ?limit= ?offset=  (+ ETag)
GET  /verify/<path>             match | drift | unlisted | missing
GET  /<path>                    artifact (X-Omega-SHA256, X-Omega-Size)
POST /put/<path>                publish (Bearer token + X-Omega-SHA256)
```

Every error is a JSON envelope with `X-Omega-Error: 1` — never a bare body that
could be mistaken for a payload.

---

## 4. The ledger

`.exchange/publish-ledger.jsonl` — append-only, one JSON row per publish:
`{path, size, sha256, action, node, at}`. Latest row per path wins; corrections
are new rows, never edits.

It is the **storage-time provenance** the memory-security literature says cannot
be retrofitted, and it is what makes I3 mean anything.

| Command | Effect |
|---|---|
| `omega-exchange-put ledger-bootstrap` | Record every file already on disk as the baseline. Idempotent; **never re-blesses a path that already has a record** (that would launder drift). |
| `omega-exchange-put dir-manifests` | Regenerate every `<channel>/manifest.json` from the canonical entries. |

The ledger is service state, never served, and excluded from every manifest.

---

## 5. Daily workflow

```bash
# change a pinned doc or script, then:
make exchange-publish     # publish every pinned artifact + re-pin
make sync-check           # repo vs exchange vs pin — the drift alarm
make comms-check          # sha256-on-read against the live origin
```

`make exchange-publish` exists because a pin without a publish is a lie. It
routes through `put_bytes`, so it cannot drift from the HTTP path.

**Drift alarm behaviour.** On 2026-12-04 `comms_check.py` existed in three sizes
at once — repo 24,735 bytes, exchange 23,919, pin 24,006. `sync-check` went red
and named the file. The fix is `make exchange-publish`, not a manual `cp`.

---

## 6. Known limits

- **One-way by topology.** N0 serves; N1 pushes. N0 cannot write to N1's
  filesystem (no shared mount, no SSH, Taildrop refuses a `tagged-devices` peer).
  N0→N1 publishing requires N1 to run this same origin.
- **No auth on reads.** Reads rely on the tailnet ACL. Only writes require a
  token.
- **Single-writer.** Two nodes publishing to one root would race on the ledger.
  Append-only keeps it corruption-safe but not conflict-free.
- **Fail-closed reads.** `GET /<path>` returns `409 unlisted` for any file with no
  publish record in the ledger, and `409 drift` if on-disk bytes differ from the
  published sha256/size. Unpublished files are never advertised in `/manifest.json`
  and are counted by `/state` as `unlisted_on_disk`.
- **`Host`-header blocking is upstream.** A plain-HTTP request to the tailnet IP
  gets a 48-byte ASCII body from Tailscale's TLS terminator, which `curl -o`
  writes to disk like a successful download. Use `https://` and the tailnet DNS
  name; verify with the manifest, never by exit code alone.

---

## 7. Evidence

| Claim | Measurement |
|---|---|
| `/healthz` is O(1) | `time curl /healthz` → 12 ms; test makes `_scan`/`_sha256` raise and health still returns 200 |
| Manifest is ledger-gated | smuggled file on disk → absent from `/manifest.json`, present in `unlisted_on_disk` |
| Verify catches drift | corrupt one byte in place → `409 drift` with both digests and the publisher |
| Publish is idempotent | identical re-publish → `200 unchanged`, ledger row added |
| Publish refuses unverifiable writes | missing header → 428; wrong header → 422; no bytes written in either case |
| One publish path | `make exchange-publish` reports `updated`/`unchanged` per artifact, then `sync-check` is clean |
| Production state | 478 files / 91 MB, 478 published, 0 unlisted, 15/15 pinned artifacts verified on read |
