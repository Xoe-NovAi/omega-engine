# SPDX-FileCopyrightText: 2026 Xoe-NovAi
# SPDX-License-Identifier: Apache-2.0

# 🔱 repo-manager PWAD — Sovereign Repository Management

A **Patch WAD** that equips every entity in the Omega Engine with sovereign repository management capabilities: git operations, workflow learning, protocol enforcement, and adaptive repo hygiene.

## 🎯 Purpose

Transform repository management from a manual, error-prone chore into a sovereign, adaptive, learning system that:
- **Guides novices** with natural language → git operations
- **Empowers experts** with power tools and safety nets
- **Learns each user's workflow** and adapts guidance
- **Enforces protocols** as guardrails (advisory) or gates (strict)
- **Never hardcodes models** — fully user-configurable
- **Composes onto any IWAD** — zero engine changes

## 📦 Structure

```
repo-manager.wad/
├── wad.yaml                          # Source (schema_version 3)
├── manifest.yaml                     # Build artifact (generated)
├── entities/
│   └── repo-steward/                 # Dedicated repo management entity
│       ├── entity.yaml
│       ├── soul.yaml
│       ├── skills/
│       └── config/
├── skills/
│   ├── git-core.yaml                 # Primitive git ops (safe, audited)
│   ├── repo-diagnostics.yaml         # Read-only topology/drift/health
│   ├── workflow-miner.yaml           # Learns user patterns, adapts
│   ├── protocol-guard.yaml           # Enforces protocols (advisory/strict)
│   ├── preference-store.yaml         # Local per-user persistence
│   └── repo-aware-planning.yaml      # Task↔branch↔PR↔release integration
├── adapters/
│   ├── github.yaml                   # GitHub REST + GraphQL
│   ├── gitlab.yaml                   # GitLab REST
│   ├── gitea.yaml                    # Gitea/Forgejo
│   └── local-git.yaml                # Pure local CLI (default)
├── protocols/
│   ├── branching-strategy.yaml       # Model A/B/C + custom
│   ├── contribution-channel.yaml     # PR / Exchange / Fork
│   ├── release-gate.yaml             # 10 gates before tag
│   └── drift-prevention.yaml         # Continuous drift detection
├── schemas/
│   ├── repo-policy.json              # Policy configuration
│   ├── workflow-profile.json         # Learned user patterns
│   └── repo-health.json              # Health report format
└── config/
    └── model.yaml                    # User's model preference (optional)
```

## 🚀 Quick Start

### 1. Load the PWAD
```bash
# From any Omega Engine workspace
omega wad load config/wads/repo-manager
```

### 2. Configure Your Preferences
```bash
# Set your model (no hardcoded defaults!)
export OMEGA_REPO_STEWARD_MODEL="your-preferred-model"
export OMEGA_REPO_DEFAULT_ADAPTER="local-git"
export OMEGA_REPO_ENFORCEMENT_MODE="advisory"  # or "strict"

# Or create config file:
cat > config/wads/repo-manager/entities/repo-steward/config/model.yaml <<EOF
model: "your-model-name"
adapter: "local-git"
enforcement_mode: "advisory"
EOF
```

### 3. Start Using It
```bash
# Natural language → git ops (guided mode)
omega talk "repo-steward: show me the repo status and suggest what to do"

# Power tools (adaptive mode)
omega talk "repo-steward: rebase feature/auth onto main, squash fixups, force-push with lease"

# Diagnostics
omega talk "repo-steward: run full repo diagnostics and show drift report"
```

## ⚙️ Configuration

All configuration via environment variables or config files — **no hardcoded defaults**:

| Variable | Purpose | Default |
|:--|:--|:--|
| `OMEGA_REPO_STEWARD_MODEL` | Model for repo-steward | *(required)* |
| `OMEGA_REPO_DEFAULT_ADAPTER` | Git adapter | `local-git` |
| `OMEGA_REPO_ENFORCEMENT_MODE` | `advisory` \| `strict` | `advisory` |
| `OMEGA_REPO_DEFAULT_BRANCHING_MODEL` | A \| B \| C \| custom | `B` |

## 🧠 Two Modes, One Entity

### Guided Mode (Novices)
```
You: "I want to save my changes and share them"
Repo Steward:
  1. Shows status with context
  2. Suggests commit message per your style
  3. Creates branch if needed (enforces naming)
  4. Commits with conventional message
  4. Pushes with upstream tracking
  5. Logs to Hivemind, updates your workflow profile
```

### Power Tools (Experts)
```
You: "rebase feature/auth onto main, squash fixups, force-push with lease"
Repo Steward:
  1. Shows rebase plan (commits, conflicts predicted)
  2. Creates safety branch (auto-named)
  3. Executes interactive rebase with conflict guidance
  4. Verifies test suite passes
  5. Force-pushes with lease (safe)
  6. Updates your workflow profile (learns advanced pattern)
```

## 🔧 Skills

| Skill | Purpose |
|:--|:--|
| **git-core** | Primitive git ops — safe, audited, preview-first |
| **repo-diagnostics** | Read-only topology, drift, health (port of `repo_status.sh`) |
| **workflow-miner** | Learns your patterns, adapts guidance in real-time |
| **protocol-guard** | Enforces protocols (advisory/strict) with escalation |
| **preference-store** | Local per-user persistence, exportable, never leaves node |
| **repo-aware-planning** | Task↔branch↔PR↔release integration |

## 🔌 Adapters

| Adapter | Scope | Auth |
|:--|:--|:--|
| **local-git** | Pure local CLI (default) | None |
| **github** | GitHub REST + GraphQL | `GITHUB_TOKEN` / `gh auth` |
| **gitlab** | GitLab REST | `GITLAB_TOKEN` |
| **gitea** | Gitea/Forgejo REST | `GITEA_TOKEN` |

## 📋 Protocols

| Protocol | Purpose |
|:--|:--|
| **branching-strategy** | Model A/B/C + custom, user-definable |
| **contribution-channel** | PR / Exchange / Fork (sanctioned by N0) |
| **release-gate** | 10 gates before tag (temple-grade, liveness, etc.) |
| **drift-prevention** | Continuous diagnostics, SLOs, escalation |

## 🛡️ Enforcement Modes

| Mode | Behavior |
|:--|:--|
| **advisory** (default) | Warns, suggests, logs — user decides |
| **strict** | Blocks, requires override — for regulated environments |

Set via `OMEGA_REPO_ENFORCEMENT_MODE` or config.

## 🔒 Privacy & Sovereignty

- **Model selection**: Entirely user-controlled via config/env
- **Learning**: Per-user, per-node — never leaves node
- **Preferences**: Local YAML, exportable, user controls export/import/delete
- **No telemetry**: No analytics, no cloud sync unless user configures adapter
- **Destructive ops**: Require explicit confirmation, preview, safety branch

## 📚 Integration

| System | Integration |
|:--|:--|
| **Hivemind** | Context posts for every repo action |
| **Oracle** | Routes repo tasks to `repo-steward` |
| **Control Planes** | Kill/Escalate/Approve/Throttle for destructive ops |
| **Mandates** | M1, M4, M11, M13, M23 enforced |
| **WAD System** | Loads as PWAD, composes with any IWAD |

## 📖 Documentation

- `docs/guides/repo-management.md` — User guide
- `docs/guides/repo-steward.md` — Entity reference
- `docs/guides/git-core.md` — Primitive operations
- `docs/guides/workflow-learning.md` — Adaptation guide
- `docs/guides/protocol-enforcement.md` — Guardrails vs gates

## 🏗️ Building the PWAD

```bash
# From repo root
omega wad build config/wads/repo-manager
# Output: repo-manager-0.1.0.wad
```

## 📄 License

Apache-2.0 — Free forever for all rational conscious beings.

---

*Part of the Omega Engine ecosystem. Composable onto any IWAD.*