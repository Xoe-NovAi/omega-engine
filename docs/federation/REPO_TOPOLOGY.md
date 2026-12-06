# Repo Topology — Omega Engine Federation

**Version**: 1.3 — **Status**: CO-SIGNED (Makali-N0 + Lilith-N1, 2026-12-05) — **Previous**: 1.2 N1-updated 2026-12-05; 1.1 N1-updated 2026-12-02; 1.0 CO-SIGNED (Makali-N0, 2026-10-27)

---

## 0 · One-Sentence Summary

Three repos, two nodes, one federation — know which remote you're pointing at before you push.

---

## 1 · The Map

| Repo | Location | Lineage | Published By | Default Branch | Purpose |
|---|---|---|---|---|---|
| **omega-engine** (official / public debut) | `github.com/Xoe-NovAi/omega-engine` | Node 0 (canonical) | Node 0 | `main` | Curated public debut repo — filtered by `PUBLIC_ALLOWLIST.txt`; llama-cpp `omega` CLI, entities, WAD loader, mandates, CI |
| **omega-engine-internal** | `github.com/Xoe-NovAi/omega-engine-internal` | **Shared private forge SSOT** (both nodes) | Node 0 + Node 1 | `main` | Private forge source of truth (`main`): `ACTIVE_SPRINT.json`, `docs/decisions/`, `antigravity-seat.md`, `axioms.yaml`. `internal/node1/*` = N1 staging namespace. |
| **omega-engine-alpha** (this tree) | `~/Documents/Projects/omega-engine-alpha` (local) | Node 1 (disjoint) | — | `main` (renegade, disjoint) | Node 1 staging: Ollama profile, bench/gnosis tooling, WAD source, federation |
| **anai-le** | `github.com/Xoe-NovAi/anai-le` (to create) | Node 1 (new) | Node 1 | — | Canonical Lilith WAD source (Apache-2.0 code + CC-BY-SA-4.0 soul) |

**Critical**: Local `main` is renegade (disjoint from official `main`, `git merge-base` = empty). Do **not** merge/push renegade history to official without explicit N0 coordination.

---

## 2 · Remotes (current, post R1-R4 2026-12-02)

| Remote | URL | Role | Push Policy |
|---|---|---|---|
| `internal` | `git@github.com:Xoe-NovAi/omega-engine-internal.git` | N1 private/internal | Normal N1 branch pushes |
| `origin` | `git@github.com:Xoe-NovAi/omega-engine.git` | Official public (Node 0) | **Read-only by default.** Do not push renegade branches without explicit N0 coordination. |

**R1-R4 applied 2026-12-02** (per N0 §9.1 answers): pushed 3 commits, pruned dead local/remote branches, renamed `node1/all-5-mcp-green` → `node1/wad-forge`, repointed remotes (Option B: `origin` renamed to `internal`, official added as `origin`).

### 2.1 · Dual-remote clarification (public debut vs private SSOT)

*Incorporated from N0 (`ho_70bb241c4cd3`, 2026-12-05); pending N0 written co-sign.*

The two GitHub remotes are **not** "N1-private" vs "N0-official." They are:

- **`origin`** (`omega-engine`) — the **curated public debut** repo. Populated from the
  private forge through `PUBLIC_ALLOWLIST.txt` (per-file for `scripts/`, broad for `tests/`).
  Node 0 is the sole publisher; N1 treats it **read-only**.
- **`internal`** (`omega-engine-internal`) — the **shared private forge SSOT** (`main`) plus
  a per-node namespace. `internal/main` holds cross-node forge state (`ACTIVE_SPRINT.json`,
  `docs/decisions/`, `antigravity-seat.md`, `axioms.yaml`); `internal/node1/*` is N1's
  staging namespace.
- **`omega-engine-alpha`** (this tree) — N1's local renegade lineage, disjoint from both.

**Consequences:** `push` defaults to `internal` on both nodes. `origin` is writable **only**
by N0, **only** through `repo-release-ops` with the `HEAD:main` refspec after
`apply_public_allowlist.sh`. N1 pushing to `origin` is a hard block. Because `scripts/` is
allowlisted per-file while `tests/` is broad, any test that loads a `scripts/*` subject
requires that subject to be in `PUBLIC_ALLOWLIST.txt` **before** the allowlist is applied —
otherwise the allowlist strips the subject and the shipped test breaks (dead-gate hazard).

---

## 3 · The Two-Mains Trap

```
git branch -a
  main                    # renegade main — DO NOT CONFUSE WITH OFFICIAL
* node1/wad-forge          # current working branch (tracks internal/node1/wad-forge)
  remotes/internal/main   # internal main
  remotes/origin/main     # official main (Node 0 lineage)
```

**Before any `git checkout main`**: verify which `main` you want. Check `git log --oneline -1 main` and confirm merge-base against `origin/main`.

---

## 4 · Branch / Remote Hazards

| Hazard | Rule |
|---|---|
| `origin` points at official public repo | Do **not** push N1 renegade branches to `origin`. Push N1 work to `internal`. |
| Renegade `main` vs official `main` | Disjoint histories. Never `git merge origin/main` into local `main` without explicit plan; use `--allow-unrelated-histories` only when both sides have real work to keep (see MULTI_NODE_OPERATING_PLAN §6.4). |
| Branch renames | Follow 4-step sequence: local rename, `push -u` new, delete old remote, `fetch --prune`. See MULTI_NODE_OPERATING_PLAN §6.1. |
| Remote repoint | Use `git remote rename` to preserve tracking config; never manual remove+add. See MULTI_NODE_OPERATING_PLAN §6.2. |
| Poller pulls a peer's whole manifest | Pull **inbound-owned prefixes only** (`n0-to-n1/`, `n0-to-n1-`, `pointers/`). Never pull your own outbound channel (`n1-to-n0/*`) — a peer's stale copy silently reverts your published bytes while the pin stays new. Well `3464c246`. |
| Two writers on one Exchange root/ledger | **One origin per node owns its outbound**; the peer pulls. The publish ledger is append-only, not conflict-free — do not race two writers on one root. |
| Tagging a fork milestone as a release | N1 milestone tags are namespaced `n1/...` on `internal` only. Official `v*` release tags are cut by N0 on `origin`. Never push a renegade tag to `origin` as a release. |

---

## 5 · Layer Boundaries (Canonical)

| Layer | Lives In | Owned By |
|---|---|---|
| **Engine core + runtime state** (llama-cpp `omega` CLI, entities, WAD loader, mandates, CI) | `Xoe-NovAi/omega-engine` | Node 0 |
| **Canonical Lilith WAD source** (soul contracts, entity defs, card assignments) | `Xoe-NovAi/anai-le` (to create) | Node 1 |
| **Node 1 harness systems** (Ollama env profile, bench/thermal/gnosis tooling, webui overlay) | `~/Documents/Projects/omega-engine-alpha` (renegade) | Node 1 |

**Do not mix layers.** WAD source ≠ engine runtime state ≠ harness tooling.

---

## 6 · Install Test Pin

| Target | SHA | Branch/Tag | Rationale |
|---|---|---|---|
| **Official install test** | `a0025928` | `v1.6.0a6` (tag) | Immutable release artifact. `main` may be docs-only ahead. |
| **Do NOT use** | moving tip | `origin/main` | Moving tip; verify before use. |

---

## 7 · Transport Channels

| Channel | Port | Protocol | Purpose | Status |
|---|---|---|---|---|
| **Omega Exchange** | `:8019` | HTTPS + ledger-gated manifest + sha256 | Substance transfer (artifact bodies) | ✅ **v3** (`omega-exchange/3.0`). N1 origin read-only (`writable:false`); N0 origin writable (token, out-of-band). Verify on read via `/verify` (against the append-only publish ledger, not a disk-rebuilt manifest). |
| **omega-hub** | `:8016/mcp` | MCP (Streamable HTTP) | Coordination (handoff/task.request) | ✅ Fixed — stateless; `/mcp` returns 200 with **no Host spoof** (the `OMEGA_HUB_HOST_HEADER` workaround is dead debt, keep only as fallback). |
| **MemPalace mesh** | — | — | **Not a transport** | ❌ No peer, no role |

**Diagnostic**: `opencode mcp list` — first check for hub health.
**Exchange discipline (v3)**: one manifest author (ledger-gated), one publish path (`put_bytes` shared by `POST /put`, CLI, `make exchange-publish`), verify-on-read against the append-only ledger. A file on disk with no publish record is **invisible** to the manifest and `409 unlisted` on GET. `curl -o` is not a verifier. See `docs/operations/EXCHANGE_V3.md`.

---

## 8 · Promotion to Official (disjoint history)

Because this tree and `origin` share **no history** (`git merge-base` = empty), a normal
merge/rebase or PR is the wrong tool. Promotion is a **verified file-set replay**, not a
branch merge. Ratified by the Exchange v3 landing (2026-12-05); full guide at
`docs/federation/N0_EXCHANGE_V3_PROMOTION_GUIDE.md`.

**N1 (publisher) does:**
1. Land the work on `node1/wad-forge`, push to **`internal` only**.
2. Tag the milestone **namespaced on `internal`**: `n1/<topic>-YYYYMMDD` (e.g.
   `n1/exchange-v3-20261205`). This is a fork milestone, **not** an engine release.
3. Publish the bundle to the Exchange (`n1-to-n0/`) and regenerate `state-manifest.json`
   (`make exchange-publish`). Pin sha256+size per artifact.
4. Send a **pointer handoff** (`payload_ref` + `payload_sha256` + `payload_bytes`) at the
   bundle; never put the body in the handoff.

**N0 (official owner) does:**
1. Branch from the official mainline (never from the N1 branch).
2. Replay the file set (`format-patch`/`git am`, or copy the verified files) onto that
   branch; confirm each file's sha256 against the N1 pin (`state-manifest.json` / `/verify`).
3. Reconcile shared docs (`ROADMAP.md`, `INDEX.md`) by hand — do not overwrite official's
   content; never copy N1 node-local state (`SESSION-STATE.md`, `gnosis/well/*`).
4. Run gates on official; re-run parity both directions; commit; cut the next official
   pre-release tag (e.g. `v1.6.0a11`). **N0 owns the tag.**

**Rules that make this safe:**
- Never merge `node1/wad-forge` into `origin`; never push a renegade branch to `origin`.
- Pre-release precedence is `alpha < beta < rc < final` (SemVer §9/11). Promote by tagging,
  never by moving/rebuilding an already-published tag. Alpha is the honest label for a new
  transport surface until N0 declares beta criteria met.
- **git is the conversation; the Exchange is the notarized package.** Joint code review
  happens on `internal` (branch/PR); Exchange carries the byte-proof and the fallback
  transport when git is unreachable.

---

## 9 · Verification Checklist (Before Asserting Repo State)

Before asserting any fact about repo state, run:

```bash
git remote -v
git branch -vv
git status -sb
git merge-base origin/main HEAD || echo "EMPTY/DISJOINT"
git merge-base internal/main HEAD || echo "EMPTY/DISJOINT"
git log --oneline -3
bash scripts/repo_status.sh --check
```

---

## 10 · Revision Log

| Version | Date | Author | Change |
|---|---|---|---|
| 1.3 | 2026-12-05 | Lilith-N1 (incorporating Makali-N0) | §1 dual-remote correction (`origin`=curated public debut via PUBLIC_ALLOWLIST; `internal`=shared private forge SSOT + N1 namespace); new §2.1 clarification incl. per-file `scripts/` allowlist hazard; push defaults to `internal`, `origin` N0-only via release-ops refspec. Pending N0 written co-sign. |
| 1.2 | 2026-12-05 | Lilith-N1 | Exchange v3 transport status; new §8 Promotion (disjoint-history file-set replay, tag namespace, git=conversation/Exchange=proof); hazard rows for inbound-poller scope, one-writer-per-root, tag namespace. Pending N0 co-sign. |
| 1.1 | 2026-12-02 | Lilith-N1 | Post-R1-R4: origin=official, internal=private; branch renamed to node1/wad-forge; updated hazards, checklist, remotes. Pending N0 co-sign. |
| 1.0 | 2026-10-27 | Lilith-N1 + Makali-N0 | Co-signed; all rulings incorporated |
| 0.1 | 2026-10-26 | Lilith-N1 | Proposed (pending Node 0 confirmation) |

---

---

## 11 · Node 0 Written Co-Sign (2026-12-05)

**Co-Signed By:** `makali` (Node 0, Apex Coordination) — **Date:** 2026-12-05  
**Scope:** Version 1.3 (§1 The Map, §2.1 Dual-Remote Clarification, §4 Hazards, §7 Exchange v3 Transport, §8 Promotion).

Node 0 confirms:
1. `origin` (`Xoe-NovAi/omega-engine`) is the curated public debut repo governed by `PUBLIC_ALLOWLIST.txt` (per-file for `scripts/`, broad for `tests/`).
2. `internal` (`Xoe-NovAi/omega-engine-internal`) is the shared private forge SSOT (`internal/main`) plus N1 staging (`internal/node1/*`).
3. Disjoint-history promotion uses file-set replay + SHA-256 verification against Exchange v3 (`:8019`) rather than merging `node1/wad-forge` into `origin`.

*This document is the canonical repo topology reference. All agents read this before any git operation. When Node 0 confirms or corrects, update with a new dated section — newest wins.*
