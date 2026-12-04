<!-- SPDX-FileCopyrightText: 2026 Xoe-NovAi / SPDX-License-Identifier: Apache-2.0 -->
# ⬡ OMEGA ENGINE — Headless-to-Custom-UI Transition & Platform Plan

**Date**: 2026-12-04  
**Author**: MaKaLi (Node 0) · **Approved by**: Architect  
**Status**: ACTIVE STRATEGY  

---

## Core Principle: "OpenCode CLI is Client #0, Never the Runtime"

While OpenCode CLI serves as the development and operational cockpit today, the end goal is a **custom Omega UI/TUI** built specifically for the Omega Engine and aimed at giving AI enthusiasts a sovereign, industry-leading platform for autonomous agentic processes.

Every capability built from this point forward MUST live in the **headless Omega Engine / MCP Hub**, exposed over typed JSON/SSE protocols so that OpenCode consumes them today and the custom Omega UI plugs into the exact same backend tomorrow with zero rewrite.

---

## 1. The 4-Layer Architectural Seam

```
┌─────────────────────────────────────────────────────────────┐
│  COCKPIT LAYER (Swappable)                                  │
│  Today: OpenCode CLI (TUI)   │   Tomorrow: Custom Omega UI  │
└──────────────┬───────────────┴──────────────┬───────────────┘
               │  MCP + SSE / JSON Event Bus  │
┌──────────────▼──────────────────────────────▼───────────────┐
│  CONTROL & PROTOCOL LAYER (mcp_servers/omega_hub/ + A2A)    │
│  • Control Planes (kill / escalate / approve / throttle)    │
│  • Hivemind Awareness, Handoffs, Task Registry (M34)        │
│  • Live Telemetry Event Stream (SSE / WebSocket)            │
└──────────────────────────────┬──────────────────────────────┘
                               │
┌──────────────────────────────▼──────────────────────────────┐
│  OMEGA ENGINE CORE (src/omega/ — AnyIO, Headless)           │
│  • ModelGateway + ProviderSelector (M7 local-first)         │
│  • Headroom + Hybrid Memory (FTS5 + vec0 + Spatial)         │
│  • Autonomous Execution Loop / Planner DAG                  │
└──────────────────────────────┬──────────────────────────────┘
                               │
┌──────────────────────────────▼──────────────────────────────┐
│  WAD STACKS (config/wads/ — Hot-swappable Domain Packs)     │
│  • Entities, Souls, Ethics, Lenses, Skills, Evals           │
└─────────────────────────────────────────────────────────────┘
```

---

## 2. Development Rules While Using OpenCode CLI

1. **Event-Driven Core**: Every core operation (model calls, Headroom compression, tool execution, `approve.check()`, `throttle`, subagent spawn, `L1→L3` distillation) emits structured, typed events (UFL / MetricsDB + AnyIO pub/sub SSE stream), not just terminal prose.
2. **Real Control Planes at the Engine Boundary**: Wire `approve.check()`, `throttle` spend accounting, and AnyIO cancellation tokens (`kill`) inside `ModelGateway` and tool dispatch. OpenCode resolves approvals via MCP; the custom Omega UI will render interactive `[Y]/[N]` modals over the exact same state.
3. **Memory & Session Sovereignty in Omega**: Autonomous processes must rely on Omega's `session_manager`, `recall_store`, `soul_store`, and `m34_registry` — never on OpenCode's `opencode.db`.
4. **Incremental Sidecar TUI (`fleet_status_tui.py`)**: Grow `omega status --watch` in a companion `tmux` pane alongside OpenCode to validate live data contracts (Hub health, active subagents, sovereignty ratio, pending approvals, Headroom savings, N0↔N1 Exchange queue).
5. **Standardized WAD + Skill Contract**: Keep `omega wad eval` and WAD schemas returning clean structured JSON so the future UI's WAD Studio is pure presentation.
6. **Avoid OpenCode-Coupled Debt**: Keep `.opencode/` thin (rules, prompts, MCP pointers). Never hardcode user-specific paths (e.g., `/home/arcana-novai/exchange`) or V2-only OpenCode schemas while V1 is active (OD3).

---

## 3. Phased Execution Roadmap

| Phase | Focus | Immediate Value (OpenCode) | Unlocks for Custom Omega UI |
|---|---|---|---|
| **Phase 1: Harden the Daemon & Comms** *(Now)* | `systemd` for Hub (`:8016`) + SearXNG (`:8018`), configurable `OMEGA_EXCHANGE_ROOT`, fix Hub `read`/`archive`/`payload_ref` persistence, clean stray repo dirs | Reliable, zero-babysitting MCP backend; `make comms-check` green | Always-on engine API for any client |
| **Phase 2: Wire Control & Events** *(Next)* | Enforce `approve`/`throttle`/`kill` in `ModelGateway`; emit structured SSE event stream from Hub; complete `omega wad eval` | Safe autonomous subagent runs + real spend/token tracking | Real-time UI cockpit + interactive approval modals |
| **Phase 3: Sidecar Monitor TUI** *(Bridge)* | Expand `src/omega/cli/fleet_status_tui.py` into a `tmux` sidecar consuming Hub `/health`, `/events`, `m34`, `sovereignty_ratio` | Instant visibility into N0/N1, subagents, & local vs cloud ratio | Validated UI data contracts & layout ergonomics |
| **Phase 4: Custom Omega UI/TUI** *(End Goal)* | AnyIO-native Omega client replacing OpenCode's chat/prompt loop, talking directly to Engine + Hub | Full sovereignty, zero third-party CLI constraints | Complete Omega Platform (Chat + DAGs + WAD Studio + Control Planes + Multi-Node Mesh) |
