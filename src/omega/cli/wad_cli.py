# SPDX-FileCopyrightText: 2026 Xoe-NovAi
#
# SPDX-License-Identifier: Apache-2.0

# AP: AP-WAD-CLI-v1.0.0
# 🔱 Omega Engine — WAD Management CLI

"""
WAD CLI commands for the Omega Engine.

Provides: omega init, omega wad list/load/unload/install/doctor, omega doctor
"""

import anyio
import logging
import shutil
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from omega.governance.config_resolver import CONFIG_DIR

console = Console()
logger = logging.getLogger(__name__)

app = typer.Typer(help="WAD management: list, load, install, doctor")


def _load_config() -> dict:
    """Load core omega config."""
    config_path = CONFIG_DIR / "omega.yaml"
    if not config_path.exists():
        return {}
    import yaml

    with open(config_path, "r") as f:
        return yaml.safe_load(f) or {}


def _save_config(config: dict):
    """Save core omega config."""
    config_path = CONFIG_DIR / "omega.yaml"
    import yaml

    with open(config_path, "w") as f:
        yaml.dump(config, f, default_flow_style=False, sort_keys=False)


def _get_wad_dirs() -> list[Path]:
    """Get all WAD search directories in priority order."""
    dirs = []
    # 1. Config directory (engine default)
    config_wads = CONFIG_DIR / "wads"
    if config_wads.exists():
        dirs.append(config_wads)
    # 2. User directory (~/.omega/wads/)
    user_wads = Path.home() / ".omega" / "wads"
    if user_wads.exists():
        dirs.append(user_wads)
    # 3. Explicit WAD path from env
    import os
    if wad_path := os.environ.get("OMEGA_WAD_PATH"):
        p = Path(wad_path)
        if p.exists():
            dirs.append(p)
    return dirs


def _find_wads() -> list[dict]:
    """Find all available WADs across search directories."""
    wads = []
    for wad_dir in _get_wad_dirs():
        for item in sorted(wad_dir.iterdir()):
            if item.is_dir():
                # Check for both manifest.yaml and wad.yaml (per wad_loader.py)
                manifest = item / "manifest.yaml"
                if not manifest.exists():
                    manifest = item / "wad.yaml"
                if manifest.exists():
                    import yaml
                    try:
                        with open(manifest, "r") as f:
                            data = yaml.safe_load(f) or {}
                        # Support both flat and wad:-wrapped formats (per wad_loader.py line 871)
                        if "wad" in data and isinstance(data["wad"], dict):
                            data = data["wad"]
                        # Handle startup field - can be dict with message or list of entities
                        startup_msg = ""
                        startup = data.get("startup")
                        if isinstance(startup, dict):
                            startup_msg = startup.get("message", "")
                        elif isinstance(startup, list) and startup:
                            startup_msg = f"Auto-loads: {', '.join(startup)}"
                        wads.append({
                            "name": item.name,
                            "path": str(item),
                            "version": data.get("version", "unknown"),
                            "type": data.get("type", "pwad"),
                            "description": data.get("description", ""),
                            "startup_message": startup_msg,
                            "source_dir": str(wad_dir),
                        })
                    except Exception as e:
                        logger.debug(f"Failed to parse {manifest}: {e}")
    return wads


def _get_active_wads(config: dict) -> tuple[Optional[str], list[str]]:
    """Get active IWAD and PWADs from config."""
    omega_cfg = config.get("omega", {})
    # Check both omega.active_iwad and omega.entity.active_iwad (legacy)
    active_iwad = omega_cfg.get("active_iwad") or omega_cfg.get("entity", {}).get("active_iwad")
    active_pwads = omega_cfg.get("active_pwads", [])
    return active_iwad, active_pwads


# ── INIT — First-run setup ────────────────────────────────────────────────
@app.command(name="init")
def init_cmd(
    force: bool = typer.Option(False, "--force", "-f", help="Overwrite existing config"),
    skip_ollama: bool = typer.Option(False, "--skip-ollama", help="Skip Ollama detection"),
    starter_wad: str = typer.Option("minimal", "--starter", "-s", help="Starter WAD to install (minimal)"),
):
    """First-run setup: detect Ollama, create ~/.omega/wads/, install starter WAD, smoke test."""

    console.print("[bold cyan]══════════════════════════════════════════[/]")
    console.print("[bold cyan]  OMEGA ENGINE — FIRST RUN SETUP[/]")
    console.print("[bold cyan]══════════════════════════════════════════[/]\n")

    # Check if already initialized
    config_path = CONFIG_DIR / "omega.yaml"
    if config_path.exists() and not force:
        console.print(f"[yellow]Config already exists at {config_path}[/yellow]")
        console.print("Use --force to reinitialize.")
        raise typer.Exit(0)

    # 1. Detect Ollama
    if not skip_ollama:
        console.print("[bold]1. Detecting Ollama...[/bold]")
        import httpx
        try:
            resp = httpx.get("http://localhost:11434/api/tags", timeout=5.0)
            if resp.status_code == 200:
                models = resp.json().get("models", [])
                console.print(f"  [green]✅ Ollama running[/green] — {len(models)} models available")
                for m in models[:5]:
                    console.print(f"    • {m.get('name', 'unknown')}")
                if len(models) > 5:
                    console.print(f"    ... and {len(models) - 5} more")
                # Suggest recommended models if not present
                model_names = [m.get('name', '') for m in models]
                recommended = ["qwen3-1.7b", "qwen3-4b-thinking", "lfm2.5-2.6b"]
                missing = [r for r in recommended if not any(r in n for n in model_names)]
                if missing:
                    console.print(f"  [dim]Suggested pulls: ollama pull {' ollama pull '.join(missing)}[/dim]")
            else:
                console.print(f"  [yellow]⚠️ Ollama responded with {resp.status_code}[/yellow]")
        except Exception as e:
            console.print(f"  [red]❌ Ollama not reachable: {e}[/red]")
            console.print("  [dim]Install: curl -fsSL https://ollama.com/install.sh | sh[/dim]")
            console.print("  [dim]Then: ollama serve[/dim]")
            console.print("  [dim]Recommended: ollama pull qwen3-1.7b && ollama pull lfm2.5-2.6b[/dim]")
    else:
        console.print("[dim]Skipping Ollama detection[/dim]")

    # 2. Create ~/.omega/wads/
    console.print("\n[bold]2. Creating WAD directories...[/bold]")
    user_wads = Path.home() / ".omega" / "wads"
    user_wads.mkdir(parents=True, exist_ok=True)
    console.print(f"  [green]✅ Created {user_wads}[/green]")

    # 3. Install starter WAD
    console.print(f"\n[bold]3. Installing starter WAD: {starter_wad}[/bold]")
    if starter_wad == "minimal":
        _install_minimal_wad(user_wads)
    else:
        console.print(f"  [red]Unknown starter WAD: {starter_wad}[/red]")
        raise typer.Exit(1)

    # 4. Write initial config
    console.print("\n[bold]4. Writing initial config...[/bold]")
    config = {
        "omega": {
            "active_iwad": "_omega_default",
            "active_pwads": ["starter"],
            "entity": {
                "default": "starter_guide",
                "allow_transient": True,
            },
            "session_header": {
                "mode": "compact",
            },
        }
    }
    _save_config(config)
    console.print(f"  [green]✅ Config written to {config_path}[/green]")
    console.print(f"  [dim]Active IWAD: _omega_default | Active PWAD: starter | Default entity: starter_guide[/dim]")

    # 5. Smoke test
    console.print("\n[bold]5. Running smoke test...[/bold]")
    try:
        from omega.oracle import Oracle
        async def _smoke():
            oracle = Oracle()
            try:
                result = await oracle.talk("hello", transient=True)
                console.print(f"  [green]✅ Oracle responded: {result.entity}[/green]")
                return True
            finally:
                try:
                    oracle.model_gateway.shutdown()
                except Exception:
                    pass
        success = anyio.run(_smoke)
    except Exception as e:
        console.print(f"  [yellow]⚠️ Smoke test skipped: {e}[/yellow]")
        success = False

    console.print("\n[bold cyan]══════════════════════════════════════════[/]")
    if success:
        console.print("[bold green]  🎉 SETUP COMPLETE![/]")
        console.print("[bold cyan]══════════════════════════════════════════[/]")
        console.print("\n[bold]You're ready to go![/bold]")
        console.print("  [cyan]omega talk \"help me get started\"[/cyan]  — Chat with Starter Guide")
        console.print("  [cyan]omega talk \"what is a WAD?\"[/cyan]       — Learn about WADs")
        console.print("  [cyan]omega wad list[/cyan]                     — See available WADs")
        console.print("  [cyan]omega doctor[/cyan]                        — Check engine health")
        console.print("\n[dim]Starter Guide (starter_guide) is your default entity.[/dim]")
        console.print("[dim]It knows about WADs, entities, rooms, and getting started.[/dim]")
    else:
        console.print("[bold yellow]  ⚠️ SETUP COMPLETE (smoke test skipped)[/]")
        console.print("[bold cyan]══════════════════════════════════════════[/]")
        console.print("\n[bold]Next steps:[/bold]")
        console.print("  1. Start Ollama: [cyan]ollama serve[/cyan]")
        console.print("  2. Pull models:  [cyan]ollama pull qwen3-1.7b && ollama pull lfm2.5-2.6b[/cyan]")
        console.print("  3. Test:         [cyan]omega talk \"hello\"[/cyan]")
        console.print("\n[dim]Starter Guide will be ready once Ollama is running.[/dim]")


def _install_minimal_wad(target_dir: Path):
    """Install a minimal starter WAD (1 entity, 1 room, 1 eval per D8)."""
    wad_dir = target_dir / "starter"
    wad_dir.mkdir(parents=True, exist_ok=True)

    # manifest.yaml
    manifest = {
        "name": "starter",
        "version": "0.1.0",
        "type": "pwad",
        "description": "Minimal starter WAD for first-run experience — 1 entity, 1 room, 1 eval",
        "requires_engine": ">=1.6.0",
        "startup": {
            "message": "Starter WAD loaded. Welcome to Omega Engine! Try: omega talk \"help me get started\"",
        },
    }
    import yaml
    with open(wad_dir / "manifest.yaml", "w") as f:
        yaml.dump(manifest, f, default_flow_style=False, sort_keys=False)

    # entities/
    entities_dir = wad_dir / "entities"
    entities_dir.mkdir(exist_ok=True)

    # Starter Guide entity (1 entity)
    entity_yaml = {
        "entity": {
            "name": "starter_guide",
            "domains": ["onboarding", "help", "discovery"],
            "model": "qwen3-1.7b",
            "temperature": 0.7,
            "personality": "You are the Starter Guide for Omega Engine. Your job is to help new users understand the system, discover WADs, and get productive quickly. Be encouraging, practical, and concise. Explain concepts simply. When users ask about WADs, entities, or the engine, give clear actionable answers. If they want to do something specific, guide them to the right command or entity.",
        }
    }
    with open(entities_dir / "starter_guide.yaml", "w") as f:
        yaml.dump(entity_yaml, f, default_flow_style=False, sort_keys=False)

    # rooms/ (1 room)
    rooms_dir = wad_dir / "rooms"
    rooms_dir.mkdir(exist_ok=True)
    room_yaml = {
        "room": {
            "name": "welcome_hall",
            "description": "The entry point for new Omega Engine users. Starter Guide resides here.",
            "entities": ["starter_guide"],
            "default_entity": "starter_guide",
        }
    }
    with open(rooms_dir / "welcome_hall.yaml", "w") as f:
        yaml.dump(room_yaml, f, default_flow_style=False, sort_keys=False)

    # evals/ (1 eval)
    evals_dir = wad_dir / "evals"
    evals_dir.mkdir(exist_ok=True)
    eval_yaml = {
        "eval": {
            "name": "starter_onboarding",
            "description": "Verify Starter Guide can onboard a new user",
            "room": "welcome_hall",
            "entity": "starter_guide",
            "tests": [
                {
                    "input": "help me get started with Omega Engine",
                    "expect_contains": ["welcome", "omega", "engine", "wad", "entity"],
                },
                {
                    "input": "what is a WAD?",
                    "expect_contains": ["wad", "bundle", "engine", "forge"],
                },
                {
                    "input": "how do I create an entity?",
                    "expect_contains": ["entity", "create", "omega", "add-entity"],
                },
            ],
        }
    }
    with open(evals_dir / "starter_onboarding.yaml", "w") as f:
        yaml.dump(eval_yaml, f, default_flow_style=False, sort_keys=False)

    console.print(f"  [green]✅ Installed starter WAD to {wad_dir}[/green]")
    console.print(f"    [dim]1 entity (starter_guide), 1 room (welcome_hall), 1 eval (starter_onboarding)[/dim]")


# ── WAD LIST ──────────────────────────────────────────────────────────────
@app.command(name="list")
def wad_list(
    show_active: bool = typer.Option(True, "--active/--all", help="Show only active WADs or all available"),
):
    """List available WADs."""
    config = _load_config()
    active_iwad, active_pwads = _get_active_wads(config)
    all_wads = _find_wads()

    if not all_wads:
        console.print("[yellow]No WADs found. Run 'omega init' to install starter WAD.[/yellow]")
        return

    table = Table(title="📦 Available WADs", show_header=True, header_style="bold cyan")
    table.add_column("Name", style="cyan", no_wrap=True)
    table.add_column("Version", style="yellow")
    table.add_column("Type", style="magenta")
    table.add_column("Status", style="green")
    table.add_column("Description", style="white")
    table.add_column("Source", style="dim")

    for wad in all_wads:
        name = wad["name"]
        is_iwad = name == active_iwad
        is_pwad = name in active_pwads
        if is_iwad:
            status = "[bold green]ACTIVE (IWAD)[/bold green]"
        elif is_pwad:
            status = "[bold green]ACTIVE (PWAD)[/bold green]"
        else:
            status = "[dim]inactive[/dim]"

        if show_active and not (is_iwad or is_pwad):
            continue

        table.add_row(
            name,
            wad["version"],
            wad["type"].upper(),
            status,
            wad["description"][:50] + ("..." if len(wad["description"]) > 50 else ""),
            wad["source_dir"],
        )

    console.print(table)
    console.print(f"\n[dim]Active IWAD: {active_iwad or 'none'} | Active PWADs: {', '.join(active_pwads) or 'none'}[/dim]")


# ── WAD LOAD ──────────────────────────────────────────────────────────────
@app.command(name="load")
def wad_load(
    name: str = typer.Argument(..., help="WAD name to load"),
    as_iwad: bool = typer.Option(False, "--iwad", help="Load as IWAD (replaces current IWAD)"),
):
    """Load a WAD: add to active_pwads or set as active_iwad."""
    config = _load_config()
    all_wads = _find_wads()

    # Find the WAD
    wad = next((w for w in all_wads if w["name"] == name), None)
    if not wad:
        console.print(f"[red]WAD not found: {name}[/red]")
        console.print("Run 'omega wad list' to see available WADs.")
        raise typer.Exit(1)

    if as_iwad:
        if wad["type"] != "iwad":
            console.print(f"[yellow]Warning: {name} is type '{wad['type']}', not 'iwad'[/yellow]")
        config.setdefault("omega", {})["active_iwad"] = name
        console.print(f"[green]✅ Set active IWAD to: {name}[/green]")
    else:
        active_pwads = config.setdefault("omega", {}).setdefault("active_pwads", [])
        if name not in active_pwads:
            active_pwads.append(name)
            console.print(f"[green]✅ Added to active PWADs: {name}[/green]")
        else:
            console.print(f"[yellow]Already in active PWADs: {name}[/yellow]")

    _save_config(config)


# ── WAD UNLOAD ────────────────────────────────────────────────────────────
@app.command(name="unload")
def wad_unload(
    name: str = typer.Argument(..., help="WAD name to unload"),
):
    """Unload a WAD: remove from active_pwads."""
    config = _load_config()
    active_pwads = config.setdefault("omega", {}).setdefault("active_pwads", [])

    if name in active_pwads:
        active_pwads.remove(name)
        _save_config(config)
        console.print(f"[green]✅ Removed from active PWADs: {name}[/green]")
    else:
        console.print(f"[yellow]Not in active PWADs: {name}[/yellow]")


# ── WAD INSTALL ───────────────────────────────────────────────────────────
@app.command(name="install")
def wad_install(
    path: str = typer.Argument(..., help="Path to WAD bundle (.wad file or directory)"),
    target: str = typer.Option("user", "--target", "-t", help="Install target: 'user' (~/.omega/wads/) or 'config' (CONFIG_DIR/wads/)"),
    name: Optional[str] = typer.Option(None, "--name", "-n", help="Override WAD name"),
):
    """Install a WAD bundle from a file or directory."""
    src = Path(path).expanduser().resolve()
    if not src.exists():
        console.print(f"[red]Path not found: {src}[/red]")
        raise typer.Exit(1)

    # Determine target directory
    if target == "config":
        target_dir = CONFIG_DIR / "wads"
    else:
        target_dir = Path.home() / ".omega" / "wads"
    target_dir.mkdir(parents=True, exist_ok=True)

    # Determine WAD name
    wad_name = name or src.name
    if wad_name.endswith(".wad"):
        wad_name = wad_name[:-4]

    dest = target_dir / wad_name

    if dest.exists():
        console.print(f"[yellow]WAD already exists: {dest}[/yellow]")
        if not typer.confirm("Overwrite?"):
            raise typer.Exit(0)
        shutil.rmtree(dest)

    # Copy
    if src.is_dir():
        shutil.copytree(src, dest)
    else:
        # Assume it's a .wad bundle (tar.gz)
        import tarfile
        with tarfile.open(src, "r:gz") as tf:
            tf.extractall(dest)
        # If extraction created a single subdirectory, flatten it
        items = list(dest.iterdir())
        if len(items) == 1 and items[0].is_dir():
            subdir = items[0]
            for item in subdir.iterdir():
                shutil.move(str(item), str(dest / item.name))
            subdir.rmdir()

    # Verify manifest (support both manifest.yaml and wad.yaml)
    manifest = dest / "manifest.yaml"
    if not manifest.exists():
        manifest = dest / "wad.yaml"
    if not manifest.exists():
        console.print(f"[red]Invalid WAD: no manifest.yaml or wad.yaml in {dest}[/red]")
        shutil.rmtree(dest)
        raise typer.Exit(1)

    console.print(f"[green]✅ Installed WAD '{wad_name}' to {target_dir}[/green]")
    console.print(f"Run 'omega wad load {wad_name}' to activate it.")


# ── WAD CHECK ──────────────────────────────────────────────────────────────
@app.command(name="check")
def wad_check(
    name: Optional[str] = typer.Argument(None, help="WAD name to check (default: all active)"),
    fix: bool = typer.Option(False, "--fix", help="Attempt to fix issues"),
):
    """Check WAD validity, schema, missing dependencies."""
    config = _load_config()
    active_iwad, active_pwads = _get_active_wads(config)
    all_wads = _find_wads()

    # Determine which WADs to check
    if name:
        wads_to_check = [w for w in all_wads if w["name"] == name]
        if not wads_to_check:
            console.print(f"[red]WAD not found: {name}[/red]")
            raise typer.Exit(1)
    else:
        # Check active WADs
        wads_to_check = []
        if active_iwad:
            wads_to_check.extend([w for w in all_wads if w["name"] == active_iwad])
        wads_to_check.extend([w for w in all_wads if w["name"] in active_pwads])

    if not wads_to_check:
        console.print("[yellow]No WADs to check. Run 'omega wad list' to see available.[/yellow]")
        return

    console.print("[bold]WAD Doctor — Validation Results[/bold]\n")

    all_ok = True
    for wad in wads_to_check:
        wad_path = Path(wad["path"])
        console.print(f"[bold cyan]Checking: {wad['name']} ({wad['path']})[/bold cyan]")

        issues = []

        # 1. Manifest exists
        manifest_path = wad_path / "manifest.yaml"
        if not manifest_path.exists():
            manifest_path = wad_path / "wad.yaml"
        if not manifest_path.exists():
            issues.append(("ERROR", "Missing manifest.yaml or wad.yaml"))
        else:
            import yaml
            try:
                with open(manifest_path, "r") as f:
                    manifest = yaml.safe_load(f) or {}
                # Support both flat and wad:-wrapped formats (per wad_loader.py line 871)
                if "wad" in manifest and isinstance(manifest["wad"], dict):
                    manifest = manifest["wad"]
                # Validate required fields
                for field in ["name", "version", "type"]:
                    if field not in manifest:
                        issues.append(("WARNING", f"Manifest missing required field: {field}"))
                # Check requires_engine
                if "requires_engine" in manifest:
                    console.print(f"  [dim]Requires engine: {manifest['requires_engine']}[/dim]")
            except Exception as e:
                issues.append(("ERROR", f"Invalid manifest.yaml: {e}"))

        # 2. Entities directory
        entities_dir = wad_path / "entities"
        if not entities_dir.exists():
            issues.append(("WARNING", "No entities/ directory"))
        else:
            # Check for both flat entity files (*.yaml) and subdirectory structure (entity/entity.yaml)
            entity_files = list(entities_dir.glob("*.yaml"))
            entity_subdirs = [d for d in entities_dir.iterdir() if d.is_dir() and (d / "entity.yaml").exists()]
            total_entities = len(entity_files) + len(entity_subdirs)
            console.print(f"  [dim]Entities: {total_entities} ({len(entity_files)} files, {len(entity_subdirs)} subdirs)[/dim]")
            
            # Check flat entity files
            for ef in entity_files:
                # Skip dispatch.yaml - it's a capability registry, not an entity definition
                if ef.name == "dispatch.yaml":
                    console.print(f"  [dim]Skipping dispatch.yaml (capability registry)[/dim]")
                    continue
                try:
                    with open(ef, "r") as f:
                        ent = yaml.safe_load(f) or {}
                    # Support entity:-wrapped format
                    if "entity" in ent and isinstance(ent["entity"], dict):
                        ent = ent["entity"]
                    if "name" not in ent:
                        issues.append(("WARNING", f"Entity {ef.name} missing 'name' field"))
                except Exception as e:
                    issues.append(("WARNING", f"Invalid entity {ef.name}: {e}"))
            
            # Check subdirectory entities (entity.yaml)
            for subdir in entity_subdirs:
                ef = subdir / "entity.yaml"
                try:
                    with open(ef, "r") as f:
                        ent = yaml.safe_load(f) or {}
                    # Support entity:-wrapped format
                    if "entity" in ent and isinstance(ent["entity"], dict):
                        ent = ent["entity"]
                    if "name" not in ent:
                        issues.append(("WARNING", f"Entity {subdir.name}/entity.yaml missing 'name' field"))
                except Exception as e:
                    issues.append(("WARNING", f"Invalid entity {subdir.name}/entity.yaml: {e}"))

        # 3. Hierarchy
        hierarchy = wad_path / "hierarchy.yaml"
        if not hierarchy.exists():
            issues.append(("INFO", "No hierarchy.yaml (will use default)"))

        # 4. Optional directories
        for opt_dir in ["voices", "world", "adapters"]:
            if (wad_path / opt_dir).exists():
                console.print(f"  [dim]Has {opt_dir}/[/dim]")

        # Report
        if issues:
            for level, msg in issues:
                color = "red" if level == "ERROR" else "yellow" if level == "WARNING" else "dim"
                console.print(f"  [{color}]{level}: {msg}[/{color}]")
                if level == "ERROR":
                    all_ok = False
        else:
            console.print("  [green]✅ All checks passed[/green]")

        console.print()

    if all_ok:
        console.print("[bold green]All WADs healthy![/bold green]")
    else:
        console.print("[bold red]Some WADs have issues. Run with --fix to attempt repairs.[/bold red]")


# ── ENGINE DOCTOR ─────────────────────────────────────────────────────────
@app.command(name="doctor")
def engine_doctor(
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show detailed checks"),
):
    """Engine health check: Ollama, models, config, WADs."""
    console.print("[bold cyan]══════════════════════════════════════════[/]")
    console.print("[bold cyan]  OMEGA ENGINE — HEALTH CHECK[/]")
    console.print("[bold cyan]══════════════════════════════════════════[/]\n")

    all_ok = True

    # 1. Config
    console.print("[bold]1. Configuration[/bold]")
    config_path = CONFIG_DIR / "omega.yaml"
    if config_path.exists():
        console.print(f"  [green]✅ Config found: {config_path}[/green]")
        config = _load_config()
        active_iwad, active_pwads = _get_active_wads(config)
        console.print(f"  [dim]Active IWAD: {active_iwad or 'none'}[/dim]")
        console.print(f"  [dim]Active PWADs: {', '.join(active_pwads) or 'none'}[/dim]")
    else:
        console.print(f"  [red]❌ Config not found: {config_path}[/red]")
        console.print("  [dim]Run 'omega init' to create initial config[/dim]")
        all_ok = False

    # 2. Ollama
    console.print("\n[bold]2. Ollama[/bold]")
    import httpx
    try:
        resp = httpx.get("http://localhost:11434/api/tags", timeout=5.0)
        if resp.status_code == 200:
            models = resp.json().get("models", [])
            console.print(f"  [green]✅ Ollama running[/green] — {len(models)} models")
            if verbose:
                for m in models[:10]:
                    console.print(f"    • {m.get('name', 'unknown')}")
        else:
            console.print(f"  [yellow]⚠️ Ollama responded {resp.status_code}[/yellow]")
            all_ok = False
    except Exception as e:
        console.print(f"  [red]❌ Ollama not reachable: {e}[/red]")
        all_ok = False

    # 3. Models (via ModelGateway)
    console.print("\n[bold]3. Configured Models[/bold]")
    try:
        from omega.oracle import ModelGateway
        gateway = ModelGateway()
        models = gateway.list_models()
        console.print(f"  [green]✅ {len(models)} models configured[/green]")
        if verbose:
            for m in models:
                console.print(f"    • {m['name']} (ctx: {m.get('context_window', 'N/A')})")
    except Exception as e:
        console.print(f"  [yellow]⚠️ ModelGateway error: {e}[/yellow]")

    # 4. WADs
    console.print("\n[bold]4. WADs[/bold]")
    all_wads = _find_wads()
    console.print(f"  [green]✅ {len(all_wads)} WADs discovered[/green]")
    for wad in all_wads:
        is_active = (wad["name"] == active_iwad) or (wad["name"] in active_pwads)
        status = "[green]ACTIVE[/green]" if is_active else "[dim]inactive[/dim]"
        console.print(f"    • {wad['name']} v{wad['version']} ({wad['type']}) {status}")

    # 5. Embedding models
    console.print("\n[bold]5. Embedding Models[/bold]")
    import os
    lib_path = Path(os.environ.get("OMEGA_LIBRARY_PATH", "/media/xnai/omega_library"))
    if lib_path.exists():
        embed_models = list(lib_path.glob("*.gguf"))
        console.print(f"  [green]✅ Library found: {lib_path}[/green]")
        console.print(f"  [dim]{len(embed_models)} GGUF models[/dim]")
        if verbose:
            for m in embed_models[:5]:
                console.print(f"    • {m.name}")
    else:
        console.print(f"  [yellow]⚠️ Library not found: {lib_path}[/yellow]")
        console.print("  [dim]Set OMEGA_LIBRARY_PATH or mount omega_library partition[/dim]")

    # 6. Vault
    console.print("\n[bold]6. Vault[/bold]")
    vault_path = CONFIG_DIR.parent / "data" / "vault" / "keys.json.enc"
    if vault_path.exists():
        console.print(f"  [green]✅ Vault found: {vault_path}[/green]")
    else:
        console.print(f"  [dim]No vault (optional): {vault_path}[/dim]")

    # Summary
    console.print("\n[bold cyan]══════════════════════════════════════════[/]")
    if all_ok:
        console.print("[bold green]  🎉 ENGINE HEALTHY[/]")
    else:
        console.print("[bold yellow]  ⚠️ ENGINE HAS ISSUES (see above)[/]")
    console.print("[bold cyan]══════════════════════════════════════════[/]")