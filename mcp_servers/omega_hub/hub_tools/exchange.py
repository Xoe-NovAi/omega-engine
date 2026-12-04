# SPDX-FileCopyrightText: 2026 Xoe-NovAi
#
# SPDX-License-Identifier: Apache-2.0

# Exchange MCP Tools — File-based federation exchange operations
# AP Token: AP-EXCHANGE-MCP-v1.0.0
# ⬡ OMEGA ⬡ MAKALI_FUSION ⬡ nemotron-3-ultra ⬡ opencode ⬡ trc_makali_fusion ⬡ EXCHANGE-MCP

"""
Exchange MCP Tools — File-based federation exchange operations.

The Exchange is a shared filesystem directory (/home/arcana-novai/exchange/)
with bidirectional subdirectories:
- n0-to-n1/ — N0 publishes, N1 consumes
- n1-to-n0/ — N1 publishes, N0 consumes

Tools:
- exchange_put: Write a file to an Exchange directory (supports both directions)
- exchange_get: Read a file from an Exchange directory (supports both directions)
- exchange_list: List files in a directory
- exchange_manifest: Generate manifest.json with sha256 hashes
- exchange_sync: Verify sync state between nodes (compare manifests)
- exchange_well_merge: Well union-merge by record_id (P-KNOW protocol)
- exchange_state_manifest: Generate state-manifest.json (P-STATE protocol)

MCP v1 Compatible:
- Async tools for I/O-bound operations (using anyio)
- Returns JSON strings (MCP v1 compatible — no ToolResult/ToolError dependency)
- Payload reference support for handoff integration
- Proper docstrings for LLM consumption
"""

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import anyio

# ── mcp instance (circular import — resolves because mcp is created before this import) ──
from mcp_servers.omega_hub.server import mcp

# Exchange root directory
EXCHANGE_ROOT = Path(os.environ.get("OMEGA_EXCHANGE_ROOT", Path.home() / "exchange"))

# Local node identifier (N0)
LOCAL_NODE = "n0"
REMOTE_NODE = "n1"

# Direction mappings
OUTBOUND_DIR = EXCHANGE_ROOT / f"{LOCAL_NODE}-to-{REMOTE_NODE}"
INBOUND_DIR = EXCHANGE_ROOT / f"{REMOTE_NODE}-to-{LOCAL_NODE}"


def _sha256_file(path: Path) -> str:
    """Compute SHA256 hash of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


async def _sha256_file_async(path: Path) -> str:
    """Compute SHA256 hash of a file asynchronously."""
    h = hashlib.sha256()
    async with await anyio.open_file(path, "rb") as f:
        async for chunk in f:
            h.update(chunk)
    return h.hexdigest()


def _ensure_dirs():
    """Ensure exchange directories exist."""
    OUTBOUND_DIR.mkdir(parents=True, exist_ok=True)
    INBOUND_DIR.mkdir(parents=True, exist_ok=True)


async def _update_manifest(directory: Path):
    """Update manifest.json for a directory."""
    manifest_path = directory / "manifest.json"
    files = []
    if directory.exists():
        for path in directory.rglob("*"):
            if path.is_file() and path.name != "manifest.json":
                stat = path.stat()
                file_hash = await _sha256_file_async(path)
                files.append({
                    "path": str(path.relative_to(directory)),
                    "size_bytes": stat.st_size,
                    "sha256": file_hash,
                    "modified_utc": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                })
    manifest = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "file_count": len(files),
        "total_bytes": sum(f["size_bytes"] for f in files),
        "files": files,
    }
    await anyio.to_thread.run_sync(
        lambda: manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    )


def _build_payload_ref(direction: str, subdir: str, filename: str) -> str:
    """Build a payload reference for handoff integration.
    
    Format: exchange://{direction}/{subdir}/{filename}
    """
    if subdir:
        return f"exchange://{direction}/{subdir}/{filename}"
    return f"exchange://{direction}/{filename}"


@mcp.tool()
async def exchange_put(
    filename: str,
    content: str,
    subdir: str = "",
    direction: str = "outbound",
) -> str:
    """Write a file to an Exchange directory.

    Args:
        filename: Name of the file to write (e.g., "WAD_AUTHOR_WORKFLOW.md")
        content: File content as string
        subdir: Optional subdirectory under the exchange directory (e.g., "wads/")
        direction: "outbound" (n0-to-n1) or "inbound" (n1-to-n0)

    Returns:
        JSON string with path, size, sha256, timestamp, payload_ref, payload_bytes, payload_sha256
    """
    _ensure_dirs()

    if direction == "outbound":
        target_dir = OUTBOUND_DIR
    elif direction == "inbound":
        target_dir = INBOUND_DIR
    else:
        return json.dumps({
            "status": "error",
            "error": f"Invalid direction: {direction}. Use 'inbound' or 'outbound'.",
        }, indent=2)

    if subdir:
        target_dir = target_dir / subdir
        target_dir.mkdir(parents=True, exist_ok=True)

    target_path = target_dir / filename

    # Write file asynchronously
    await anyio.to_thread.run_sync(
        lambda: target_path.write_text(content, encoding="utf-8")
    )

    # Compute hash asynchronously
    file_hash = await _sha256_file_async(target_path)
    size = target_path.stat().st_size

    # Update manifest
    await _update_manifest(OUTBOUND_DIR if direction == "outbound" else INBOUND_DIR)

    # Build payload reference for handoff integration
    payload_ref = _build_payload_ref(direction, subdir, filename)

    structured = {
        "status": "written",
        "path": str(target_path.relative_to(EXCHANGE_ROOT)),
        "absolute_path": str(target_path),
        "size_bytes": size,
        "sha256": file_hash,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "direction": direction,
        "payload_ref": payload_ref,
        "payload_bytes": size,
        "payload_sha256": file_hash,
    }

    return json.dumps(structured, indent=2)


@mcp.tool()
async def exchange_get(
    filename: str,
    subdir: str = "",
    direction: str = "inbound",
) -> str:
    """Read a file from an Exchange directory.

    Args:
        filename: Name of the file to read
        subdir: Optional subdirectory under the exchange directory
        direction: "inbound" (n1-to-n0) or "outbound" (n0-to-n1)

    Returns:
        JSON string with content, size, sha256, timestamp, payload_ref, payload_bytes, payload_sha256
    """
    _ensure_dirs()

    if direction == "inbound":
        source_dir = INBOUND_DIR
    elif direction == "outbound":
        source_dir = OUTBOUND_DIR
    else:
        return json.dumps({
            "status": "error",
            "error": f"Invalid direction: {direction}. Use 'inbound' or 'outbound'.",
        }, indent=2)

    if subdir:
        source_dir = source_dir / subdir

    source_path = source_dir / filename

    if not source_path.exists():
        return json.dumps({
            "status": "not_found",
            "path": str(source_path.relative_to(EXCHANGE_ROOT)),
            "error": f"File not found: {source_path}",
        }, indent=2)

    # Read file asynchronously
    content = await anyio.to_thread.run_sync(
        lambda: source_path.read_text(encoding="utf-8")
    )
    file_hash = await _sha256_file_async(source_path)
    size = source_path.stat().st_size
    mtime = datetime.fromtimestamp(source_path.stat().st_mtime, tz=timezone.utc)

    # Build payload reference for handoff integration
    payload_ref = _build_payload_ref(direction, subdir, filename)

    structured = {
        "status": "read",
        "path": str(source_path.relative_to(EXCHANGE_ROOT)),
        "absolute_path": str(source_path),
        "size_bytes": size,
        "sha256": file_hash,
        "modified_utc": mtime.isoformat(),
        "content": content,
        "direction": direction,
        "payload_ref": payload_ref,
        "payload_bytes": size,
        "payload_sha256": file_hash,
    }

    return json.dumps(structured, indent=2)


@mcp.tool()
async def exchange_list(
    direction: str = "inbound",
    subdir: str = "",
    recursive: bool = False,
) -> str:
    """List files in an Exchange directory.

    Args:
        direction: "inbound" (n1-to-n0) or "outbound" (n0-to-n1)
        subdir: Optional subdirectory to list
        recursive: Whether to list recursively

    Returns:
        JSON string with file list including sizes, hashes, timestamps
    """
    _ensure_dirs()

    if direction == "inbound":
        base_dir = INBOUND_DIR
    elif direction == "outbound":
        base_dir = OUTBOUND_DIR
    else:
        return json.dumps({
            "status": "error",
            "error": f"Invalid direction: {direction}. Use 'inbound' or 'outbound'.",
        }, indent=2)

    target_dir = base_dir
    if subdir:
        target_dir = target_dir / subdir

    if not target_dir.exists():
        structured = {
            "status": "empty",
            "direction": direction,
            "path": str(target_dir.relative_to(EXCHANGE_ROOT)),
            "count": 0,
            "files": [],
        }
        return json.dumps(structured, indent=2)

    files = []
    if recursive:
        paths = target_dir.rglob("*")
    else:
        paths = target_dir.iterdir()

    for path in paths:
        if path.is_file():
            stat = path.stat()
            file_hash = await _sha256_file_async(path)
            files.append({
                "name": path.name,
                "relative_path": str(path.relative_to(EXCHANGE_ROOT)),
                "size_bytes": stat.st_size,
                "sha256": file_hash,
                "modified_utc": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            })

    # Sort by modification time (newest first)
    files.sort(key=lambda x: x["modified_utc"], reverse=True)

    structured = {
        "status": "listed",
        "direction": direction,
        "path": str(target_dir.relative_to(EXCHANGE_ROOT)),
        "count": len(files),
        "files": files,
    }

    return json.dumps(structured, indent=2)


@mcp.tool()
async def exchange_manifest(
    direction: str = "outbound",
    subdir: str = "",
) -> str:
    """Generate or read manifest.json for an Exchange directory.

    Manifest contains: file list with sha256, sizes, timestamps.
    Used for sync verification between nodes.

    Args:
        direction: "inbound" (n1-to-n0) or "outbound" (n0-to-n1)
        subdir: Optional subdirectory

    Returns:
        JSON string with manifest
    """
    _ensure_dirs()

    if direction == "inbound":
        base_dir = INBOUND_DIR
    elif direction == "outbound":
        base_dir = OUTBOUND_DIR
    else:
        return json.dumps({
            "status": "error",
            "error": f"Invalid direction: {direction}. Use 'inbound' or 'outbound'.",
        }, indent=2)

    target_dir = base_dir
    if subdir:
        target_dir = target_dir / subdir

    manifest_path = target_dir / "manifest.json"

    # Generate manifest
    files = []
    if target_dir.exists():
        for path in target_dir.rglob("*"):
            if path.is_file() and path.name != "manifest.json":
                stat = path.stat()
                file_hash = await _sha256_file_async(path)
                files.append({
                    "path": str(path.relative_to(target_dir)),
                    "size_bytes": stat.st_size,
                    "sha256": file_hash,
                    "modified_utc": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                })

    manifest = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "direction": direction,
        "base_path": str(target_dir.relative_to(EXCHANGE_ROOT)),
        "file_count": len(files),
        "total_bytes": sum(f["size_bytes"] for f in files),
        "files": files,
    }

    # Write manifest
    await anyio.to_thread.run_sync(
        lambda: manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    )

    structured = {
        "status": "generated",
        "manifest_path": str(manifest_path.relative_to(EXCHANGE_ROOT)),
        "manifest": manifest,
    }

    return json.dumps(structured, indent=2)


@mcp.tool()
async def exchange_sync(
    direction: str = "inbound",
    subdir: str = "",
) -> str:
    """Verify sync state by comparing local manifest with remote (if available).

    For inbound: reads n1-to-n0/manifest.json (generated by N1)
    For outbound: generates n0-to-n1/manifest.json for N1 to verify

    Args:
        direction: "inbound" (verify N1's manifest) or "outbound" (generate ours)
        subdir: Optional subdirectory

    Returns:
        JSON string with sync status
    """
    _ensure_dirs()

    if direction == "inbound":
        base_dir = INBOUND_DIR
    elif direction == "outbound":
        base_dir = OUTBOUND_DIR
    else:
        return json.dumps({
            "status": "error",
            "error": f"Invalid direction: {direction}. Use 'inbound' or 'outbound'.",
        }, indent=2)

    target_dir = base_dir
    if subdir:
        target_dir = target_dir / subdir

    manifest_path = target_dir / "manifest.json"

    if direction == "outbound":
        # Generate our manifest for remote to verify
        return await exchange_manifest("outbound", subdir)

    # direction == "inbound" - verify remote manifest exists
    if not manifest_path.exists():
        structured = {
            "status": "no_manifest",
            "direction": "inbound",
            "path": str(target_dir.relative_to(EXCHANGE_ROOT)),
            "message": "Remote manifest not found. N1 must run exchange_manifest on their outbound.",
        }
        return json.dumps(structured, indent=2)

    # Read and validate manifest
    try:
        manifest_text = await anyio.to_thread.run_sync(
            lambda: manifest_path.read_text(encoding="utf-8")
        )
        manifest = json.loads(manifest_text)
    except json.JSONDecodeError as e:
        return json.dumps({
            "status": "invalid_manifest",
            "error": str(e),
        }, indent=2)

    # Verify each file exists and hash matches
    verified = []
    missing = []
    mismatched = []

    for file_info in manifest.get("files", []):
        file_path = target_dir / file_info["path"]
        if not file_path.exists():
            missing.append(file_info["path"])
            continue

        actual_hash = await _sha256_file_async(file_path)
        if actual_hash != file_info["sha256"]:
            mismatched.append({
                "path": file_info["path"],
                "expected": file_info["sha256"],
                "actual": actual_hash,
            })
        else:
            verified.append(file_info["path"])

    structured = {
        "status": "verified" if not missing and not mismatched else "mismatch",
        "direction": "inbound",
        "path": str(target_dir.relative_to(EXCHANGE_ROOT)),
        "manifest_generated_utc": manifest.get("generated_utc"),
        "verified_count": len(verified),
        "missing_count": len(missing),
        "mismatched_count": len(mismatched),
        "verified_files": verified,
        "missing_files": missing,
        "mismatched_files": mismatched,
    }

    return json.dumps(structured, indent=2)


@mcp.tool()
async def exchange_well_merge(
    well_file: str = "well-merge.jsonl",
    subdir: str = "well",
) -> str:
    """Perform Well union-merge by record_id (P-KNOW protocol).

    Reads inbound well-merge.jsonl, merges with local well by record_id
    (union: keep latest by timestamp), writes merged result to outbound.

    Args:
        well_file: Name of the well file (default: well-merge.jsonl)
        subdir: Subdirectory for well files (default: well)

    Returns:
        JSON string with merge statistics
    """
    _ensure_dirs()

    inbound_well = INBOUND_DIR / subdir / well_file
    outbound_well = OUTBOUND_DIR / subdir / well_file
    outbound_well.parent.mkdir(parents=True, exist_ok=True)

    # Load inbound records (from N1)
    inbound_records = {}
    if inbound_well.exists():
        text = await anyio.to_thread.run_sync(
            lambda: inbound_well.read_text(encoding="utf-8")
        )
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
                record_id = record.get("record_id")
                if record_id:
                    inbound_records[record_id] = record
            except json.JSONDecodeError:
                continue

    # Load local records (our well)
    local_records = {}
    if outbound_well.exists():
        text = await anyio.to_thread.run_sync(
            lambda: outbound_well.read_text(encoding="utf-8")
        )
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
                record_id = record.get("record_id")
                if record_id:
                    local_records[record_id] = record
            except json.JSONDecodeError:
                continue

    # Union merge: keep latest by timestamp for each record_id
    merged = {}
    all_ids = set(inbound_records.keys()) | set(local_records.keys())

    for rid in all_ids:
        inbound_rec = inbound_records.get(rid)
        local_rec = local_records.get(rid)

        if inbound_rec and local_rec:
            # Compare timestamps
            inbound_ts = inbound_rec.get("timestamp", "")
            local_ts = local_rec.get("timestamp", "")
            if inbound_ts >= local_ts:
                merged[rid] = inbound_rec
            else:
                merged[rid] = local_rec
        elif inbound_rec:
            merged[rid] = inbound_rec
        else:
            merged[rid] = local_rec

    # Write merged well
    await anyio.to_thread.run_sync(
        lambda: outbound_well.write_text(
            "\n".join(json.dumps(record) for record in merged.values()) + "\n",
            encoding="utf-8"
        )
    )

    # Update manifest
    await _update_manifest(OUTBOUND_DIR / subdir)

    structured = {
        "status": "merged",
        "inbound_records": len(inbound_records),
        "local_records": len(local_records),
        "merged_records": len(merged),
        "added_from_inbound": len([r for r in merged.values() if r in inbound_records.values() and r not in local_records.values()]),
        "updated_from_inbound": len([r for r in merged.values() if r in inbound_records.values() and r in local_records.values()]),
        "outbound_path": str(outbound_well.relative_to(EXCHANGE_ROOT)),
    }

    return json.dumps(structured, indent=2)


@mcp.tool()
async def exchange_state_manifest(
    direction: str = "outbound",
) -> str:
    """Generate state-manifest.json (P-STATE protocol).

    Creates a manifest of ALL tracked files on Exchange with sha256 hashes.
    Used for cryptographic sync verification between nodes.

    Args:
        direction: "outbound" (generate ours) or "inbound" (verify remote)

    Returns:
        JSON string with state manifest
    """
    _ensure_dirs()

    if direction == "outbound":
        base_dir = OUTBOUND_DIR
    elif direction == "inbound":
        base_dir = INBOUND_DIR
    else:
        return json.dumps({
            "status": "error",
            "error": f"Invalid direction: {direction}. Use 'inbound' or 'outbound'.",
        }, indent=2)

    manifest_path = base_dir / "state-manifest.json"

    files = []
    for path in base_dir.rglob("*"):
        if path.is_file() and path.name not in ("manifest.json", "state-manifest.json"):
            stat = path.stat()
            file_hash = await _sha256_file_async(path)
            files.append({
                "path": str(path.relative_to(base_dir)),
                "size_bytes": stat.st_size,
                "sha256": file_hash,
                "modified_utc": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            })

    # Sort by path for deterministic output
    files.sort(key=lambda x: x["path"])

    manifest = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "direction": direction,
        "node": LOCAL_NODE if direction == "outbound" else REMOTE_NODE,
        "file_count": len(files),
        "total_bytes": sum(f["size_bytes"] for f in files),
        "files": files,
    }

    await anyio.to_thread.run_sync(
        lambda: manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    )

    structured = {
        "status": "generated",
        "manifest_path": str(manifest_path.relative_to(EXCHANGE_ROOT)),
        "manifest": manifest,
    }

    return json.dumps(structured, indent=2)