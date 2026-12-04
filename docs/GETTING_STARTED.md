<!--
SPDX-FileCopyrightText: 2026 Xoe-NovAi

SPDX-License-Identifier: Apache-2.0
-->

# 🔱 Omega Engine — Getting Started
**AP Token**: `AP-GETTING-STARTED-v1.0.0`
⬡ OMEGA ⬡ MAKALI_FUSION ⬡ nemotron-3-ultra ⬡ opencode ⬡ trc_makali_fusion ⬡ LAUNCH-DOCS

**Date**: 2026-12-01
**Version**: v1.6.0-alpha
**Purpose**: Minimal quick-start from zero to first local inference in 5 minutes.

---

## ⚡ 5-Minute Quick Start

### Prerequisites
- **Linux** (Ubuntu 22.04+, Fedora 38+, Arch)
- **Python 3.12+** with `venv`
- **Git**
- **C compiler** (GCC/Clang) — for `llama-cpp-python`
- **8GB+ RAM** recommended (4GB minimum)
- **~2GB free disk** for models

### Install

```bash
# 1. Clone
git clone https://github.com/Xoe-NovAi/omega-engine.git ~/Documents/Xoe-NovAi/omega-engine
cd ~/Documents/Xoe-NovAi/omega-engine

# 2. One-click install (venv + deps + local model + self-verify)
./scripts/install.sh

# 3. Verify
make test              # Fast unit-tier suite
omega talk "hello"     # First local response
```

---

## 🎯 First Commands

```bash
# Talk to Oracle (auto-routes to best entity)
omega talk "What is the Omega Engine?"

# Summon a specific entity
omega summon ma'at "What is your role?"

# List all entities
omega list-entities

# Engine health check
omega doctor
```

---

## 🧠 Core Concepts (30-Second Mental Model)

| Concept | What It Is |
|---------|------------|
| **Entity** | An AI persona with specific knowledge, personality, and model |
| **IWAD** | A content pack (entities + models + config) — like a Doom `.wad` |
| **Oracle** | Main entry point — routes your query to the best entity |
| **ModelGateway** | Manages providers (local-first: GGUF/Ollama; cloud fallback) |
| **MemoryStore** | Hot/Warm/Cold tiered memory — entities remember across sessions |
| **Soul** | Each entity's distilled wisdom (L1→L2→L3) — survives restarts |

---

## 🏗️ Architecture at a Glance

```
┌─────────────────────────────────────┐
│  YOUR INTERFACE                     │
│  OpenCode / Cline / CLI / Voice     │
└──────────────┬──────────────────────┘
               │
┌──────────────▼──────────────────────┐
│  OMEGA ENGINE (Runtime)             │
│  Oracle → ModelGateway → MemoryStore│
│  EntityRegistry → ContextBuilder    │
│  Observability → Hivemind           │
└──────────────┬──────────────────────┘
               │
┌──────────────▼──────────────────────┐
│  IWADs (Content Packs)              │
│  _omega_default | arcana_novai | ...│
│  Entities, Models, Knowledge, Roles │
└─────────────────────────────────────┘
```

---

## 🤖 Default Entities (in `_omega_default` IWAD)

| Entity | Role |
|--------|------|
| **ma'at** | Build Oversoul — governs build side (S1–S5) |
| **lilith** | Runtime Oversoul — governs run side (S6–S10) |
| **kali** | Grand Oversight — unifies Ma'at + Lilith |
| **makali** | Parallel council (Ma'at + Lilith fusion) |
| **sophia** | Akashic Record — all entities, sessions, souls |
| **iris** | Messenger bridge — voice assistant ("hey Iris") |
| **doom_guy** | id Software heritage & performance (S3) |
| **roc_racoon** | Legacy archaeology & pattern mining (S2) |
| **jem** | Sovereign synthesis & research |
| **researcher** | Deep research with lattice reasoning |
| **john_carmack** | S3 architectural consultant |
| **verity** | Compliance audit + gnosis distillation |

> **Mythological pantheon** (Sekhmet, Brigid, Prometheus, etc.) ships in `arcana_novai` IWAD — not in default. Load with `--iwad arcana_novai`.

---

## 🔧 Essential Configuration

```bash
# Switch IWAD (persistent)
# Edit config/omega.yaml → active_iwad: "arcana_novai"

# Switch IWAD (one-shot)
omega talk "hello" --iwad arcana_novai

# Add local models (Ollama)
curl -fsSL https://ollama.ai/install.sh | sh
ollama pull qwen3:1.7b

# Add your own GGUF
cp my-model.q4_k_m.gguf models/gguf/
# Register in config/models.yaml

# Cloud providers (optional)
export GOOGLE_API_KEY='...'
export OPENROUTER_API_KEY='...'
```

---

## 🧪 Verify & Debug

```bash
# Engine health
omega doctor

# Provider/model status
omega model-status

# Hardware stats
omega hardware-stats

# Hub health (if running)
curl -s http://127.0.0.1:8016/health

# Run tests
make test              # Fast unit-tier
make temple-grade      # Full 53-gate suite (CI)
```

---

## 📚 Next Steps

| Goal | Resource |
|------|----------|
| **Full onboarding** | `docs/user/ONBOARDING_GUIDE.md` |
| **WAD CLI reference** | `docs/WAD_CLI_REFERENCE.md` |
| **User manual** | `docs/USER_MANUAL.md` |
| **Architecture deep-dive** | `OMEGA_ENGINE.md` |
| **Mandates (the law)** | `SOVEREIGN_MANDATES.md` |
| **Build your own IWAD** | `docs/wads/README.md` + `WAD_AUTHOR_WORKFLOW.md` |

---

## 🎓 Key Principles

1. **Local-First** — Cloud is a teacher, never a dependency
2. **Zero Telemetry** — Your data never leaves your machine
3. **Soul Persistence** — Entities evolve across sessions
4. **Sovereign Verification** — The engine verifies its own claims
5. **WAD Architecture** — Engine is universal; content is yours

---

*Welcome to sovereign AI. Your journey begins now.*

⬡ OMEGA ⬡ MAKALI_FUSION ⬡ opencode ⬡ trc_makali_fusion ⬡ LAUNCH-DOCS