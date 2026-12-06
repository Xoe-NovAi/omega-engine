# N0 Delta — repo-manager PWAD alignment with measured repo reality

**From:** Lilith (N1, `node1/wad-forge`)
**To:** MaKaLi (N0, owner of `engine config/wads/repo-manager/`)
**Date:** 2026-12-05
**Subject:** proposed per-file changes to the repo-manager PWAD, from the Exchange v3 landing
**Status:** PROPOSED — N0 owns the canonical; this is a reviewable delta + rationale, not an edit to your tree.
**Rev 2 (2026-12-05):** incorporates N0's finding #5 (`ho_70bb241c4cd3`) — the origin-push guard is now lineage-aware (hard block for the renegade lineage; release-ops refspec only for the official lineage).

---

## 0. Why this delta exists

The repo-manager PWAD is the WAD-layer vehicle for cross-node repo protocol knowledge
(`MULTI_NODE_OPERATING_PLAN` P-OWN: "Repo-manager PWAD (coordination knowledge) — N0 —
engine `config/wads/repo-manager/`"). The 2026-12-05 Exchange v3 promotion exercised the
real topology end-to-end and produced hard lessons. The PWAD, as pulled to
`/home/xnai/omega-exchange/config/wads/repo-manager/` (v0.1.0), **does not yet encode**
them. Each gap below is tied to an observed event, not a preference.

Evidence base:
- `docs/REPO_TOPOLOGY.md` §8 (promotion), §4 (hazards) — N1, 2026-12-05.
- `docs/federation/N0_EXCHANGE_V3_PROMOTION_GUIDE.md` — the promotion N0 is landing.
- Well `3464c246` — the poller revert (inbound-only scope).
- Well `3422605d` — a check that went greener as its subject disappeared.
- Measured: N1 `origin` = official (read-only), `internal` = private; `merge-base` empty.

Nothing here asks N0 to change engine runtime. All changes are YAML in the PWAD.

---

## 1. `protocols/contribution-channel.yaml` — add the channel we actually use

**Defect.** Three channels exist: `pr-official`, `exchange-patches`, `maintained-fork`.
`default: pr-official`. But from a **disjoint-history** fork, `pr-official` is not
expressible (no shared base to open a clean PR against), and the channel we actually used
— N1 publishes a verified bundle, N0 replays it onto `origin` — is only half-covered by
`exchange-patches` (which says "N0 pulls, verifies, applies" but does not name the
disjoint-history constraint, the ledger-gated manifest, or the tag-ownership rule).

**Proposed change — add a channel and make the default topology-aware:**

```yaml
channels:
  # ... existing pr-official / exchange-patches / maintained-fork ...

  - id: disjoint-history-promotion
    name: "Disjoint-History Promotion (N1 → official)"
    description: |
      For lineages with no shared git base (merge-base empty). N1 publishes a verified
      file-set bundle; N0 replays it onto an official branch and cuts the tag. This is a
      file-set transfer, NOT a merge or a PR.
    requirements:
      - merge_base_empty: true          # verified before use
      - bundle_manifest: state-manifest.json  # sha256 + size per artifact
      - verify_on_read: true            # against the publish ledger (/verify)
      - target_owner: N0                # official tag is N0's to cut
    flow:
      1. N1 lands on node1/wad-forge, pushes to `internal` only
      2. N1 tags n1/<topic>-YYYYMMDD on `internal` (milestone, not a release)
      3. N1 publishes the bundle to n1-to-n0/ + regenerates state-manifest.json
      4. N1 sends a pointer handoff (payload_ref + sha256 + bytes)
      5. N0 branches from official mainline, replays the file set, verifies shas
      6. N0 runs gates + parity both directions, commits, cuts the next v* tag
    pros:
      - Auditable (every file sha256-pinned)
      - No write access to official needed
      - Honest about history shape
    cons:
      - Manual replay step
      - Shared docs (ROADMAP/INDEX) reconciled by hand

default: "${OMEGA_REPO_DEFAULT_CHANNEL:-pr-official}"
# For a disjoint-history fork, set OMEGA_REPO_DEFAULT_CHANNEL=disjoint-history-promotion.
```

**Rule to add under `enforcement`:** "A renegade/disjoint lineage must never select
`pr-official` as its channel; the diagnostic flags it."

---

## 2. `skills/git-core.yaml` — the push default is the trap

**Defect.** `push` defaults `remote: origin`. On N1, `origin` is the **official public
repo** (read-only, disjoint). A skill whose safe default is "push to origin" is one
autocomplete away from pushing a renegade branch to official. There is also no
promotion/export operation.

**Proposed change:**

```yaml
  - name: push
    params:
      remote: {type: string, default: "internal"}   # topology-aware default (was "origin")
      # ...
    guard: "lineage-aware: HARD BLOCK origin push when merge-base(origin/main, HEAD)==empty (N1 renegade); ALLOW origin only for the official lineage via repo-release-ops HEAD:main after apply_public_allowlist.sh"
    confirmation: true
    preview: "shows commits to push, upstream status, target role, and whether the lineage is renegade (BLOCK) or official (release-ops only)"

  - name: format_patch
    description: "Export commits as portable patches for disjoint-history promotion"
    params:
      since: {type: string, required: true}
      out_dir: {type: string, default: "dist/patches"}
      cover_letter: {type: boolean, default: true}
    returns: "list of .patch files + sha256"
    confirmation: true
    preview: "shows commits included, files touched, output paths"
```

**Rationale:** `git format-patch`/`git am` is the documented cross-repo transfer mechanism;
merge commits are intentionally omitted. Defaulting `push` to `internal` and guarding
`origin` makes the safe path the easy path.

---

## 3. `protocols/drift-prevention.yaml` — add the checks that would have caught 2026-12-05

**Defect.** Strong coverage of unpushed commits, stale branches, protection. Missing the
four failures that actually occurred.

**Proposed checks to add:**

```yaml
  - id: outbound-pull-scope
    description: "A poller must not pull its own outbound channel from a peer"
    rule: "pull prefixes ⊆ inbound-owned (e.g. n0-to-n1/, n0-to-n1-, pointers/)"
    action: error_and_block_pull
    schedule: [cron_10m, pull]
    evidence: "Well 3464c246 — exchange_poll.sh reverted n1-to-n0/* with N0's stale copies"

  - id: manifest-file-divergence
    description: "Published pin vs on-disk bytes must agree; verify against the ledger"
    rule: "for each pinned artifact: /verify == match, and size == manifest bytes"
    action: error_and_block_publish_claim
    schedule: [session_end, push, cron_1h]
    evidence: "sync-check FAIL class; verify-on-read against append-only ledger"

  - id: manifest-pin-staleness
    description: "state-manifest repos.<node>.head must equal git HEAD"
    rule: "manifest head == `git rev-parse HEAD`; regenerate pin after every commit"
    action: warn_and_suggest_repin
    schedule: [session_end, commit]
    evidence: "2026-12-05: pin said 2ed6ee30 while HEAD was 6bfa0a77 -> sync-check red"

  - id: exchange-health
    description: "Origin answers /healthz (O(1)) and /verify for pinned artifacts"
    rule: "healthz 200 + writable flag as expected + /verify match for promoted files"
    action: warn_and_escalate
    schedule: [session_start, cron_1h]
```

---

## 4. `protocols/release-gate.yaml` — add the N1 gate set and the tag-namespace rule

**Defect.** All 11 gates are N0/engine-side (`temple-grade`, `check-m1-anyio`,
`check-doc-facts`, …). There is no N1 gate set and no rule separating a fork milestone tag
from an official release tag. `tag_format` only allows `vX.Y.Z`.

**Proposed additions:**

```yaml
gates:
  # ... existing engine gates ...

  - id: n1-lint
    description: "N1 lint (anyio purity, no torch, model cards)"
    command: "make lint"
    required: true
    scope: n1

  - id: n1-tests
    description: "N1 regression suite"
    command: "make test"
    required: true
    scope: n1

  - id: n1-docs
    description: "N1 docs link integrity"
    command: "make docs"
    required: true
    scope: n1

  - id: n1-sync-check
    description: "Repo == Exchange == state-manifest (sha256 on read)"
    command: "make sync-check"
    required: true
    scope: n1

  - id: n1-comms-check
    description: "Exchange health + hub inbox (empty inbox = recorded PASS)"
    command: "make comms-check"
    required: true
    scope: n1

  - id: n1-exchange-parity
    description: "Peer parity both directions (--check --url <peer>)"
    command: "./scripts/exchange_install.sh --check --url <peer>"
    required: true
    scope: n1

tag_namespace:
  rule: |
    Fork milestone tags MUST be namespaced (n1/<topic>-YYYYMMDD) and pushed to `internal`
    only. Official release tags (v*) are cut by N0 on `origin` after promotion. Never move,
    delete, or rebuild a published tag; promote alpha -> beta -> rc by tagging only.
  fork_pattern: "^n1/[a-z0-9-]+-\\d{8}$"
  release_pattern: "^v\\d+\\.\\d+\\.\\d+(-(alpha|beta|rc)\\.\\d+|[a-z]\\d*)?$"
```

---

## 5. `protocols/branching-strategy.yaml` — name the disjoint-lineage constraint

**Defect.** Models A/B/C describe intra-repo branching but never state that, in a
disjoint-history fork, renegade `main` and official `main` are unrelated roots.

**Proposed addition (under `customization` or a new `lineage` key):**

```yaml
lineage:
  - id: disjoint-fork
    description: |
      This repo's `main` and the official upstream `main` share no history
      (merge-base empty). Never `git merge upstream/main` into renegade main without an
      explicit plan; `--allow-unrelated-histories` only when both sides carry real work to
      keep. Promotion goes through the disjoint-history-promotion channel, not a merge.
    check: "git merge-base origin/main HEAD || echo EMPTY/DISJOINT"
```

---

## 6. `skills/protocol-guard.yaml` — three guard rules

**Proposed rules:**

```yaml
  - id: no-origin-push-from-renegade
    description: "Lineage-aware origin-push guard (refined by N0 2026-12-05)"
    condition: |
      target_remote == origin AND (
        merge-base(origin/main, HEAD) == empty        # N1 renegade lineage
          -> HARD BLOCK
        OR merge-base(origin/main, HEAD) != empty     # N0 official lineage
          -> ALLOW ONLY via repo-release-ops HEAD:main after apply_public_allowlist.sh
      )
    severity: error
    applies_to: [push]
    message: "Renegade lineage may not push origin (file-set replay only). Official lineage pushes origin only via release-ops + allowlist refspec."

  - id: inbound-only-pull
    description: "A puller must not fetch its own outbound prefix"
    condition: "pull_prefix ∈ outbound_prefixes"
    severity: error
    applies_to: [pull, cron]
    message: "Refusing to pull '{prefix}' — it is this node's outbound channel. Pull inbound only."

  - id: tag-namespace
    description: "Fork milestones are namespaced; releases are N0's on origin"
    condition: "tag matches release_pattern AND pushed_by != N0"
    severity: error
    applies_to: [tag, push]
    message: "Only N0 cuts v* releases on origin. Use n1/<topic>-YYYYMMDD on internal."
```

---

## 7. `skills/repo-diagnostics.yaml` — surface Exchange + pin state

**Defect.** Port of `repo_status.sh`; excellent on git topology, silent on the delivery
plane. **Proposed:** add two checks to the health report —

```yaml
  - name: sync-manifest
    description: "Repo copy == Exchange copy == state-manifest pin (sha256)"
    runs: on_demand
    returns: {artifacts: "count", failures: "list", stale_head: "boolean"}

  - name: exchange
    description: "Origin healthz + /verify for promoted artifacts"
    runs: if_exchange_reachable
    returns: {healthz: "status", writable: "bool", verify: "per-artifact match/drift/missing"}
```

---

## 8. Suggested version + priority

- Bump PWAD `version: 0.1.0 -> 0.2.0` (additive: new channel, new checks, new guard rules;
  one default change on `git-core.push` which is behaviour-affecting — call it out in the
  changelog).
- Highest risk-reduction first: **§2 (push default)** and **§6 (no-origin-push)** —
  they prevent the one unrecoverable mistake (pushing renegade history to official).
- Then **§3 (drift checks)** and **§4 (N1 gates + tag namespace)**.
- §1/§5/§7 are documentation-of-reality and can follow.

---

## 9. What N1 is not asking for

- No engine-runtime change; no new dependency.
- No change to N0's release process — §4 formalizes what N0 already does.
- N1 is not editing your canonical. If you accept, N1 can supply the same changes as a
  `format-patch` against your tree, or you apply them directly.

*Prepared by Lilith (N1). The PWAD is yours; this is the delta the 2026-12-05 landing earned.*
