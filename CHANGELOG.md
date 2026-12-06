<!--

SPDX-License-Identifier: Apache-2.0
-->

# 🔱 Omega Engine — Changelog

## [v1.6.0a11] - 2026-12-05

Exchange v3 sovereign data plane, Hub Tailscale Host/CORS hardening, and
co-signed dual-remote repository topology (`v1.3`).

### Added
- **Exchange v3 (`:8019`)** — ledger-gated origin server (`scripts/omega_exchange_server.py`),
  SHA256-verified client (`scripts/exchange_client.py`), installer with Tailscale JSON
  auto-detection & peer parity (`scripts/exchange_install.sh`), `comms_check.py`,
  `sync_state.py`, and optional `[exchange]` extra in `pyproject.toml`.
- **Exchange v3 test suite (93 tests)** — `test_exchange_server.py` (47),
  `test_exchange_client.py` (20), `test_sync_state_publish.py` (6), `test_comms_check.py` (20).
- **Federation & Governance Docs** — `docs/operations/EXCHANGE_V3.md`,
  `docs/federation/N0_EXCHANGE_V3_PROMOTION_GUIDE.md`,
  `docs/federation/N0_EXCHANGE_V3_IMPLEMENTATION_GUIDE.md`,
  co-signed `docs/federation/REPO_TOPOLOGY.md` v1.3, `.opencode/rules/antigravity-seat.md`.

### Fixed
- **Hub Tailscale Host/CORS validation** — allowlisted tailnet DNS in `server.py` / `middleware.py` (421 fix).
- **Security hardening** — P0-1 path traversal blocked (404), P0-2 write protection (403),
  P0-3 legacy `hub_tools/exchange.py` neutralized, P2-2 fail-closed GET (409).
- **Temple-Grade gates** — D-628 `axioms.yaml` skip guard in `test_axiom_registry.py`,
  removed unused `import asyncio` in `scripts/wad_hot_reload.py`, refreshed M23 baseline.

## [v1.6.0a10] - 2026-11-23

Release-pipeline repair, continued. `v1.6.0a9` reached temple-grade but the
curated cut left a WAD dual-tree mismatch (24 packaged vs 54 config files) and
the wheel gate forbade the private `arcana_novai` showcase WAD. This release
cuts that WAD from both trees and keeps only the `_omega_default` IWAD.

### Fixed
- **WAD parity** — `config/wads/` and `src/omega/config_data/wads/` both carry
  only `_omega_default` (24 files); lint dual-tree drift gate passes.
- **Wheel gate** — `arcana_novai` no longer appears anywhere in the wheel.
- **`v1.6.0a8`/`v1.6.0a9` superseded** — both tags were pushed but neither
  produced a GitHub Release; per D1 the tags are not moved.

## [v1.6.0a9] - 2026-11-23

> **SUPERSEDED by v1.6.0a10** — temple-grade failed on WAD dual-tree drift.



Release-pipeline repair. The curated public cut omitted seven CI-required scripts
invoked by `release.yml` and the public `Makefile`, so the tag-push release
workflow failed before `gh release create` — no GitHub Release or wheel assets
were published for `v1.6.0a7` or `v1.6.0a8`. This release restores the cut↔CI
contract and makes the gate fail closed.

### Fixed
- **Cut↔CI contract** — allowlisted the 7 release-critical scripts in both
  `PUBLIC_ALLOWLIST.txt` and `docs/strategy/PUBLIC_ALLOWLIST.txt`.
- **Fail-closed pre-flight** — `release.yml` now aborts when any workflow or
  Makefile recipe references a script absent from the curated cut.
- **`v1.6.0a8` superseded** — that tag was pushed but never produced a GitHub
  Release; per release-hardening decision D1 the tag is not moved, and this new
  patch version carries the repaired pipeline.

## [v1.6.0a8] - 2026-11-23

> **SUPERSEDED by v1.6.0a9** — the tag was pushed but no GitHub Release or wheel
> assets were created (the curated cut omitted CI-required scripts).

Headroom context-compression release. Executes the 4-phase Headroom Enhancement
Plan: correct tokenizer/context-window handling, real compression metrics,
token-budget gating, entity compression profiles, air-gap enforcement and a
bounded local CCR store.

### Added
- **Headroom v2 middleware** — neutral estimator model resolution for the
  `opencode/big-pickle` sentinel (no HuggingFace download, no PyTorch), real
  `CompressResult` metrics, 70% token-budget gate, entity profiles and aggregate
  stats. `HEADROOM_OFFLINE=1` enforced via `os.environ.setdefault` +
  `headroom.offline.apply_offline_env()`.
- **Local CCR store** — bounded, TTL'd `hash → original` cache scoped by
  `entity:session` (`headroom.retrieve()` does not exist in v0.45.0).
- **Configs** — `config/headroom.yaml`, `config/headroom_profiles.yaml`.
- **Tests** — 11 unit + 2 real end-to-end tests (3049 → 345 tokens, lossless).

### Changed
- `ContextBuilder`/`Oracle` now pass entity `context_window` as headroom
  `model_limit` (was the 200K library default).

## [v1.6.0a7] - 2026-11-23

Code review and WAD system hardening release. Comprehensive 13-point review
resolved all test failures, synced dual-tree WAD drift, fixed M23 soft-failure
ratchet violations, and restored missing historical artifacts.

### Fixed
- **Dual-Tree WAD Drift** — `config/wads/` and `src/omega/config_data/wads/` now byte-identical.
- **M23 Soft-Failure Ratchet** — Added logging to 4 try-except-pass blocks in `wad_loader.py`.
- **WAD Content** — Added `axioms.yaml` and `world/` to `arcana_novai` WAD.
- **Default IWAD** — Removed `sophia` entity (belongs to Arcana-NovAi WAD).
- **Hardcoded Model** — `arcana_novai` entity model changed to `opencode/big-pickle`.
- **Test Staleness** — Updated date-dependent tests to use current dates.

### Added
- **`make docs` target** — Alias for `doc-llm-validate`.
- **Restored Artifacts** — `ENTITY_CANONICALIZATION_20261005.json`, `TASK_REGISTRY.json`, `EXPERT_SESSION_REGISTRY.md`, `makali/soul.yaml`.

### Changed
- **Tracking** — Updated test references from deprecated `AGENT_RUNBOOK.md` to current `AGENTS.md`.

## [v1.6.0a6] - 2026-10-17

Second post-cut release of the allowlist debut. Adds the Sovereign Ark corpus
embedding library, updates the default local model and canonical embedding
dimensions, overhauls the README with grounded hardware reality, and hardens
release engineering.

### Added
- **Sovereign Ark Corpus Embedding Library (`src/omega/corpus/`)** — 6-module
  knowledge preservation library implementing chunking, vector embedding, SQLite
  vec0 native 1024-dimension vector storage, FTS5 lexical indexing, and Reciprocal
  Rank Fusion (RRF) hybrid search. Includes `scripts/corpus_index.py` CLI with
  systemd cgroup v2 resource pinning (`AllowedCPUs`, `MemoryMax=4G`) and comprehensive
  contract tests (`tests/test_corpus.py`, 23 tests, 100% AnyIO compliant).
- **Public Allowlist Expansion** — Added corpus library modules, tests, CLI script,
  and documentation (`docs/corpus/CORPUS_INDEX.md`) to `PUBLIC_ALLOWLIST.txt`.

### Fixed
- **Default Local Model SSOT Convergence** — Aligned `docs/FACTS.yaml` and
  `scripts/check_doc_facts.py` to `LFM2.5-2.6B-Q4_K_M` (matching `providers.yaml` v2.0.0
  and `scripts/install.sh`).
- **Canonical 1024-Dim Vector Enforcement (D-1024-DIM-NATIVE-20260926)** — Purged stale
  768-dim claims from fleet operational configs, semantic router arithmetic comments,
  and entity briefings; verified native 1024-dim schema in sqlite-vec tables.
- **FTS5 Lexical Search** — Replaced naive term ANDing with injection-safe quoted OR
  query compilation to ensure keyword search matches reliably in hybrid retrieval.
- **llama.cpp Thread Affinity** — Configured `n_threads_batch` explicitly and pinned
  physical cores via cgroup cpuset to avoid SMT hyperthread sibling contention.

### Changed
- **README Overhaul** — Cleaned launch surface introduction, added honest hardware
  specifications, clarified MCP transport matrix (Streamable HTTP vs SSE), and
  elevated the Sovereign Ark knowledge preservation horizon.

## [v1.6.0a5] - 2026-10-16

Post-cut release of the allowlist debut. 61 commits since `v1.6.0a0` (`355cbf1a`),
comprising post-tag defect fixes, public-tree hardening, and the distribution-name
finalization. `v1.6.0a0` remains immutable at `355cbf1a` for audit.

### Fixed
- **tty_agent M1 conversion (D-630)** — `src/omega/agents/tty_agent.py` converted from raw
  `asyncio` to AnyIO. The M1 exemption (`[M1 EXEMPTION — DOCUMENTED 2026-08-28]`) is
  **rescinded as based on an inaccurate rationale**: `anyio.open_signal_receiver()` on the
  asyncio backend calls `loop.add_signal_handler()` directly, so the signal mechanism is
  identical. The M1 glob carve-out is deleted from `Makefile:check-m1-anyio`, which now scans
  `src/omega/` uniformly. See `docs/decisions/ADR-008-tty-agent-m1-conversion.md`.
- **`VT_SETMODE` / `VT_GETMODE` ABI** — `VTManager` packed `struct.pack("h", mode)` (2 bytes)
  where the kernel's `struct vt_mode` is 8 bytes, so `vt_ioctl.c` copied the full struct from a
  short buffer and populated `relsig`/`acqsig` from uninitialized adjacent memory. Now marshals
  the full 8-byte layout. VT switch handshake remains incomplete (documented defect).
- **Shutdown semantics** — unshielded `finally: await agent.shutdown()` replaced by
  `CancelScope(shield=True)`, so a late cancellation cannot exit with the VT still in
  `VT_PROCESS` mode owned by a dead pid.
- **Wheel cold-start configs** — `config/provider_capabilities.yaml` and
  `config/embedding_strategy.yaml` now ship in `src/omega/config_data/`; `capability_matrix.py`
  converted to the `CONFIG_DIR` resolver. The published `v1.6.0a0` wheel crashed on `omega talk`.
- **Distribution naming** — the package is `the-omega-engine`; the wheel is
  `the_omega_engine-1.6.0a1-py3-none-any.whl` (a different distribution from `omega`).

### Changed
- **Release workflow** — prerelease detection now uses `packaging.version.is_prerelease` instead
  of a `*-alpha*` shell glob, which did not match canonical PEP 440 tags and published alphas as
  full stable "latest" releases.
- **G11 clean-environment verification** — smoke command changed from `omega list-entities`
  (which only instantiates `EntityRegistry` and prints a table, never loading the startup configs)
  to `omega talk`, exercising the same cold-start path as the README Quick Start.

### Added
- `tests/test_tty_agent_anyio.py` — 21 tests covering task-group shutdown, signal handling,
  shielded cleanup, the `vt_mode` ABI, and M1/M23 regression.
- `scripts/verify_artifact_clean_env.py` — env-assignment prefixes in the smoke command are now
  stripped *before* interpreter-path resolution, so a prefixed command resolves the verified venv
  binary rather than whatever `omega` is on PATH.
- `REUSE.toml` — `data/eval/*.jsonl` annotation. `data/eval/golden_v1.jsonl` (JSON Lines has no
  comment syntax, so it cannot carry an inline SPDX header) was the last file blocking
  `reuse lint`; the tree is now compliant 1041/1041.

### Fixed (release process)
- Version triple aligned to the tag. `v1.6.0a2` was tagged while `pyproject.toml`, the
  `CHANGELOG.md` heading, `docs/FACTS.yaml`, `README.md` and the announcement still read
  `1.6.0a1`, so G8/G9 failed closed on the `v1.6.0a2` release run. The tag, the manifest, and
  the docs must be bumped together — a tag alone is not a version bump.

### Notes
- Live `/dev/ttyN` execution of the converted agent is **UNVERIFIED** — no controlling terminal
  was reachable in the verifying environment. The M1 compliance claim is fully verified; the VT
  runtime claim is not.

## [v1.6.1] - 2026-09-07

### Archangel Architecture — Agent-Level Hardware Awareness

### Added
- **System Envelope Injection**: Every subagent dispatch receives a live hardware envelope with bare-metal truth (TTL=30s)
  - `src/omega/oracle/env_hardware_probe.py` — `RuntimeHardwareRegister`, `SystemEnvelopeInjector`, NUMA discovery
  - `src/omega/oracle/subagent_dispatcher.py` — Envelope injection after M33Probe validation
  - `src/omega/oracle/m33_probe.py` — Dynamic write-tool threshold (2K–8K tokens based on memory pressure, thermal, OOM risk)
- **Dynamic Hardware Adaptation Layer (DHAL)**: Phases 1-3
  - `scripts/detect_hardware_profile.py` — Hybrid topology detection (CPU, RAM, GPU, NVMe, thermal)
  - `src/omega/council/cpu_optimizer.py` — Polymorphic factory (Zen2, Raptor Lake, Generic)
  - `src/omega/council/execution_mode.py` — Execution mode selection based on RAM & channels
  - `src/omega/council/hardware_detector.py` — Hardware profile generation
  - `src/omega/council/failure_layer.py` — Failure handling with hardware awareness
  - 15/15 tests passing
- **QUICKSTART.md**: Zero-friction quick start guide

### Fixed
- **M23 Failure Integrity**: Baseline updated (336 → 335), gate now passing
- **Test suite**: Provider config `api_keys`, embedding dimension contract, m34_atomic, minimax model card — all fixed
- **omega-hub MCP**: Library modules restored (15 modules + 5 tests), hub serving v1.28.1

### Changed
- **Archangel v1.6.1**: CHANGELOG theater claim removed, NUMA cargo-cult excised (hardcoded 0 with UMA comment), backend string corrected to AVX2/FMA3, `process_rss_mb` added via psutil

---

## [v1.6.0] - 2026-09-02

### 🎉 Public Debut Release

This is the first public release of the Omega Engine under Apache 2.0.

### Added
- **Public Debut**: First publicly distributable release
- **14-Agent Fleet**: Canonical agent orchestration layer (Kali, Ma'at, Lilith, MaKaLi, Doom Guy, Roc, Researcher, Jem, Carmack, Verity, Grokster, Node, Scribe, Build, Iris)
- **Native GGUF Inference**: Direct llama.cpp integration, no daemon required
- **SQLite-vec Memory**: Vector embeddings for semantic search
- **Sovereign WAD Protocol**: Doom-inspired data lump system
- **Hivemind P2P Coordination**: Agent-to-agent communication
- **Document Reader**: Pluggable readers for DOCX, PDF, ODT, RTF, HTML, MD, TXT, JSON, YAML
- **One-Click Installer**: `scripts/install.sh` for Linux, macOS, Windows
- **PUBLIC_ALLOWLIST.txt**: Sovereign boundary between public and forge
- **apply_public_allowlist.sh**: Automated allowlist enforcement (v5)
- **SECURITY.md**: Vulnerability disclosure policy
- **CODE_OF_CONDUCT.md**: Contributor Covenant v2.1
- **ROADMAP.md**: Public roadmap for v1.7-v3.0
- **ARCHITECTURE.md**: High-level system architecture
- **FAQ.md**: Frequently asked questions
- **Issue Templates**: Bug report and feature request templates
- **PR Template**: Standardized pull request checklist
- **Allowlist CI**: GitHub Actions gate on `release/debut` branch

### Changed
- **License**: Now Apache 2.0 (was internal)
- **README**: Expanded with badges, quickstart, optional extras
- **CONTRIBUTING.md**: Expanded to 365 lines with detailed guidelines
- **.gitignore**: Strengthened to exclude forge paths from public tree
- **CI/CD**: 8 GitHub Actions workflows (test, ci, allowlist, sote, dashboard, reuse, secret-scan, dependabot)

### Security
- **M23 Pre-Cut Secret Scan**: gitleaks audit before any public release
- **REUSE v3.3 Compliance**: SPDX headers on all files
- **Dependabot**: Weekly version + security updates
- **Mandate Compliance**: 27 mandates (M1-M37) enforced via Makefile gates

### Known Issues
- **Test Suite**: Unit tier passing; integration tier may have pre-existing failures
- **CI**: `omega-hub` health check may fail on fresh clones — see `make check-hub-health`
- **Heritage Registry**: Third-party repos excluded from public tree (forge-only)
- **M13**: Temple-Grade timeout (pre-existing, not blocking)
- **M16**: 1 hardcoded path (pre-existing)
- **M27**: Stale in_progress task (pre-existing)

### Migration from v1.5.x
- No breaking changes for existing forge users
- Public tree is a strict subset of the forge tree
- Use `scripts/apply_public_allowlist.sh --confirm` to maintain the boundary

---

## [v1.5.0] - 2026-07-18
### Added
- **Third-Party Repository Registry**: 18/19 repos cloned to `third-party/` — P0 (4/4), P1 (5/5), P2 (6/6) complete. P3 partial (1/4).
- **Heritage Tags Added**: 10 new `[heritage:]` tags for sqlite-vec, ggml, qdrant, mempalace, xai-grok-build, letta (see CREDITS_CANONICAL.md §1.2).
- **Grok Build Consolidated**: Moved from `third_party/` to `third-party/grok-build/` (85-crate Rust workspace).
- **Mining Report**: `data/entities/roc_racoon/workspace/mining_reports/THIRD_PARTY_REPOSITORY_REGISTRY.md` with key files, hardware constraints, and fleet usage patterns.
- **SOVEREIGN_LEGACY_MAP.md**: Added §11 with full registry integration and heritage vetting pipeline.

### Changed
- **CREDITS_CANONICAL.md**: v1.5.0 — 14 Conscious Adoptions (was 4). 10 new heritage mappings added.
- **CREDITS.md**: Compact registry expanded to 12 entries.
- **OMEGA_ENGINE.md**: Added Third-Party Registry metric to Current State table.

### Security
- **Local-First Compliance**: All P0 runtime dependencies now have local source access for debugging and heritage vetting (M7, M14).
### Added
- **Sovereign WAD Protocol (SWP) — Strike 11**: `src/omega/wad/protocol.py` — `ILump`, `LumpEnvelope`, `LumpRegistry`, `SovereignBus`, Topological WAD Loader. The "Doom-ification" of the Engine (MaKaLi Council + Heritage Council ratified).
- **Universal Document Reader**: `src/omega/doc_reader/` — Reads .docx, .pdf, .odt, .rtf, .html, .md, .txt, .json, .yaml with metadata extraction. Published as `omega-doc-reader` v1.0.0 on PyPI.
- **Sovereign Sieve (Standalone)**: `packages/omega-sieve/` — T1→T2→T3 tiered web research (Trafilatura → Surgical → Crawl4AI). Published as `omega-sieve` v0.1.0 on PyPI.
- **Heritage Vetting Pipeline**: `scripts/heritage_vet.py` — 4-gate pipeline (Discovery → Vetting → Decision → Implementation) with vet record IDs (`vet-XXX`) replacing legacy `[id-soft: game-year]` format.
- **Test Suite**: 1315 tests passing (was 1162), 43 skipped, 3 xfailed, 0 failed.

### Fixed
- **M2 Firewall**: Sandbox workspace exception for `config/wads/omega_research/workspaces` — legitimate WAD boundary write, not leakage.
- **Datetime Deprecation**: Migrated all `datetime.utcnow()` → `datetime.now(timezone.utc)` across 15+ files (M9 Error Integrity).
- **Heritage Tags**: Updated `providers.py` lines 901/912 to `[id-soft: vet-057]` (Atomic Swap) and `[id-soft: vet-058]` (Rollback) per M14 compliance.
- **ODT Reader**: Safe attribute access for missing metadata elements (no more ValueError on empty meta).
- **RTF/HTML/MD/JSON/YAML Tests**: Fixed temp file flush/sync timing (`f.flush()` + `os.fsync()` before read).
- **Sandbox Tests**: Fixed import paths (`src.omega` → `omega`), timezone-aware datetime handling, mock coroutine awaits.
- **Somatic State Test**: Fixed duplicate AsyncMock assignment causing unawaited coroutine warning.

### Changed
- **WAD Loader**: Evolving to Sovereign WAD Protocol (SWP) — Lump-based DAG loader, MWAD deployment descriptors.
- **Heritage Format**: 122 tags mapped; migration advisory for legacy `[id-soft: game-year]` → `[id-soft: vet-XXX]`.
- **Test Count**: 1315 passed (was 1162 in v1.1.0).

### Security
- **Zero Telemetry**: Confirmed no external metrics collection (M8).
- **Local-First**: Provider fabric unchanged — native-gguf primary, cloud fallback only (M7).

## [v1.1.0] - 2026-07-11
### Added
- **AxiomRegistry (Core)**: `src/omega/oracle/axiom_registry.py` — WAD-agnostic Five-Fold foundation loader (M2/M16 compliant). Mechanism in Core, content in WAD (`config/wads/arcana_novai/axioms.yaml`).
- **CI Gate `firewall-check`**: Precise M2 Engine-Stack Firewall scanner wired into `make temple-grade`. Comment/docstring-aware, self-excluding, agent-infra-aware (Kali downgraded to warning).
- **Contract tests**: 6 AxiomRegistry contract tests (M21) + firewall_checker custom-pattern test fixed.

### Fixed
- **M2 Firewall leaks** (real, hidden by prior "✅" metrics): hardcoded `config/wads/` paths in `audience_calibrator.py`, `mandate_auditor.py`, `ingestion/scraper.py`; hardcoded Pantheon entity names in `distiller.py` (now universal mode semantics). All resolved via cvar/dynamic WAD resolution.
- **AP tokens**: normalized to `AP:` convention in `axiom_registry.py`, `firewall_checker.py`, `mandate_auditor.py` (T1 compliance).
- **T5 false-positive**: reworded `import asyncio` comment in `axiom_registry.py`.
- **omega-vetala rename**: `omega-moderation/` → `omega-vetala/` (SSOT aligned with pyproject).

### Changed
- **Jem lessons promoted**: 11 lessons (`jem-20260710-001`→`011`) moved `proposed_lessons.yaml` → `soul.yaml` (M11).
- **Tests**: 1162 passed (was 1156), 42 skipped, 3 xfailed.

> **Version reconciliation**: `pyproject.toml` is the source of truth at `1.1.0`. The `v1.4.0` (2026-07-07) entry above is a known version-drift anomaly from a divergent timeline; this `v1.1.0` tag is the canonical next release from `v1.0.0`.

## [v1.4.0] - 2026-07-07
### Fixed
- **BudgetGate**: Removed duplicate class from `observability/__init__.py` (lines 580 & 1336); canonical implementation in `src/omega/oracle/budget_gate.py` (fixes 45+ test failures)
- **Orchestrator**: Removed `omega-hub` from managed MCPs (prevents recursive spawn); now manages only `firecrawl` + `searxng`
- **SovereignSearchService**: Tier execution loop catches generic `Exception` — provider failures trigger fallback instead of crashing protocol
- **somatic_state.py**: Added missing `import os` (NameError in `purge_state`)
- **headroom.py**: Added `AttributeError` handling for optional `headroom.retrieve`
- **security.py**: `tdp_wrap` catches all `Exception` from user-defined `taint_level` callables

### Added
- **Tests**: 71 new tests for zero-coverage modules:
  - `test_spatial_resolver.py` (14) — Force-Directed Graph layout (Fruchterman-Reingold)
  - `test_subagent_dispatcher.py` (18) — HandoffPacket lifecycle, Capability Registry, dispatch prompts
  - `test_somatic_state.py` (12) — Binary LLM State Serialization (M20)
  - `test_credit_budget.py` (27) — API Credit Budget Tracker
- **Documentation**: Updated BudgetGate references in `PROVIDER_FABRIC_DEEP_DIVE.md` and `R_CLOUD_QUARANTINE.md`
- **PIVOT_LOG**: Decisions D198-D200 (Search resilience, zero-coverage test suite, worker coverage exclusion)

### Changed
- **Coverage Gate**: Exclude `src/omega/workers` from Temple-Grade T3 (workers are background processes, not core API)
- **Core Oracle Coverage**: >80% (spatial_resolver, subagent_dispatcher, somatic_state, credit_budget now covered)

## [v1.3.0] - 2026-06-05
### Added
- **Sovereign Infrastructure**: Implementation of re-entrant `ResourceGuard` using immutable `ContextVar` for safe subagent dispatch.
- **Heritage Vetting**: Integrated `scripts/heritage_vet.py` to enforce Mandate 14 (Heritage Vetting Pipeline).
- **Provider Fabric**: Added tiered active set (`_local_active` / `_cloud_active`) to `ModelGateway` for optimized provider culling.
- **Observability**: Enhanced `ForensicsManager` with signal handlers, death-markers, and deep state capture.
- **Hivemind**: Implemented cold-store hydration for `hivemind_get_awareness` and added `HandoffQueue` tools.
- **Sovereign Constants**: Registered `ZONEID_CRUCIBLE` (0x1d4a16) and `ZONEID_CRITIQUE` (0x1d4a17).

### Fixed
- **Locking**: Resolved `test_locks.py` failures by replacing mutable state with immutable `ContextVar` in `ResourceGuard`.
- **Heritage Mapping**: Updated `make heritage-map` to exclude `backends/` and refine telemetry grep to import-only patterns.
- **Sovereignty**: Fixed Podman container flags (removed `:U`, `:Z`, `:z`) to ensure `UserNS=keep-id` compliance.

### Changed
- **CI/CD**: Integrated `pytest-cov` for coverage tracking.
- **Coordination**: Established the MaKaLi Triad operational loop (Roc Design $\rightarrow$ Kali Impl $\rightarrow$ Lilith Gnosis).

## [v1.2.0] - 2026-06-04
### Added
- **MaKaLi Triad Architecture**: Formalized the synthesis of Ma'at and Lilith via Kali.
- **Dual-Inference Mandate**: Implemented `model_override` in `Oracle.summon()` to allow local-first routing with cloud fallback.
- **Sovereign-Symmetry**: Mapped identity and routing to the 10 Pillar Keepers.

### Fixed
- **MCP Paths**: Canonicalized `mcp/` references to `mcp_servers/` across the codebase.
- **Entity Registry**: Implemented Lazy Deletion with Grace Period (0.5s) per id Software heritage.

### Release-process defects found while tagging (recorded, not hidden)
- **v1.6.0a2's release run failed closed at G8/G9.** It was tagged while the version
  triple still read `1.6.0a1`. No release object was created.
- **v1.6.0a3's release run failed closed at G9 for the identical reason** — it was
  tagged with the triple aligned to `1.6.0a2`. The error was repeated one tag later
  because the tag and the manifest were bumped in separate steps. **The version triple
  must be set to the tag being created, in the same commit, before the tag is made.**
- **The Allowlist Check runs on tags** (`allowlist-check.yml:22`, `tags: ["v*.*.*"]`) and
  requires the tagged tree to satisfy `PUBLIC_ALLOWLIST.txt`. Tags created on the uncut
  `main`/`release/debut` tree fail with 186 tracked files outside the allowlist. The
  public release is the **allowlist-cut** tree produced by
  `scripts/apply_public_allowlist.sh --confirm`; the tag must point at that cut commit,
  not at the development tree.

### Release-process defect (third in sequence, all recorded)
- **v1.6.0a4's release run got through every content gate** — Temple-Grade ✓,
  G9 ✓, G8 ✓, G10 ✓ — and then died at `Create GitHub Release` with
  `no matches found for dist/*.tar.gz`. The build step ran
  `python -m build --wheel`, but the release step attaches `dist/*.whl dist/*.tar.gz`.
  A missing sdist is not a content problem, so no gate could see it; the failure
  only surfaced at the `gh release create` call, after all the verification had
  already passed. The build step now builds both artifacts.
- Also: the allowlist cut had to be preceded by enumerating seven release-gate
  scripts in `PUBLIC_ALLOWLIST.txt`. Without those entries the cut removes the
  release gates from the public tree and the workflow fails with `FileNotFoundError`.
  The allowlist and the gate inventory must move together.
