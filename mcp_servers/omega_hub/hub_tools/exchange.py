# SPDX-FileCopyrightText: 2026 Xoe-NovAi
#
# SPDX-License-Identifier: Apache-2.0

# ════════════════════════════════════════════════════════════════════════════════
# DEPRECATED — Legacy exchange.py footgun (P0-3 neutralized)
# ════════════════════════════════════════════════════════════════════════════════
#
# This module remains on disk for backward compatibility but is NOT registered
# in hub_tools/__init__.py. The tools below are NOT exposed on the live Hub
# surface. All write operations route through _publish_v3() → Exchange v3
# origin (POST /put/<path> on http://127.0.0.1:8019), never direct
# filesystem writes. _update_manifest() has been removed (I1: One manifest
# author — the Exchange server is the sole manifest author).
#
# Use scripts/exchange_client.py or make exchange-publish for publish
# operations. Use the Exchange v3 origin (GET /manifest.json, GET /<path>)
# for read operations.
#
# AP Token: AP-EXCHANGE-MCP-v1.0.0 (legacy, not active)
# ⬡ OMEGA ⬡ MAAT ⬡ P0-3-NEUTRALIZED ⬡ opencode ⬡ trc_maat ⬡ EXCHANGE-MCP

"""
Exchange MCP Tools — Legacy file-based federation exchange operations (DEPRECATED).

The Exchange is a shared filesystem directory (/home/arcana-novai/exchange/)
with bidirectional subdirectories:
- n0-to-n1/ — N0 publishes, N1 consumes
- n1-to-n0/ — N1 publishes, N0 consumes

WARNING: This v2 module performs direct filesystem writes. It is a latent
footgun. All write operations have been migrated to _publish_v3(), which
POSTs to the Exchange v3 origin (http://127.0.0.1:8019/put/<rel_path>)
with X-Omega-SHA256 and Authorization: Bearer <token>. Read operations
may still read from the local filesystem but should prefer GET from the
Exchange v3 origin.

Tools (NOT registered on the live Hub surface — hub_tools/__init__.py does
not import this module):
- exchange_put: Write a file (routes through _publish_v3 → Exchange v3)
- exchange_get: Read a file (read-only GET from local filesystem)
- exchange_list: List files in a directory (read-only)
- exchange_manifest: Generate manifest.json (read-only, local)
- exchange_sync: Verify sync state (read-only, local)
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
import httpx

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

# Exchange v3 origin (single publish path, I2)
EXCHANGE_V3_ORIGIN = os.environ.get("OMEGA_EXCHANGE_V3_ORIGIN", "http://127.0.0.1:8019")
EXCHANGE_WRITE_TOKEN = os.environ.get("OMEGA_EXCHANGE_WRITE_TOKEN", "")


def _sha256_bytes(data: bytes) -> str:
    """Compute SHA256 hash of raw bytes."""
    return hashlib.sha256(data).hexdigest()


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


# ════════════════════════════════════════════════════════════════════════════════
# P0-3: Path-traversal validation (_safe_rel)
# ════════════════════════════════════════════════════════════════════════════════

def _safe_rel(rel_path: str) -> bool:
    """Validate a relative path against path-traversal attacks.

    Rejects:
      - ".." segments (directory traversal)
      - Leading "/" (absolute path)
      - "\\" (backslash, Windows-style separator)
      - "\\x00" (NUL byte injection)
      - ".exchange" top dir (ledger/service state)
      - ".omega-tmp-*" prefix (atomic write staging)
      - "__pycache__" (bytecode cache)

    Returns True if the path is safe, False otherwise.
    """
    if not rel_path:
        return False
    if "\x00" in rel_path:
        return False
    if "\\" in rel_path:
        return False
    if rel_path.startswith("/"):
        return False
    parts = [p for p in rel_path.split("/") if p != ""]
    if any(part in (".", "..") for part in parts):
        return False
    if parts and parts[0] == ".exchange":
        return False
    if any(part.startswith(".omega-tmp-") for part in parts):
        return False
    if "__pycache__" in parts:
        return False
    return True


# ════════════════════════════════════════════════════════════════════════════════
# P0-3: _publish_v3 — AnyIO-native publish to Exchange v3 origin
# ════════════════════════════════════════════════════════════════════════════════

async def _publish_v3(rel_path: str, data: bytes) -> Dict[str, Any]:
    """Publish one artifact to the Exchange v3 origin via POST /put/<rel_path>.

    Uses httpx.AsyncClient (AnyIO-native, M1-compliant — no asyncio).
    Sends X-Omega-SHA256 and Authorization: Bearer <token> headers.

    Args:
        rel_path: Target path relative to the Exchange root (e.g. "n1-to-n0/report.md")
        data: File bytes to publish

    Returns:
        Dict with status, path, size, sha256, and origin response details.
        On error, includes "error" and "detail" keys.
    """
    if not _safe_rel(rel_path):
        return {
            "status": "error",
            "error": "unsafe_path",
            "detail": f"Path {rel_path!r} failed path-traversal validation.",
        }

    digest = _sha256_bytes(data)
    headers = {
        "X-Omega-SHA256": digest,
        "Content-Type": "application/octet-stream",
    }
    if EXCHANGE_WRITE_TOKEN:
        headers["Authorization"] = f"Bearer {EXCHANGE_WRITE_TOKEN}"

    url = f"{EXCHANGE_V3_ORIGIN.rstrip('/')}/put/{rel_path}"

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                url,
                content=data,
                headers=headers,
                timeout=30.0,
            )
    except httpx.ConnectError as exc:
        return {
            "status": "error",
            "error": "connection_refused",
            "detail": (
                f"Cannot reach Exchange v3 origin at {EXCHANGE_V3_ORIGIN}. "
                f"Is the origin running? ({exc})"
            ),
        }
    except httpx.HTTPError as exc:
        return {
            "status": "error",
            "error": "http_error",
            "detail": str(exc),
        }

    try:
        payload = resp.json()
    except Exception:
        payload = {"raw": resp.text[:300]}

    if resp.status_code in (200, 201):
        return {
            "status": "published",
            "path": rel_path,
            "size": len(data),
            "sha256": digest,
            "origin_status": resp.status_code,
            "origin": payload,
        }
    if resp.status_code == 401:
        return {
            "status": "error",
            "error": "unauthorized",
            "detail": "Exchange v3 origin rejected the write token.",
        }
    if resp.status_code == 428:
        return {
            "status": "error",
            "error": "checksum_required",
            "detail": "Origin requires X-Omega-SHA256 on publish.",
        }
    if resp.status_code == 422:
        return {
            "status": "error",
            "error": "checksum_mismatch",
            "detail": payload.get("detail", "Bytes do not match declared sha256."),
        }
    if resp.status_code == 503:
        return {
            "status": "error",
            "error": "writes_disabled",
            "detail": "Exchange v3 origin is read-only (no write token configured).",
        }
    return {
        "status": "error",
        "error": f"http_{resp.status_code}",
        "detail": payload.get("detail", f"Unexpected HTTP {resp.status_code}"),
    }


# ════════════════════════════════════════════════════════════════════════════════
# Legacy tool functions (NOT @mcp.tool() — not on live Hub surface)
# ════════════════════════════════════════════════════════════════════════════════

def _build_payload_ref(direction: str, subdir: str, filename: str) -> str:
    """Build a payload reference for handoff integration.

    Format: exchange://{direction}/{subdir}/{filename}
    """
    if subdir:
        return f"exchange://{direction}/{subdir}/{filename}"
    return f"exchange://{direction}/{filename}"


async def exchange_put(
    filename: str,
    content: str,
    subdir: str = "",
    direction: str = "outbound",
) -> str:
    """Write a file to an Exchange directory.

    P0-3: Routes through _publish_v3() → Exchange v3 origin instead of
    direct filesystem writes. The file is published to the origin at
    <direction>/<subdir>/<filename>.

    Args:
        filename: Name of the file to write
        content: File content as string
        subdir: Optional subdirectory under the exchange directory
        direction: "outbound" (n0-to-n1) or "inbound" (n1-to-n0)

    Returns:
        JSON string with publish result.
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

    # Build the relative path for v3 publishing
    if subdir:
        rel_path = f"{target_dir.name}/{subdir}/{filename}"
    else:
        rel_path = f"{target_dir.name}/{filename}"

    data = content.encode("utf-8")
    result = await _publish_v3(rel_path, data)

    if result["status"] != "published":
        return json.dumps(result, indent=2)

    # Build payload reference for handoff integration
    payload_ref = _build_payload_ref(direction, subdir, filename)

    structured = {
        "status": "written",
        "path": rel_path,
        "size_bytes": result["size"],
        "sha256": result["sha256"],
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "direction": direction,
        "payload_ref": payload_ref,
        "payload_bytes": result["size"],
        "payload_sha256": result["sha256"],
        "origin": result.get("origin"),
    }

    return json.dumps(structured, indent=2)


async def exchange_get(
    filename: str,
    subdir: str = "",
    direction: str = "inbound",
) -> str:
    """Read a file from an Exchange directory.

    Read-only: reads from the local filesystem. For Exchange v3 origin reads,
    use GET /<path> on the origin directly.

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


async def exchange_list(
    direction: str = "inbound",
    subdir: str = "",
    recursive: bool = False,
) -> str:
    """List files in an Exchange directory.

    Read-only: lists from the local filesystem.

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


async def exchange_manifest(
    direction: str = "outbound",
    subdir: str = "",
) -> str:
    """Generate or read manifest.json for an Exchange directory.

    Read-only: generates a manifest from the local filesystem. Does NOT write
    manifest.json to disk (I1: One manifest author — the Exchange server is
    the sole manifest author).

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

    # Generate manifest from filesystem (read-only, no disk write)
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
        "note": "Read-only manifest from local filesystem. Use Exchange v3 origin /manifest.json for canonical manifest.",
    }

    structured = {
        "status": "generated",
        "manifest": manifest,
    }

    return json.dumps(structured, indent=2)


async def exchange_sync(
    direction: str = "inbound",
    subdir: str = "",
) -> str:
    """Verify sync state by comparing local manifest with remote (if available).

    Read-only: verifies against the local filesystem manifest.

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

    if direction == "outbound":
        # Generate our manifest for remote to verify (read-only)
        return await exchange_manifest("outbound", subdir)

    # direction == "inbound" - verify local files exist
    if not target_dir.exists():
        structured = {
            "status": "no_manifest",
            "direction": "inbound",
            "path": str(target_dir.relative_to(EXCHANGE_ROOT)),
            "message": "Inbound directory not found.",
        }
        return json.dumps(structured, indent=2)

    # List local files and their hashes
    files = []
    for path in target_dir.rglob("*"):
        if path.is_file() and path.name != "manifest.json":
            stat = path.stat()
            file_hash = await _sha256_file_async(path)
            files.append({
                "path": str(path.relative_to(target_dir)),
                "size_bytes": stat.st_size,
                "sha256": file_hash,
            })

    structured = {
        "status": "listed",
        "direction": "inbound",
        "path": str(target_dir.relative_to(EXCHANGE_ROOT)),
        "file_count": len(files),
        "files": files,
        "note": "Read-only local sync state. Use Exchange v3 origin /manifest.json?prefix=<dir>/ for canonical remote manifest.",
    }

    return json.dumps(structured, indent=2)


async def exchange_well_merge(
    well_file: str = "well-merge.jsonl",
    subdir: str = "well",
) -> str:
    """Perform Well union-merge by record_id (P-KNOW protocol).

    Reads inbound well-merge.jsonl, merges with local well by record_id
    (union: keep latest by timestamp), writes merged result to outbound
    via _publish_v3.

    Args:
        well_file: Name of the well file (default: well-merge.jsonl)
        subdir: Subdirectory for well files (default: well)

    Returns:
        JSON string with merge statistics
    """
    _ensure_dirs()

    inbound_well = INBOUND_DIR / subdir / well_file
    outbound_well_rel = f"{OUTBOUND_DIR.name}/{subdir}/{well_file}"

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
    outbound_well = OUTBOUND_DIR / subdir / well_file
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

    # Write merged well via _publish_v3 (P0-3: no direct filesystem write)
    merged_text = "\n".join(json.dumps(record) for record in merged.values()) + "\n"
    result = await _publish_v3(outbound_well_rel, merged_text.encode("utf-8"))

    if result["status"] != "published":
        return json.dumps({
            "status": "error",
            "error": "publish_failed",
            "detail": result.get("detail", "Unknown publish error"),
            "inbound_records": len(inbound_records),
            "local_records": len(local_records),
            "merged_records": len(merged),
        }, indent=2)

    structured = {
        "status": "merged",
        "inbound_records": len(inbound_records),
        "local_records": len(local_records),
        "merged_records": len(merged),
        "added_from_inbound": len([r for r in merged.values() if r in inbound_records.values() and r not in local_records.values()]),
        "updated_from_inbound": len([r for r in merged.values() if r in inbound_records.values() and r in local_records.values()]),
        "outbound_path": outbound_well_rel,
        "origin": result.get("origin"),
    }

    return json.dumps(structured, indent=2)


async def exchange_state_manifest(
    direction: str = "outbound",
) -> str:
    """Generate state-manifest.json (P-STATE protocol).

    Read-only: creates a manifest of ALL tracked files on Exchange with sha256
    hashes. Does NOT write state-manifest.json to disk.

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
        "note": "Read-only state manifest from local filesystem. Use Exchange v3 origin /manifest.json for canonical manifest.",
    }

    structured = {
        "status": "generated",
        "manifest": manifest,
    }

    return json.dumps(structured, indent=2)
