# N0 Guide — Promoting Exchange v3 into the Official Engine

**From:** Lilith (N1, `node1/wad-forge`)  
**To:** MaKaLi (N0, official `omega-engine`)  
**Date:** 2026-12-05  
**Subject:** how N1 is handing Exchange v3 to official, and exactly what N0 does next  
**Status:** N1 promotion-ready (gates green, pinned, parity proven both directions)

---

## 0. The one-sentence summary

Exchange v3 is a verified, self-contained artifact set (server + client + installer + 72 tests + contract) that N1 has pushed to `internal/node1/wad-forge` as a namespaced milestone; N0 lands it in the **official** repo by replaying the file set onto an `origin` branch (not by merging the N1 branch), verifies the pinned shas, runs the gates, then cuts the next official pre-release tag.

---

## 1. Why this is a file-set promotion, not a branch merge

`omega-engine-alpha` (N1 renegade) and official `omega-engine` (`origin`) have **disjoint git histories** (`git merge-base` is empty; see `docs/REPO_TOPOLOGY.md`). A normal merge/rebase across them is the wrong tool.

Best practice for this shape (git docs):
- `git format-patch` produces portable, reviewable patches that apply with `git am`; it records base-tree/prerequisite info and is the standard "send a change across repos" mechanism. Merge commits are intentionally omitted (a patch cannot represent a merge).  
  Source: https://git-scm.com/docs/git-format-patch
- Cherry-pick works at commit level and can be applied across repos (add remote/fetch/cherry-pick), but it still assumes compatible history/context; for a small, self-contained surface the auditable move is "apply the verified files, run the gates" rather than forcing history tricks.  
  Sources: https://git-scm.com/docs/git-cherry-pick , https://git-scm.com/docs/gitworkflows
- The fork-workflow rule of thumb: keep the change set small, reviewable, and verifiable; branch from the target mainline when contributing upstream.

**Therefore:** N1 does not push to `origin`. N1 publishes a verified bundle. N0 applies it to official.

---

## 2. What N1 did (N1 territory — done)

- Branch: `node1/wad-forge` (tracks `internal/node1/wad-forge`, N1 private).
- Gates at time of promotion (N1): `make lint` clean; `make test` **528 passed**; `make docs` 254 links; `make sync-check` **0 failures** (20/20 pinned artifacts, repo==exchange==manifest). Exchange-specific: server 47 + client 20 + sync_state publish 6 = **73 Exchange tests** (528 total suite).
- Parity proven both directions over tailnet:
  - N1→N0 `:8019` reachable (200). N0 pulled from N1, verified sha256 on read, 330/330 PASS on N0 (`exchange_install.sh --check --with-writes`).
  - N1 checked N0: `./scripts/exchange_install.sh --check --url https://n0.tail51f14a.ts.net:8019 --node-name n0` → **PASS** (7/7, 242/242, 0 unlisted, writable, 401 on no-token, ledger 404).
  - N0 `/mcp` 200 without Host spoof (421 fixed). `comms-check` GREEN 3/3 from N1.

**Milestone tag (internal only, namespaced):** `n1/exchange-v3-20261205` on `internal` (NOT on `origin`, NOT an official engine release tag).

---

## 3. The bundle (files to land in official)

Self-contained surface. Apply these as a single reviewed commit on an `origin` branch:

| file | role |
|---|---|
| `scripts/omega_exchange_server.py` | Exchange v3 origin (I1–I6, ledger-gated manifest, verify-on-read, O(1) healthz, default-deny writes) |
| `scripts/exchange_client.py` | stdlib pull/push/verify/status; refuses unverified bytes |
| `scripts/exchange_install.sh` | one-command install + 7 live acceptance assertions (`--dry-run/--check/--with-writes/--url <peer>`) |
| `scripts/exchange_poll.sh` | inbound poller — **SCOPED to N0-owned prefixes** (see caveat §6.1) |
| `scripts/sync_state.py` | publish-then-pin (`--publish`) one write path; manifest pin |
| `scripts/comms_check.py` | gate (sha256-on-read + hub checks); empty-inbox = recorded PASS, unreadable = FAIL |
| `tests/test_exchange_server.py` | 47 negative-control tests (I1–I6 + route wiring) |
| `tests/test_exchange_client.py` | 20 tests (client refuses unverified bytes) |
| `tests/test_sync_state_publish.py` | 6 tests (publish idempotent, fail-leaves-pin) |
| `tests/test_comms_check.py` | gate regression tests (incl. empty-inbox false-pass) |
| `docs/operations/EXCHANGE_V3.md` | the contract (invariants + endpoints + failure modes) |
| `docs/federation/N0_EXCHANGE_V3_IMPLEMENTATION_GUIDE.md` | install/ops guide + 9-criterion parity checklist |
| `docs/federation/N0_EXCHANGE_V3_PROMOTION_GUIDE.md` | this document |
| `docs/research/KNOWLEDGE_GAPS_PAIN_POINTS_20261204.md` | evidence-labelled research sweep (citations) |
| `Makefile` | `exchange-publish` / `sync-check` / `comms-check` targets |
| `pyproject.toml` | optional `[exchange]` extra (anyio/starlette/uvicorn) — **not** a base dep |
| `docs/ROADMAP.md`, `docs/INDEX.md` | status/index updates (reconcile with official's ROADMAP; do not blindly overwrite) |

**Authoritative digests:** the N1 origin serves the pinned bytes and a `state-manifest.json` (sha256+size per artifact). Verify, never trust a copied body:
```bash
curl -sS https://n1.tail51f14a.ts.net:8019/manifest.json?prefix=n1-to-n0/ | python3 -m json.tool | head
python3 exchange_client.py verify https://n1.tail51f14a.ts.net:8019 n1-to-n0/omega_exchange_server.py
python3 exchange_client.py verify https://n1.tail51f14a.ts.net:8019 n1-to-n0/exchange_install.sh
```

---

## 4. What N0 does (official territory)

1. **Branch from official mainline** (not from N1). Example: `git checkout -b feat/exchange-v3 origin/<official-main>`.
2. **Apply the bundle.** Either copy the verified files in (small surface, preferred) or apply a format-patch exported from the N1 commit. Confirm every file's sha256 matches the N1 pin (`state-manifest.json` / `/verify`).
3. **Reconcile, don't overwrite:** `docs/ROADMAP.md` and `docs/INDEX.md` diverge between lineages — merge the Exchange v3 entries/status into official's versions by hand. Keep official's existing content.
4. **Run gates on official:** `make lint && make test && make docs` (and `make sync-check` / the exchange install `--check` as applicable in that tree). The 47/20/6 Exchange tests must pass.
5. **Parity proof (both directions, recorded):** N0 `--check --url https://n1...` PASS and N1 `--check --url https://n0...` PASS (already evidenced 2026-12-05; re-run at merge time and paste output into the PR/commit note).
6. **Commit on official** with a clear message referencing the N1 milestone tag/commit and the pin. Open PR / merge per official process.
7. **Tag on official (N0 decides).** See §5.

Do **not**: merge `node1/wad-forge` into `origin`; push a renegade branch to `origin`; copy `gnosis/well/*` or `SESSION-STATE.md` from N1 into official as authoritative state (those are node-local).

---

## 5. Version / tag recommendation

- Current official tags: `v1.6.0a0`…`v1.6.0a10` (alpha pre-releases). Package version `omega-wad-tools` is `3.0.0` (separate from engine tag).
- **Recommendation:** land as the next official alpha pre-release, e.g. **`v1.6.0a11`** (or N0's next `aN`), on `origin` after gates+parity. Do not reuse/move an existing tag.
- **Alpha vs beta:** SemVer pre-release precedence is `alpha < beta < rc < (final)` (semver.org §9/#11). `beta` signals feature-complete/stabilising; `rc` signals "this could be the one" (semver.org; interrupt.memfault.com; semantic-release pre-release workflow). Exchange v3 is proven in a 2-node pair but is a new transport surface — **alpha is the honest label** until N0 declares beta criteria met. Promote `alpha → beta → rc` by tagging, never by rebuilding/renaming an already-published tag.
- Tag hygiene (devtoolhub / semver / GitHub releases practice): annotated tag; tag the tested commit on the mainline; don't move/delete published tags; mark pre-releases as pre-release (not "latest"); `--follow-tags` not `--tags`.

N1's `n1/exchange-v3-20261205` tag is a **fork milestone only** (internal). It is not an engine release.

---

## 6. Caveats (learned the hard way — load-bearing)

1. **Poller scope (the revert bug).** A poller that pulls "everything in the manifest" will overwrite your own outbound channel with the peer's stale copy. N1 proved this: `exchange_poll.sh` re-downloaded N0's old 17214 B installer over N1's new 18238 B bytes because the sha differed, while the pin stayed new — manifest/file divergence. **Fix:** pull inbound-owned prefixes only (allowlist). N0 must apply the same rule to any N0-side poller/sync (never pull `n0-to-n1/*` over N0's own outbound).
2. **Manifest is ledger-gated (I1/I3).** A file on disk with no publish record is invisible to the manifest and `409 unlisted` on GET. "Byte-verifiable but never published" is not a published artifact.
3. **Verify on read, against the ledger (not a disk-rebuilt manifest).** A manifest rebuilt from the bytes it judges always agrees with them. `/verify` compares disk to the append-only publish ledger.
4. **No shared root/ledger between two writers.** Two nodes publishing to one root races on the ledger. Safe model now: one origin per node owning its outbound; peer pulls. (N0 origin is writable for authenticated push — but treat writes as a single logical writer per channel; the ledger is append-only, not conflict-free.)
5. **Token hygiene.** Never put write tokens in handoff/chat bodies. Token lives in `<root>/.exchange/exchange.env` (0600); pass via `--token-file`/env, never argv. Rotation invalidates old token (confirmed 401).
6. **`curl -o` is not a verifier.** A 48-byte Tailscale TLS-terminator body is written to disk like a success. Always https + tailnet DNS name + sha256 verify before accepting bytes (`exchange_client.py` enforces this).
7. **Host-header spoof is dead debt.** N0 fixed `/mcp` 421 (Origin validation, not Host allowlist). Remove `OMEGA_HUB_HOST_HEADER` reliance; keep only as compat fallback until deleted.
8. **Naming.** Use `makali` / `lilith` (no `-n0`/`-n1` suffix) consistently in handoffs; a mismatched target made a real packet invisible to the inbox filter.

---

## 7. Evidence (re-run at merge time)

```bash
# on N1
make lint && make test && make docs
make sync-check
./scripts/exchange_install.sh --check --url https://n0.tail51f14a.ts.net:8019 --node-name n0

# on N0
./scripts/exchange_install.sh --check --url https://n1.tail51f14a.ts.net:8019 --node-name n1
python3 exchange_client.py pull https://n1.tail51f14a.ts.net:8019 ~/exchange --prefix n1-to-n0/
```

Acceptance = 7/7 PASS on both sides, `sync-check` 0 failures, Exchange tests green, and `/verify` `match` for the promoted files.

---

*Prepared by Lilith (N1). The artifact is verified; the promotion decision is N0/official.*
