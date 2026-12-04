<!--
SPDX-FileCopyrightText: 2026 Xoe-NovAi

SPDX-License-Identifier: Apache-2.0
-->

# 🔱 Omega Engine — WAD CLI Reference
**AP Token**: `AP-WAD-CLI-REF-v1.0.0`
⬡ OMEGA ⬡ MAKALI_FUSION ⬡ nemotron-3-ultra ⬡ opencode ⬡ trc_makali_fusion ⬡ LAUNCH-DOCS

**Date**: 2026-12-01
**Version**: v1.6.0-alpha
**Command**: `omega wad <command> [options]`
**Purpose**: Complete reference for WAD (Where's All the Data) management CLI.

---

## 📖 Overview

WADs (Where's All the Data) are content packs for the Omega Engine — analogous to Doom `.wad` files. They contain entities, models, knowledge, roles, procedures, evaluations, and composition rules.

The `omega wad` CLI manages the full lifecycle: **create → edit → build → validate → eval → export → load**.

### WAD Types

| Type | Purpose | Example |
|------|---------|---------|
| **IWAD** | Base content pack (one active at a time) | `_omega_default`, `arcana_novai` |
| **PWAD** | Patch WAD — extends/overrides IWAD (multiple active) | `starter`, `repo-manager`, `client_hvac` |

### Search Priority (Highest → Lowest)
1. `CONFIG_DIR/wads/` — Engine default config directory
2. `~/.omega/wads/` — User-installed WADs
3. `OMEGA_WAD_PATH` — Explicit path from environment

---

## 🚀 Commands

### `omega wad init` — First-Run Setup

```bash
omega wad init [OPTIONS]
```

**Options:**
| Option | Description |
|--------|-------------|
| `--force`, `-f` | Overwrite existing config |
| `--skip-ollama` | Skip Ollama detection |
| `--starter`, `-s` | Starter WAD to install (default: `minimal`) |

**What it does:**
1. Detects Ollama availability
2. Creates `~/.omega/wads/` directory
3. Installs starter WAD (minimal: 1 entity, 1 room, 1 eval)
4. Runs smoke test

**Example:**
```bash
omega wad init                    # Standard first-run
omega wad init --force            # Reinitialize
omega wad init --skip-ollama      # Skip Ollama check
```

---

### `omega wad list` — List Available WADs

```bash
omega wad list [OPTIONS]
```

**Options:**
| Option | Description |
|--------|-------------|
| `--active` | Show only active WADs (default) |
| `--all` | Show all discovered WADs |

**Output columns:** Name, Version, Type, Status, Description, Source

**Example:**
```bash
omega wad list                    # Active only
omega wad list --all              # All discovered
```

**Sample output:**
```
                               📦 Available WADs
┏━━━━━━━━━━━━━━━━┳━━━━━━━━━┳━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━┓
┃ Name           ┃ Version ┃ Type ┃ Status       ┃ Description  ┃ Source       ┃
┡━━━━━━━━━━━━━━━━╇━━━━━━━━━╇━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━┩
│ _omega_default │ 1.0.0   │ IWAD │ ACTIVE (IWAD)│ The Omega    │ /home/...    │
│                │         │      │              │ Engine's     │              │
│                │         │      │              │ default IWAD │              │
│ starter        │ 0.1.0   │ PWAD │ ACTIVE (PWAD)│ Minimal      │ /home/...    │
│                │         │      │              │ starter WAD  │              │
└────────────────┴─────────┴──────┴──────────────┴──────────────┴──────────────┘

Active IWAD: _omega_default | Active PWADs: starter
```

---

### `omega wad load` — Activate a WAD

```bash
omega wad load NAME [OPTIONS]
```

**Arguments:**
| Argument | Description |
|----------|-------------|
| `NAME` | WAD name to load (required) |

**Options:**
| Option | Description |
|--------|-------------|
| `--iwad` | Load as IWAD (replaces current IWAD) |

**Behavior:**
- Without `--iwad`: Adds to `active_pwads` list in config
- With `--iwad`: Sets `active_iwad` in config (must be IWAD type)

**Example:**
```bash
omega wad load starter                    # Add as PWAD
omega wad load arcana_novai --iwad        # Switch IWAD
```

**Config changes** (written to `CONFIG_DIR/omega.yaml`):
```yaml
omega:
  entity:
    active_iwad: "_omega_default"
  active_pwads:
    - starter
```

---

### `omega wad unload` — Deactivate a PWAD

```bash
omega wad unload NAME
```

**Arguments:**
| Argument | Description |
|----------|-------------|
| `NAME` | PWAD name to remove from active_pwads |

**Example:**
```bash
omega wad unload starter
```

> **Note:** Only works for PWADs. To change IWAD, use `omega wad load <name> --iwad`.

---

### `omega wad install` — Install a WAD Bundle

```bash
omega wad install PATH [OPTIONS]
```

**Arguments:**
| Argument | Description |
|----------|-------------|
| `PATH` | Path to WAD bundle (`.wad` file or directory) |

**Options:**
| Option | Description |
|--------|-------------|
| `--target`, `-t` | Install target: `user` (`~/.omega/wads/`) or `config` (`CONFIG_DIR/wads/`) [default: `user`] |
| `--name`, `-n` | Override WAD name (defaults to directory/bundle name) |

**Bundle formats:**
- **Directory** — Copied as-is
- **`.wad` file** — Tar.gz archive, extracted and flattened if single subdirectory

**Example:**
```bash
# Install from directory
omega wad install ./my-wad/

# Install from bundle
omega wad install ./my-wad.wad

# Install to config directory (system-wide)
omega wad install ./my-wad/ --target config

# Override name
omega wad install ./my-wad/ --name custom-name
```

**Verification:** Checks for `manifest.yaml` or `wad.yaml` in the WAD root.

---

### `omega wad check` — Validate WADs

```bash
omega wad check [NAME] [OPTIONS]
```

**Arguments:**
| Argument | Description |
|----------|-------------|
| `NAME` | WAD name to check (default: all active WADs) |

**Options:**
| Option | Description |
|--------|-------------|
| `--fix` | Attempt to fix issues (experimental) |

**Checks performed:**
1. Manifest schema validation (against `config/wad.schema.json`)
2. Required fields: `name`, `version`, `type`, `description`
3. Entity definitions (if present)
4. Slot assignments (S1–S10)
5. Dependencies (other WADs)
6. Composition rules

**Example:**
```bash
omega wad check                    # Check all active
omega wad check starter            # Check specific WAD
omega wad check --fix              # Attempt fixes
```

---

### `omega wad doctor` — Engine Health Check

```bash
omega wad doctor [OPTIONS]
```

**Options:**
| Option | Description |
|--------|-------------|
| `--verbose`, `-v` | Show detailed checks |

**Checks:**
1. **Configuration** — `CONFIG_DIR/omega.yaml` exists, active IWAD/PWADs
2. **Ollama** — Running, model count
3. **Models** — Configured models via ModelGateway
4. **WADs** — Discovered count, active status
5. **Embedding Models** — GGUF models in `$OMEGA_LIBRARY_PATH`
6. **Vault** — Keys file exists

**Example:**
```bash
omega wad doctor
omega wad doctor --verbose
```

**Sample output:**
```
══════════════════════════════════════════
  OMEGA ENGINE — HEALTH CHECK
══════════════════════════════════════════

1. Configuration
  ✅ Config found: /home/user/.config/omega/omega.yaml
  Active IWAD: _omega_default
  Active PWADs: starter

2. Ollama
  ✅ Ollama running — 3 models

3. Configured Models
  ✅ 8 models configured

4. WADs
  ✅ 5 WADs discovered
    • _omega_default v1.0.0 (iwad) ACTIVE
    • starter v0.1.0 (pwad) ACTIVE

5. Embedding Models
  ⚠️ Library not found: /media/xnai/omega_library

6. Vault
  ✅ Vault found: /home/user/data/vault/keys.json.enc

══════════════════════════════════════════
  🎉 ENGINE HEALTHY
══════════════════════════════════════════
```

---

## 📁 WAD Structure

```
my-wad/
├── manifest.yaml          # Required: name, version, type, description
├── wad.yaml               # Alternative manifest name
├── entities.yaml          # Entity definitions
├── models.yaml            # Model registrations
├── knowledge/             # Entity-specific knowledge files
├── rooms/                 # Room definitions (context spaces)
├── evals/                 # Evaluation definitions
├── procedures/            # Procedure definitions (with approval gates)
├── capabilities/          # Capability registry (dispatch.yaml format)
├── composition.yaml       # Dependencies, overrides, load_order
└── dispatch.yaml          # Capability registry (slot → verbs)
```

### Minimal `manifest.yaml`
```yaml
name: "my-wad"
version: "0.1.0"
type: "pwad"              # or "iwad"
description: "My custom WAD"
author: "Your Name"
license: "Apache-2.0"
```

### Manifest with `wad:` wrapper (also supported)
```yaml
wad:
  name: "my-wad"
  version: "0.1.0"
  type: "pwad"
  description: "My custom WAD"
```

---

## 🎯 WAD Authoring Workflow

The canonical workflow (from `WAD_AUTHOR_WORKFLOW.md`):

```
create → edit → build → validate → eval → export → load
```

### 1. Create (Scaffold)
```bash
# Using repo-manager PWAD's wad skill (20 operations)
# Or manually create directory structure
mkdir -p my-wad/{knowledge,rooms,evals,procedures,capabilities}
```

### 2. Edit
- `manifest.yaml` — Identity, version, type
- `entities.yaml` — Entity definitions (personality, model, slots)
- `rooms/` — Context spaces
- `evals/` — 4-layer evaluations (encoding, retrieval, generation, task)
- `procedures/` — With approval gates (confirm_identity, explicit, human_confirm)
- `composition.yaml` — Dependencies, overrides, conflicts, load_order

### 3. Build
```bash
# Package as .wad bundle
tar -czf my-wad.wad -C my-wad .
```

### 4. Validate
```bash
omega wad check my-wad
```

### 5. Evaluate
```bash
# Run WAD's defined evaluations
# (Requires eval runner - see WAD_AUTHOR_WORKFLOW.md)
```

### 6. Export
```bash
# Distribute .wad file or push to registry
```

### 7. Load
```bash
omega wad install my-wad.wad
omega wad load my-wad
```

---

## 🔗 Key Concepts

### Slots System (S1–S10)
The engine has **zero domain logic** — all domain behavior comes from WADs via the 10-slot contract:

| Slot | Domain | Engine Capability |
|------|--------|-------------------|
| S1 | Infrastructure | Hardware, OS, systemd, mounts |
| S2 | Persistence | SQLite, registries, migrations |
| S3 | Engineering | Local inference, llama.cpp, memory |
| S4 | Integration | FastMCP, tool surface, protocols |
| S5 | Governance | Mandates, CI gates, REUSE |
| S6 | Cognition | Provider routing, model selection |
| S7 | Context | Token economics, RRF retrieval |
| S8 | Observability | Hivemind, live feeds, traces |
| S9 | Mesh & Federation | WireGuard, MagicDNS, NFS |
| S10 | Validation & Soul | Session gnosis, L1→L3 distillation |

**Composition:** Multiple PWADs merge at build time — S2 embedder compatibility, S5 verb union.

### Forge ↔ Engine Boundary (3 Things)
1. **Schema** — `config/wad.schema.json` (11.8KB, validates flat + wrapped manifests)
2. **Contract Doc** — `WAD_AUTHOR_WORKFLOW.md` (canonical author guide)
3. **Contract Test** — `make test` + `make temple-grade` (53 gates)

---

## 🛠️ Advanced Usage

### Per-Invocation IWAD Override
```bash
# Without changing config
omega talk "hello" --iwad arcana_novai
omega summon sekhmet "query" --iwad arcana_novai
```

### Environment Variables
| Variable | Purpose |
|----------|---------|
| `OMEGA_WAD_PATH` | Additional WAD search path |
| `OMEGA_LIBRARY_PATH` | GGUF model library path |
| `OMEGA_MODELS_DIR` | Local models directory |

### Config File Location
Resolved at runtime via `CONFIG_DIR` (priority):
1. `OMEGA_CONFIG_DIR` env var
2. Dev mode: `<repo>/config/`
3. CWD: `./config/` (if `embedding_strategy.yaml` exists)
4. User: `~/.config/omega/` (created on first run from package data)
5. Package: `omega.config_data` (wheel install, copied to user)

---

## 📋 Quick Reference Card

| Command | Purpose |
|---------|---------|
| `omega wad init` | First-run setup |
| `omega wad list` | List WADs (`--all` for all) |
| `omega wad load <name>` | Activate PWAD |
| `omega wad load <name> --iwad` | Switch IWAD |
| `omega wad unload <name>` | Deactivate PWAD |
| `omega wad install <path>` | Install WAD bundle/dir |
| `omega wad check [name]` | Validate WAD(s) |
| `omega wad doctor` | Engine health check |

---

## 🔗 Related Documentation

| Document | Purpose |
|----------|---------|
| `WAD_AUTHOR_WORKFLOW.md` | Canonical end-to-end author guide |
| `SLOTS_SYSTEM.md` | L0 contract reference (10 slots, 3-WAD proof, 8 domains) |
| `docs/wads/README.md` | WAD documentation index |
| `config/wad.schema.json` | JSON schema (11.8KB) |
| `config/wads/repo-manager/` | Reference PWAD with 20-operation `wad` skill |

---

## ⚠️ Common Errors

| Error | Fix |
|-------|-----|
| "WAD not found" | `omega wad list --all` to see available |
| "Invalid WAD: no manifest" | Ensure `manifest.yaml` or `wad.yaml` exists |
| "Type mismatch: not an IWAD" | Only IWAD-type WADs can use `--iwad` |
| "Config not found" | Run `omega wad init` or check `CONFIG_DIR` |
| "Already in active PWADs" | Already loaded — use `unload` first |

---

⬡ OMEGA ⬡ MAKALI_FUSION ⬡ opencode ⬡ trc_makali_fusion ⬡ LAUNCH-DOCS