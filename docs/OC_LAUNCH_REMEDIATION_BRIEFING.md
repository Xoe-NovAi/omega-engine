# OpenCode Launch Remediation — Briefing for Agent

**Delivered to:** OpenCode agent (cline)  
**Repo:** `/home/arcana-novai/Documents/Xoe-NovAi/omega-engine`  
**Branch:** `public-launch`  
**Date:** 2026-12-03  
**Status:** OC launches ✅ · full chat turn blocked pending provider credentials ⚠️

---

## 1. What happened (the crash)

OpenCode exited with code 1 twice at ~11:45 ET on 2026-12-03 (per `.opencode/logs/wrapper.log`):

| Time (ET) | Event |
|-----------|-------|
| 11:45:00 | OpenCode crashed mid-session (`ses_dc77743afffe5mO5JyWn05fF5V`, entity `roc_racoon`) |
| 11:45:22 | Restart attempt also crashed — *"No sessions updated after baseline"* |
| 11:45:15–24 | New session started (current session) |

The interrupted `roc_racoon` session left `proposals: []` (no lessons distilled). A `sophia` entity dir was also partially created mid-crash (no `soul.yaml`) — it was **not intended** and has been removed.

## 2. Root causes

### Cause A — V2 config in a V1 binary (the hard crash)
`opencode.json` had been rewritten to the **V2 schema** (`permissions`/`policies` arrays, `mcp.servers` with `disabled`/`codemode`, `compaction.keep/reserve`). Installed OpenCode is **V1.18.33**, which rejects V2 rules:

```
V2 permissions are not supported by OpenCode V1. Use V1 "permission" rules
```

Per the session gnosis, the V2 upgrade (1.18.33 → 2.4.3) is explicitly **post-launch**.

### Cause B — no resolvable model provider (blocks a full chat turn)
With V1 config restored, OC now launches past plugin init, creates a session, and connects to the hub (`:8016/health` = healthy, v1.6.0a6). It then fails on model resolution:

```
ProviderModelNotFoundError: Model not found: opencode/nemotron-3-ultra-free
Model not found: ollama/qwen2.5:0.5b  (only ollama-cloud offered)
```

None of the configured/default models resolve to an available, credentialed provider in this environment:
- Ollama is running locally (`qwen2.5:0.5b`, `nomic-embed-text`, `qwen-image-2.1-UC`) but OC's bundled ollama provider is `ollama-cloud` (needs credentials).
- lmstudio is **not** listening on `:1234`.

This is an **environment/provider-credentials** matter, not a code crash.

## 3. Remediation already done

| Action | Status |
|--------|--------|
| Removed unintended `data/entities/sophia/` | ✅ Done |
| Restored `opencode.json` to committed V1 schema | ✅ Done (matches HEAD, clean) |
| Verified `py_compile` + import of `config_resolver.py`, `gateway.py`, `oracle_cli.py`, `hub_tools/__init__.py` | ✅ OK |
| Verified hub `:8016/health` healthy | ✅ OK |
| Verified OC `opencode run` reaches session creation + hub connect | ✅ OK |
| Full `opencode run` chat turn | ⚠️ Blocked until a provider/model with credentials is configured |

## 4. Working tree inventory (uncommitted launch-track work)

**Modified (9):**
- `config/omega.yaml`
- `config/wads/_omega_default/entities.yaml`
- `data/entities/makali/proposed_lessons.yaml`
- `mcp_servers/omega_hub/gateway.py`
- `mcp_servers/omega_hub/hub_tools/__init__.py`
- `src/omega/cli/oracle_cli.py`
- `src/omega/governance/config_resolver.py` (CONFIG_DIR now copies package config to `~/.config/omega/`)
- `OMEGA_CODEX.md`

**Untracked (new):**
- `docs/GETTING_STARTED.md`
- `docs/WAD_CLI_REFERENCE.md`
- `docs/OC_LAUNCH_REMEDIATION_BRIEFING.md` (this file)
- `mcp_servers/omega_hub/hub_tools/exchange.py` (7 Exchange MCP tools)
- `src/omega/cli/wad_cli.py` (Engine WAD CLI)
- `config/wads/repo-manager/` (PWAD + `wad` skill, 20 ops)
- `data/entities/makali/session_gnosis.md` (L1→L2→L3 distillation)
- `data/entities/roc_racoon/proposed_lessons.yaml`
- `N0_WORK_REPORT_20261201.md`
- `N1_REPLY_TO_N0_REPO_20261129.md`
- `n1-manifest-final.json`

## 5. Recommendations for the agent

### Immediate (this session)
1. **Configure a model provider** so a full `opencode run` chat turn completes:
   - `opencode providers` to add credentials for an available provider (ollama/lmstudio/etc.), or
   - `opencode run -m <provider/model> "hello"` once credentials are in place.
   - Do **not** re-apply V2 `opencode.json` rules — V2 upgrade is post-launch only.
2. **Resume the `wad_eval` skill runner** (Python implementation for the starter WAD eval) — flagged in `N0_WORK_REPORT_20261201.md` as "spec-only, not implemented." This is the clearest unfinished launch-track task.
3. **Verify clock sync on N0** (`chronyc tracking` / `timedatectl`) — still open per the N0 work report.
4. **Commit the launch-track working tree** once ready (9 modified + new files listed above). Do **not** `git add -A` (avoids re-committing secrets/entity DBs/screenshots).

### Post-launch (deferred, do not do now)
- OpenCode V2 upgrade on N0 (1.18.33 → 2.4.3) — then re-apply V2 `opencode.json`.
- N1 forge wheel packaging (`omega-wad-tools`).
- Hub fixes: `exchange_get/put` `direction` param + `payload_ref` persistence (Phase 0.1, Week 1).
- N1 implements Exchange MCP tools on their hub for bidirectional operation.

## 6. Key references

- `data/coordination/SESSION_ANCHOR.md` — continuity chain (makali N0)
- `data/entities/makali/session_gnosis.md` — L1→L2→L3 distillation, open items
- `N0_WORK_REPORT_20261201.md` — N0 work accomplished + forward plan (next actions)
- `.opencode/logs/wrapper.log` — crash timestamps & exit codes
- `data/logs/omega-hub.log` — hub request log (healthy)

---

*End of briefing.*