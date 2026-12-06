#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Xoe-NovAi
#
# SPDX-License-Identifier: Apache-2.0
#
# omega_exchange_server.py — the federation Exchange origin (v3).
#
# WHY THIS EXISTS — the false-success bug (Carmack, verified by execution):
#   The old origin returned a 48-byte ASCII body to some clients:
#       $ curl -o /tmp/tail.zip http://100.x.x.x:8019/<artifact>
#       /tmp/tail.zip: ASCII text, 48 bytes
#   `curl -o` writes an error body to disk indistinguishably from a successful
#   download. A receiver that skips manifest verification writes a 48-byte "zip",
#   believes the transfer worked, and fails much later at `unzip` — far from the
#   cause. That is a false success on the exact channel the manifest rule exists
#   to protect.
#
# IMPORTANT, AND NOT FIXABLE HERE:
#   That 48-byte body is emitted by TAILSCALED's TLS terminator (Go net/http),
#   not by this service. Proven by the journal line:
#       http: TLS handshake error from 100.x.x.x:PORT:
#             client sent an HTTP request to an HTTPS server
#   The plaintext request never reaches this origin, so NO origin change can
#   suppress that specific response. What this service does is make it
#   UNMISTAKABLE and UNMISTAKABLY-WRONG for a well-behaved client:
#     1. a manifest (path, size, sha256, content-type) served alongside every
#        artifact, so a client can verify BEFORE accepting bytes;
#     2. every error is a JSON envelope tagged `X-Omega-Error: 1`, never a bare
#        body, so an error can never be parsed as a payload;
#     3. a real access log, because "did the pull work?" must be answerable.
#   See docs/operations/EXCHANGE_PIPE_RUNBOOK.md for the exact URL form.
#
# v3 (2026-12-04) — the failure this version exists to remove:
#   The Exchange failed in production three times, and every failure was the same
#   shape: a component reported success while the state it claimed to guarantee
#   was false.
#     (a) NO PUBLISH PATH. GET/HEAD only, so "N1 publishes to N0" was not
#         expressible. N0 built a shared filesystem; N1 built an HTTP origin; the
#         two never met. Fixed by POST /put/<path> (I2).
#     (b) TWO MANIFESTS, TWO SCHEMAS. The server generated /manifest.json
#         (entries[], count). A separate script hand-wrote <dir>/manifest.json
#         (files[], file_count, direction). The directory manifest went stale at
#         58 entries while the root had 469, and N0's intake reads the directory
#         one. A second source of truth is a defect, not a feature. Fixed by I1:
#         this module is the only manifest author; directory manifests are derived
#         views stamped with the hash they came from.
#     (c) VERIFICATION ONLY ON WRITE. sha256 was asserted when a file was placed
#         and never when it was read, so drift was silent. Fixed by I3.
#
# INVARIANTS (each one is falsifiable, and tests/ drives each into FAIL):
#   I1  One manifest author. Per-directory views are ?prefix= on the same code
#       path. Derived on-disk manifests carry `manifest_sha256` and
#       `generated_by`, and never list themselves.
#   I2  One publish path. POST /put and the `put` CLI call the same function.
#       sha256 is asserted ON WRITE from a client-supplied header; a mismatch is
#       422, never a silent write. Atomic (temp + os.replace). Idempotent:
#       identical bytes return {"status":"unchanged"}.
#   I3  Verifiable on read. Every file response carries X-Omega-SHA256, and
#       GET /verify/<path> answers match / drift / unlisted / missing without
#       transferring the body.
#   I4  Incremental pull. ?prefix=, ?since=, ?limit=, ?offset= plus a cheap
#       GET /state, so a 10-minute poller does not re-hash the whole tree.
#       The manifest carries its own sha256.
#   I5  Cheap honest health. /healthz never walks or hashes the tree. Liveness
#       and manifest are different questions and must not share a cost profile.
#   I6  Writes are default-deny. Unset OMEGA_EXCHANGE_WRITE_TOKEN means 503 with
#       a reason, not an open write surface on a tailnet.
#
# MANDATES
#   M1  — AnyIO only. This module MUST NOT `import asyncio`. Blocking work runs
#         through `anyio.to_thread.run_sync`.
#   M23 — Failure integrity: refuse ambiguous requests loudly rather than
#         degrading quietly.
#   M7  — Local-first, no egress. Binds loopback only; Tailscale Serve fronts it.

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import Any, Iterable

import anyio
import uvicorn
from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

# ── Configuration ────────────────────────────────────────────────────────────
ROOT = Path(os.environ.get("OMEGA_EXCHANGE_ROOT", "/home/arcana-novai/exchange"))
HOST = os.environ.get("OMEGA_EXCHANGE_HOST", "127.0.0.1")
PORT = int(os.environ.get("OMEGA_EXCHANGE_PORT", "8019"))

# I6 — writes are default-deny. An empty token is not "no auth required"; it is
# "this origin is read-only", and it says so with a 503.
WRITE_TOKEN = os.environ.get("OMEGA_EXCHANGE_WRITE_TOKEN", "").strip()

# A publish that would need more RAM than this is refused rather than buffered.
# 64 MiB covers every document, bundle and wheel we exchange; the cap is loud.
MAX_PUT_BYTES = int(os.environ.get("OMEGA_EXCHANGE_MAX_PUT_BYTES", str(64 * 1024 * 1024)))

# Never bind a wildcard address. The tailnet boundary is Tailscale Serve, which
# applies the packet filter. Binding 0.0.0.0 here would put this on the LAN —
# exactly the class of defect `make check-lan-exposure` exists to catch.
if HOST not in ("127.0.0.1", "::1", "localhost"):
    print(
        f"FATAL: refusing to bind non-loopback host {HOST!r}. "
        "The exchange origin is loopback-only by mandate; Tailscale Serve "
        "provides the tailnet boundary.",
        file=sys.stderr,
    )
    raise SystemExit(2)

ERROR_HEADER = "X-Omega-Error"
SERVICE_NAME = "omega-exchange/3.0"
SCHEMA_VERSION = 3

# Staging prefix for atomic writes. The temp file is created in the TARGET's own
# directory, so os.replace() is guaranteed to stay on one filesystem (a
# cross-device rename fails, and a copy-then-rename is not atomic). Every scan
# skips this prefix, so a half-written file can never be published as an entry.
TMP_PREFIX = ".omega-tmp-"

# Publish ledger. This is the ONLY thing that can make "verify on read" mean
# something: a manifest rebuilt from disk at verify time will always agree with
# disk, so comparing the two proves nothing. The promise has to be written down
# at publish time and never recomputed.
#
# It is also the storage-time provenance the memory-security literature says
# cannot be retrofitted: who published what, when, with which digest.
LEDGER_DIR = ".exchange"
LEDGER_NAME = "publish-ledger.jsonl"


# ── Structured access log ─────────────────────────────────────────────────────
# One line per request, JSON, to stdout -> systemd journal.
# Fields: ts (UTC, explicit +00:00), method, path, status, bytes, client_ip,
#         user_agent, duration_ms, note.
#
# The previous `python3 -m http.server` origin wrote NO access log at all, which
# is why we could assert "the log has never shown a hit from N1" about a log that
# did not exist. A successful pull and a failed pull were indistinguishable. This
# is the falsifiability requirement: without it, "did it work?" is unanswerable
# and the same conversation repeats.
def access_log(**fields: Any) -> None:
    payload = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "service": SERVICE_NAME,
    }
    payload.update(fields)
    sys.stdout.write(json.dumps(payload, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def error_envelope(
    status: int, reason: str, detail: str, /, **extra: Any
) -> JSONResponse:
    """A machine-readable error. Never a bare body.

    The `X-Omega-Error: 1` header is the cheap client-side check: a client that
    downloaded this file can tell, without parsing, that it is not a payload.

    The three leading parameters are POSITIONAL-ONLY on purpose. A publish result
    legitimately carries keys called `detail`, `status` and `error`; without the
    `/`, forwarding one of those as a keyword raises TypeError inside the error
    path — which converts a clean 422 into a 500 at exactly the moment the client
    most needs a precise answer. Envelope fields win over duplicates.
    """
    body = {
        "error": reason,
        "detail": detail,
        "status": status,
        "service": SERVICE_NAME,
        "verification_required": True,
        "hint": (
            "This is an error envelope, not an artifact. Do not treat these bytes "
            "as a payload. Fetch /manifest.json and verify size + sha256 before "
            "accepting any download."
        ),
    }
    for key, value in extra.items():
        body.setdefault(key, value)
    return JSONResponse(
        body,
        status_code=status,
        headers={ERROR_HEADER: "1", "Cache-Control": "no-store"},
    )


# ── Node identity ────────────────────────────────────────────────────────────
# Hardcoding N0 here made N1's manifest point clients at N0 -- a FALSE SUCCESS on
# the one channel whose only defence is the manifest (doom_guy, 2026-10-01).
NODE_NAME = os.environ.get("OMEGA_NODE_NAME", "n0")
NODE_HOST = os.environ.get("OMEGA_NODE_HOST", "n0.tailnet.ts.net")
NODE_PORT = os.environ.get("OMEGA_EXCHANGE_PORT", "8019")
NODE_IP = os.environ.get("OMEGA_NODE_IP", "100.x.x.x")
SELF_URL_FORM = f"https://{NODE_HOST}:{NODE_PORT}/<path>"
SELF_IP_URL_FORM = f"http://{NODE_IP}:{NODE_PORT}/<path>"


# ── Hashing ──────────────────────────────────────────────────────────────────
# Per-file sha256 cache keyed by (path, size, mtime_ns). This is what makes the
# manifest cache worth having: a manifest rebuild re-hashes ONLY the files that
# changed, instead of the whole tree. The v2 cache computed every hash and then
# threw the result away when the key matched — all of the cost, none of the
# benefit, plus a stale-return hazard.
_hash_cache: dict[tuple[str, int, int], str] = {}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256(path: Path, *, cached: bool = True) -> str:
    st = path.stat()
    # ctime_ns and inode are part of the key on purpose: mtime+size cannot see a
    # same-size rewrite whose mtime was restored (`os.utime`, `shutil.copy2`).
    # ctime advances on any inode change and cannot be set backwards.
    key = (str(path), st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino)
    if cached:
        hit = _hash_cache.get(key)
        if hit is not None:
            return hit
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 256), b""):
            h.update(chunk)
    digest = h.hexdigest()
    if cached:
        _hash_cache[key] = digest
    return digest


def _guess_type(name: str) -> str:
    ext = os.path.splitext(name)[1].lower()
    return {
        ".zip": "application/zip",
        ".json": "application/json",
        ".sha256": "text/plain; charset=utf-8",
        ".md": "text/markdown; charset=utf-8",
        ".yaml": "application/yaml",
        ".yml": "application/yaml",
        ".txt": "text/plain; charset=utf-8",
        ".tgz": "application/gzip",
        ".tar": "application/x-tar",
    }.get(ext, "application/octet-stream")


# ── Scanning ─────────────────────────────────────────────────────────────────
def _scan(root: Path) -> list[tuple[str, int, int, int, int]]:
    """Stat-only walk: (rel_path, size, mtime_ns, ctime_ns, inode). No hashing.

    This is the cheap primitive behind /state and the manifest cache key. It is
    also the honest unit for "did anything change": mtime alone misses a rewrite
    that restores the timestamp, so ctime and the inode are included.
    """
    out: list[tuple[str, int, int, int, int]] = []
    if not root.exists():
        return out
    for path in root.rglob("*"):
        if path.is_file():
            if path.name.startswith(TMP_PREFIX):
                continue
            rel = path.relative_to(root).as_posix()
            # The ledger is service state, not an artifact.
            top = rel.split("/", 1)[0]
            if top == LEDGER_DIR:
                continue
            # The server's own install location (the unit runs with --app-dir
            # $ROOT/scripts). It is not a published artifact channel; serving or
            # scanning it leaks/exposes the service implementation and, worse,
            # makes restarts look like content changes. N0 hardened this; match.
            if top == "scripts":
                continue
            # Python bytecode is a build artifact of the service itself.
            if "__pycache__" in rel or rel.endswith((".pyc", ".pyo")):
                continue
            try:
                st = path.stat()
            except OSError:
                continue
            out.append(
                (
                    rel,
                    st.st_size,
                    st.st_mtime_ns,
                    st.st_ctime_ns,
                    st.st_ino,
                )
            )
    out.sort()
    return out


def _fingerprint(scan: list[tuple[str, int, int, int, int]]) -> str:
    h = hashlib.sha256()
    for rel, size, mtime_ns, ctime_ns, ino in scan:
        h.update(f"{rel}\0{size}\0{mtime_ns}\0{ctime_ns}\0{ino}\n".encode("utf-8"))
    return h.hexdigest()


# ── Manifest (I1: the single author) ─────────────────────────────────────────
# Bounded so a pathological directory cannot grow this without limit — but the
# bound is REPORTED (`truncated: true`), never silent. v2 did `break` and left the
# client to guess.
MANIFEST_MAX_ENTRIES = int(os.environ.get("OMEGA_EXCHANGE_MAX_ENTRIES", "20000"))

_manifest_cache: dict[str, Any] = {
    "key": None,
    "entries": [],
    "truncated": False,
    "scanned": 0,
    "unlisted": 0,
}


def _ledger_stamp(root: Path) -> tuple[int, int, int]:
    """(size, mtime_ns, inode) of the ledger, for the manifest cache key.

    The manifest is now a function of disk AND ledger, so a cache keyed on disk
    alone would serve a stale entry list after a publish that changed only the
    ledger (which is every idempotent re-publish).
    """
    try:
        st = _ledger_path(root).stat()
    except OSError:
        return (0, 0, 0)
    return (st.st_size, st.st_mtime_ns, st.st_ino)


def _build_manifest(root: Path | None = None, *, use_cache: bool = True) -> list[dict[str, Any]]:
    """Return the canonical entry list: files on disk that were PUBLISHED.

    Cache key = fingerprint of every (path, size, mtime_ns, ctime_ns, inode) plus
    the ledger's own stamp. Strictly stronger than v2's (max_mtime, count): it
    catches a same-size rewrite, a put that preserves an older mtime (which
    `shutil.copy2` does), and a publish that changed only the ledger.

    Files present on disk with no publish record are deliberately EXCLUDED. A
    manifest is an advertisement: it tells a peer "these bytes are mine and you
    may rely on them". Listing an artifact that was never published would hand a
    peer a file that `verify` then refuses — the manifest and the ledger
    disagreeing is precisely the class of defect this rewrite exists to remove.
    The count of such files is reported by /state as `unlisted_on_disk`.
    """
    target_root = root or ROOT
    scan = _scan(target_root)
    key = _fingerprint(scan) + ":" + repr(_ledger_stamp(target_root))

    if use_cache and _manifest_cache.get("key") == key:
        return _manifest_cache["entries"]

    published = _ledger_index(target_root)

    entries: list[dict[str, Any]] = []
    for rel, size, mtime_ns, _ctime_ns, _ino in scan:
        if rel not in published:
            continue
        if len(entries) >= MANIFEST_MAX_ENTRIES:
            break
        path = target_root / rel
        entries.append(
            {
                "path": rel,
                "size": size,
                "sha256": _sha256(path),
                "content_type": _guess_type(path.name),
                "modified_utc": datetime.fromtimestamp(
                    mtime_ns / 1e9, timezone.utc
                ).isoformat(timespec="seconds"),
            }
        )

    # Drop hash-cache rows for files that no longer exist, so the cache cannot
    # grow without bound across a long-lived process.
    live = {str(target_root / row[0]) for row in scan}
    for stale in [k for k in _hash_cache if k[0] not in live]:
        del _hash_cache[stale]

    # Truncation is a fact about the scan, so it is recorded whether or not the
    # entry list itself is cached. A client must be able to tell "this is all of
    # it" from "this is as much as I will show you".
    _manifest_cache["truncated"] = len(entries) < len(scan)
    _manifest_cache["scanned"] = len(scan)
    _manifest_cache["unlisted"] = len(scan) - len(entries) if not _manifest_cache["truncated"] else 0

    if use_cache:
        _manifest_cache["key"] = key
        _manifest_cache["entries"] = entries
    return entries


def _entries_digest(entries: Iterable[dict[str, Any]]) -> str:
    """sha256 over the canonical form of an entry list.

    A peer compares this instead of comparing manifests field by field. It is the
    one number that says "we are looking at the same artifact set".
    """
    h = hashlib.sha256()
    for e in sorted(entries, key=lambda x: x["path"]):
        h.update(f"{e['path']}\0{e['size']}\0{e['sha256']}\n".encode("utf-8"))
    return h.hexdigest()


def _parse_ts(value: str) -> datetime:
    """Parse an ISO-8601 instant, accepting a trailing Z.

    Raises ValueError on garbage so the caller can answer 400 — M23: an
    unparseable filter must not silently match everything or nothing.
    """
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def build_manifest_payload(
    root: Path | None = None,
    *,
    prefix: str | None = None,
    since: str | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> dict[str, Any]:
    """The manifest body. Pure enough to test without a socket (I1/I4).

    `count` is the number of entries in THIS response, preserving the v2 contract
    that existing clients already read. `total` is how many matched before
    pagination, so a puller can tell "that's all" from "there's more".
    """
    entries = _build_manifest(root)

    if prefix:
        norm = prefix.lstrip("/")
        if not norm.endswith("/"):
            norm += "/"
        entries = [e for e in entries if e["path"].startswith(norm)]

    if since:
        cutoff = _parse_ts(since)
        entries = [
            e
            for e in entries
            if _parse_ts(e["modified_utc"]) >= cutoff
        ]

    total = len(entries)
    start = max(0, int(offset))
    page = entries[start:]
    if limit is not None:
        page = page[: max(0, int(limit))]

    next_offset = start + len(page)
    return {
        "service": SERVICE_NAME,
        "schema_version": SCHEMA_VERSION,
        "root": str(root or ROOT),
        "served_by": f"{NODE_NAME} ({NODE_HOST}:{NODE_PORT})",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "count": len(page),
        "total": total,
        "offset": start,
        "next_offset": next_offset if next_offset < total else None,
        "prefix": prefix,
        "since": since,
        "manifest_sha256": _entries_digest(page),
        "truncated": _manifest_cache.get("truncated", False),
        "scanned_entries": _manifest_cache.get("scanned", total),
        "how_to_verify": (
            "For each entry: download the file, then assert its byte length equals "
            "'size' and sha256sum equals 'sha256'. If either differs, the transfer "
            "failed — do not use the file. GET /verify/<path> answers the same "
            "question without transferring the body."
        ),
        "url_form": f"{SELF_URL_FORM}  (HTTPS ONLY)",
        "broken_url_form": (
            f"{SELF_IP_URL_FORM} is BROKEN: the tailnet IP speaks "
            "HTTPS. A plain-HTTP request is rejected by Tailscale with a 48-byte "
            "ASCII body that curl -o writes to disk like a successful download."
        ),
        "entries": page,
    }


def _direction_for(prefix: str) -> str:
    """Node-relative direction for a directory, derived — never hand-written.

    `direction` was a stored field in v2, which is why it could disagree with
    reality. It is a function of the directory name and the node serving it:
    `<me>-to-<peer>` is outbound, `<peer>-to-<me>` is inbound.
    """
    norm = prefix.strip("/")
    if norm.startswith(f"{NODE_NAME}-to-"):
        return "outbound"
    if norm.endswith(f"-to-{NODE_NAME}"):
        return "inbound"
    return "unknown"


def _dir_manifest_body(entries: list[dict[str, Any]], prefix: str) -> dict[str, Any]:
    """The v2-compatible directory manifest, derived from the canonical entries.

    Field names are kept (`files`, `file_count`, `size_bytes`, `direction`,
    `base_path`) because N0's intake reads them. The additions are the proof that
    this file is derived, not authored: `schema_version`, `generated_by`,
    `source`, and `manifest_sha256`.
    """
    norm = prefix.strip("/")
    files = [
        {
            "path": e["path"][len(norm) + 1 :] if e["path"].startswith(norm + "/") else e["path"],
            "size_bytes": e["size"],
            "sha256": e["sha256"],
            "modified_utc": e["modified_utc"],
        }
        for e in entries
        if e["path"].startswith(norm + "/") and e["path"] != f"{norm}/manifest.json"
    ]
    files.sort(key=lambda f: f["path"])
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generated_by": SERVICE_NAME,
        "direction": _direction_for(norm),
        "base_path": norm,
        "source": f"/manifest.json?prefix={norm}/",
        "manifest_sha256": _entries_digest(
            [
                {
                    "path": f["path"],
                    "size": f["size_bytes"],
                    "sha256": f["sha256"],
                }
                for f in files
            ]
        ),
        "file_count": len(files),
        "total_bytes": sum(f["size_bytes"] for f in files),
        "files": files,
    }


def _channel_dirs(entries: list[dict[str, Any]]) -> list[str]:
    """Top-level exchange channels: `<a>-to-<b>` directories only.

    Deliberately NOT every subdirectory. A payload bundle may contain hundreds of
    nested folders, and stamping a manifest.json into each of them would (a) add
    noise to the artifact set and (b) risk overwriting a manifest that belongs to
    the payload rather than to the Exchange. The Exchange contract has exactly one
    manifest concept per channel, at the channel root.
    """
    return sorted(
        {
            e["path"].split("/", 1)[0]
            for e in entries
            if "/" in e["path"] and "-to-" in e["path"].split("/", 1)[0]
        }
    )


def write_dir_manifests(root: Path | None = None) -> list[str]:
    """Regenerate every derived `<channel>/manifest.json` from the canonical entries.

    This is the fix for (b): the directory manifest can no longer go stale,
    because it is written by the same function that serves HTTP and stamped with
    the digest of the entries it came from.
    """
    target_root = root or ROOT
    entries = _build_manifest(target_root, use_cache=False)

    written: list[str] = []
    for d in _channel_dirs(entries):
        body = _dir_manifest_body(entries, d)
        target = target_root / d / "manifest.json"
        payload = json.dumps(body, indent=2).encode("utf-8") + b"\n"
        _atomic_write_bytes(target, payload)
        # Record the derived file too. Invariant: everything on disk has a publish
        # record, so /verify never has to special-case service-generated files.
        _ledger_append(
            target_root,
            f"{d}/manifest.json",
            len(payload),
            _sha256_bytes(payload),
            "derived",
        )
        written.append(f"{d}/manifest.json")
    return written


# ── Publish ledger (what makes I3 mean anything) ──────────────────────────────
def _ledger_path(root: Path) -> Path:
    return root / LEDGER_DIR / LEDGER_NAME


def _ledger_append(root: Path, rel: str, size: int, sha256: str, action: str) -> None:
    """Record a publish. Append-only; corrections are new lines, never edits.

    Append-only is deliberate: a log you can rewrite is not evidence. The latest
    line for a path wins, so a re-publish supersedes the previous record without
    destroying it.
    """
    path = _ledger_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "path": rel,
        "size": size,
        "sha256": sha256,
        "action": action,
        "node": NODE_NAME,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, separators=(",", ":")) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _ledger_index(root: Path) -> dict[str, dict[str, Any]]:
    """Latest record per path. A malformed line is skipped, not fatal — but it is
    also not allowed to silently become a record."""
    path = _ledger_path(root)
    index: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return index
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            rel = row.get("path")
            if isinstance(rel, str):
                index[rel] = row
    return index


def ledger_bootstrap(root: Path | None = None) -> int:
    """Record the current tree as the baseline. Run once at deploy.

    Without this, every pre-existing artifact would verify as `unlisted` — which
    is honest but useless. Bootstrap says: "these bytes are what we shipped",
    and from then on any change is either a publish (recorded) or drift.

    Deliberately scans DISK, not the manifest: the manifest is filtered by the
    ledger, so asking it what to bootstrap would be circular and would record
    nothing on a fresh root.
    """
    target_root = root or ROOT
    scan = _scan(target_root)
    known = _ledger_index(target_root)
    added = 0
    for rel, size, _mtime_ns, _ctime_ns, _ino in scan:
        # Never overwrite an existing record. A path already in the ledger whose
        # bytes have changed is DRIFT, and blessing it here would launder exactly
        # the condition /verify exists to expose.
        if rel in known:
            continue
        _ledger_append(target_root, rel, size, _sha256(target_root / rel), "bootstrap")
        added += 1
    # The ledger just changed; the manifest must not serve its pre-bootstrap view.
    _manifest_cache["key"] = None
    return added


# ── Atomic write (I2) ────────────────────────────────────────────────────────
def _atomic_write_bytes(target: Path, data: bytes) -> None:
    """Write via a same-directory temp file + os.replace.

    A reader never sees a partial file. os.replace is atomic only within one
    filesystem, which is why the temp file lives beside the target rather than in
    /tmp.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f"{TMP_PREFIX}{uuid.uuid4().hex}"
    try:
        with tmp.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    except BaseException:
        # Never leave staging litter behind on failure.
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    # Durability of the rename itself, not just the bytes.
    try:
        dfd = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


# ── Path safety ──────────────────────────────────────────────────────────────
def _safe_resolve(rel_path: str) -> Path | None:
    """Resolve a request path inside ROOT, or None if it escapes.

    Rejects traversal (`..`), absolute paths, and symlinks that leave the root.
    """
    if not rel_path or rel_path in (".", "/"):
        return None
    if rel_path.startswith("/"):
        rel_path = rel_path.lstrip("/")
    candidate = (ROOT / rel_path).resolve()
    try:
        candidate.relative_to(ROOT.resolve())
    except ValueError:
        return None
    return candidate


# ── Publish (I2) ─────────────────────────────────────────────────────────────
def put_bytes(
    rel_path: str,
    data: bytes,
    expected_sha256: str | None,
    *,
    root: Path | None = None,
) -> tuple[int, dict[str, Any]]:
    """Publish one artifact. The HTTP route and the CLI both call THIS.

    Returns (status, body). Rules, in order, and each one is a test:
      * no expected sha256            -> 428 (we do not accept unverifiable writes)
      * bytes do not match            -> 422 (never a silent write)
      * identical bytes already there -> 200 unchanged (idempotent re-publish)
      * otherwise                     -> 201 created / updated
      * post-write re-read mismatch   -> 500 integrity_failure (we do not trust
                                         a write we have not read back)
    """
    target_root = root or ROOT

    if not expected_sha256:
        return 428, {
            "error": "checksum_required",
            "detail": (
                "X-Omega-SHA256 is required on publish. An artifact that cannot be "
                "verified on write is exactly what this origin refuses to store."
            ),
        }

    actual = _sha256_bytes(data)
    if not hmac.compare_digest(expected_sha256.strip().lower(), actual):
        return 422, {
            "error": "checksum_mismatch",
            "detail": "Bytes do not match X-Omega-SHA256. Nothing was written.",
            "expected": expected_sha256.strip().lower(),
            "actual": actual,
            "bytes_received": len(data),
        }

    # Resolve against the requested root, not the module-global ROOT, so tests
    # and the CLI can operate on a sandbox without touching production.
    rel = rel_path.lstrip("/")
    if not rel or rel in (".", "/"):
        return 422, {"error": "invalid_path", "detail": "A path is required."}
    candidate = (target_root / rel).resolve()
    try:
        candidate.relative_to(target_root.resolve())
    except ValueError:
        return 422, {
            "error": "path_escape",
            "detail": f"{rel_path!r} resolves outside the exchange root. Refused.",
        }

    status_word = "created"
    if candidate.exists() and candidate.is_file():
        existing = _sha256(candidate)
        if existing == actual:
            # The bytes are already right, but the PROMISE may not be recorded.
            # An `unchanged` publish that skipped the ledger would leave a file
            # that /verify can never call `match` — the artifact would exist and
            # be served while being permanently unverifiable.
            _ledger_append(target_root, rel, len(data), actual, "unchanged")
            return 200, {
                "status": "unchanged",
                "path": rel,
                "size": len(data),
                "sha256": actual,
                "url": f"{SELF_URL_FORM.replace('<path>', rel)}",
                "note": "Identical bytes already present; nothing was written.",
            }
        status_word = "updated"

    _atomic_write_bytes(candidate, data)

    # Read back. A write we have not read back is a claim, not a fact.
    if _sha256(candidate, cached=False) != actual:
        return 500, {
            "error": "integrity_failure",
            "detail": "Post-write read-back did not match. The artifact is not trustworthy.",
            "path": rel,
            "expected": actual,
        }

    # Record the promise. Verify-on-read compares against this line, so it must be
    # written after the bytes are durable and read back.
    _ledger_append(target_root, rel, len(data), actual, status_word)

    return 201, {
        "status": status_word,
        "path": rel,
        "size": len(data),
        "sha256": actual,
        "url": f"{SELF_URL_FORM.replace('<path>', rel)}",
        "verify": f"/verify/{rel}",
    }


# ── Verify on read (I3) ──────────────────────────────────────────────────────
def verify_path(rel_path: str, *, root: Path | None = None) -> tuple[int, dict[str, Any]]:
    """Answer "is the byte stream on disk still the one that was published?"

    Statuses: match (200), drift (409), unlisted (409), missing (404).
    `unlisted` is a distinct state on purpose: a file with no publish record is
    not "fine", it is unpublishable — it arrived by some path this origin does
    not control.

    The comparison is against the LEDGER, never against a manifest rebuilt from
    disk. Rebuilding would make the check trivially true: the manifest would be
    derived from the very bytes it is supposed to be judging.
    """
    target_root = root or ROOT
    rel = rel_path.lstrip("/")
    candidate = (target_root / rel).resolve()
    try:
        candidate.relative_to(target_root.resolve())
    except ValueError:
        return 422, {"error": "path_escape", "detail": f"{rel_path!r} is outside the root."}

    if not candidate.exists() or not candidate.is_file():
        return 404, {"status": "missing", "path": rel}

    on_disk = _sha256(candidate, cached=False)
    size_on_disk = candidate.stat().st_size
    record = _ledger_index(target_root).get(rel)

    if record is None:
        return 409, {
            "status": "unlisted",
            "path": rel,
            "sha256_on_disk": on_disk,
            "detail": (
                "No publish record for this path. Either it was never published "
                "through /put (or `put` CLI), or the ledger predates it — run "
                "`ledger-bootstrap` once at deploy to establish the baseline."
            ),
        }
    if record.get("sha256") != on_disk or record.get("size") != size_on_disk:
        return 409, {
            "status": "drift",
            "path": rel,
            "sha256_published": record.get("sha256"),
            "sha256_on_disk": on_disk,
            "size_published": record.get("size"),
            "size_on_disk": size_on_disk,
            "published_at": record.get("at"),
            "published_by": record.get("node"),
            "detail": "Bytes on disk differ from the published record.",
        }
    return 200, {
        "status": "match",
        "path": rel,
        "sha256": on_disk,
        "size": size_on_disk,
        "published_at": record.get("at"),
    }


# ── State (I4) ───────────────────────────────────────────────────────────────
def state_payload(root: Path | None = None) -> dict[str, Any]:
    """Cheap per-prefix summary: count, bytes, newest mtime. No hashing.

    A poller calls this first. If nothing changed, it does not fetch the manifest
    at all. O(files) stat calls, not O(bytes) reads.
    """
    target_root = root or ROOT
    scan = _scan(target_root)
    published = _ledger_index(target_root)
    buckets: dict[str, dict[str, Any]] = {}
    for rel, size, mtime_ns, _ctime_ns, _ino in scan:
        key = rel.split("/", 1)[0] if "/" in rel else "."
        b = buckets.setdefault(key, {"prefix": key, "count": 0, "bytes": 0, "latest_mtime_ns": 0})
        b["count"] += 1
        b["bytes"] += size
        b["latest_mtime_ns"] = max(b["latest_mtime_ns"], mtime_ns)
    for b in buckets.values():
        b["latest_utc"] = datetime.fromtimestamp(
            b["latest_mtime_ns"] / 1e9, timezone.utc
        ).isoformat(timespec="seconds")
        del b["latest_mtime_ns"]
    unlisted = [rel for rel, *_ in scan if rel not in published]
    return {
        "service": SERVICE_NAME,
        "schema_version": SCHEMA_VERSION,
        "served_by": f"{NODE_NAME} ({NODE_HOST}:{NODE_PORT})",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fingerprint": _fingerprint(scan),
        "total_files": len(scan),
        "published_files": len(scan) - len(unlisted),
        "unlisted_on_disk": len(unlisted),
        "unlisted_sample": unlisted[:10],
        "total_bytes": sum(row[1] for row in scan),
        "writable": bool(WRITE_TOKEN),
        "prefixes": sorted(buckets.values(), key=lambda b: b["prefix"]),
        "manifest": "/manifest.json",
    }


# ── Handlers ─────────────────────────────────────────────────────────────────
def _log(request: Any, method: str, path: str, status: int, nbytes: int, note: str = "") -> None:
    access_log(
        method=method,
        path=path,
        status=status,
        bytes=nbytes,
        client_ip=request.client.host if request.client else "-",
        user_agent=request.headers.get("user-agent", "-"),
        note=note or None,
    )


def _json_response(body: dict[str, Any], status: int = 200) -> Response:
    raw = json.dumps(body, indent=2).encode("utf-8")
    return Response(
        raw,
        status_code=status,
        media_type="application/json",
        headers={"Cache-Control": "no-store", "Content-Length": str(len(raw))},
    )


async def manifest(request: Any) -> Response:
    qp = request.query_params
    try:
        offset = int(qp.get("offset", "0"))
        limit = int(qp["limit"]) if "limit" in qp else None
    except ValueError:
        _log(request, request.method, "/manifest.json", 400, 0, "bad_query")
        return error_envelope(
            400, "bad_query", "offset and limit must be integers."
        )

    try:
        body = await anyio.to_thread.run_sync(
            lambda: build_manifest_payload(
                ROOT,
                prefix=qp.get("prefix"),
                since=qp.get("since"),
                offset=offset,
                limit=limit,
            )
        )
    except ValueError as exc:
        _log(request, request.method, "/manifest.json", 400, 0, "bad_since")
        return error_envelope(
            400,
            "bad_since",
            f"`since` is not an ISO-8601 instant: {exc}",
            expected="YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ",
        )

    raw = json.dumps(body, indent=2).encode("utf-8")
    _log(request, request.method, "/manifest.json", 200, len(raw), "manifest")
    return Response(
        raw,
        media_type="application/json",
        headers={
            "Cache-Control": "no-store",
            "Content-Length": str(len(raw)),
            # The manifest is content-addressed by its own entry digest, so a
            # client can use it as an ETag without a second round trip.
            "ETag": f'"{body["manifest_sha256"]}"',
            "X-Omega-Manifest-SHA256": body["manifest_sha256"],
        },
    )


async def state(request: Any) -> Response:
    body = await anyio.to_thread.run_sync(state_payload, ROOT)
    raw = json.dumps(body, indent=2).encode("utf-8")
    _log(request, request.method, "/state", 200, len(raw), "state")
    return Response(
        raw,
        media_type="application/json",
        headers={"Cache-Control": "no-store", "Content-Length": str(len(raw))},
    )


async def healthz(request: Any) -> Response:
    """I5 — liveness only. Deliberately does NOT walk or hash the tree.

    v2 aliased /healthz to `index`, so every health probe re-hashed every
    artifact. A probe must be O(1); the manifest is the O(n) question and it has
    its own endpoint.
    """
    body = {
        "status": "ok" if ROOT.exists() else "degraded",
        "service": SERVICE_NAME,
        "root_exists": ROOT.exists(),
        "writable": bool(WRITE_TOKEN),
        "served_by": f"{NODE_NAME} ({NODE_HOST}:{NODE_PORT})",
    }
    code = 200 if ROOT.exists() else 503
    raw = json.dumps(body, indent=2).encode("utf-8")
    _log(request, request.method, "/healthz", code, len(raw), "healthz")
    return Response(
        raw,
        status_code=code,
        media_type="application/json",
        headers={"Cache-Control": "no-store", "Content-Length": str(len(raw))},
    )


async def index(request: Any) -> Response:
    """Service card. Cheap: stat-only, no hashing."""
    scan = await anyio.to_thread.run_sync(_scan, ROOT)
    body = {
        "service": SERVICE_NAME,
        "schema_version": SCHEMA_VERSION,
        "root": str(ROOT),
        "served_by": f"{NODE_NAME} ({NODE_HOST}:{NODE_PORT})",
        "writable": bool(WRITE_TOKEN),
        "count": len(scan),
        "endpoints": {
            "manifest": "/manifest.json  (?prefix=, ?since=, ?limit=, ?offset=)",
            "state": "/state",
            "health": "/healthz",
            "verify": "/verify/<path>",
            "put": "POST /put/<path>  (Authorization: Bearer <token>, X-Omega-SHA256)",
        },
        "url_form": f"{SELF_URL_FORM}  (HTTPS ONLY)",
    }
    raw = json.dumps(body, indent=2).encode("utf-8")
    _log(request, request.method, "/", 200, len(raw), "index")
    return Response(
        raw,
        media_type="application/json",
        headers={"Cache-Control": "no-store", "Content-Length": str(len(raw))},
    )


async def serve_file(request: Any) -> Response:
    started = time.monotonic()
    raw_path = request.url.path
    rel = raw_path.lstrip("/")

    # The ledger and the server's own install dir are service state, not
    # artifacts. Serving them would expose service internals / publish history.
    top = rel.split("/", 1)[0]
    if top == LEDGER_DIR:
        _log(request, request.method, raw_path, 404, 0, "ledger_not_served")
        return error_envelope(
            404, "not_found", f"{LEDGER_DIR!r} is service state and is not served."
        )
    if top == "scripts":
        _log(request, request.method, raw_path, 404, 0, "reserved_path")
        return error_envelope(
            404, "not_found", f"{rel!r} is reserved service state and is not served.", path=rel
        )

    target = _safe_resolve(rel)

    def _stat() -> tuple[int, str] | None:
        if target is None or not target.exists() or not target.is_file():
            return None
        st = target.stat()
        return st.st_size, _sha256(target)

    info = await anyio.to_thread.run_sync(_stat)
    if info is None:
        _log(request, request.method, raw_path, 404, 0, "not_found")
        return error_envelope(
            404,
            "not_found",
            f"No artifact at {rel!r}. Fetch /manifest.json for the real paths.",
            path=rel,
        )

    size, digest = info
    _log(
        request,
        request.method,
        raw_path,
        200,
        size,
        f"sha256={digest[:16]} dur_ms={(time.monotonic()-started)*1000:.1f}",
    )
    return FileResponse(
        target,
        media_type=_guess_type(target.name),
        headers={
            # The client can verify from headers alone, before hashing the body.
            "X-Omega-Size": str(size),
            "X-Omega-SHA256": digest,
            "X-Omega-Error": "0",
        },
    )


async def verify(request: Any) -> Response:
    rel = request.path_params.get("path", "")
    # anyio.to_thread.run_sync takes positional args only; a keyword here is a
    # TypeError at request time, not at import time — which is exactly how this
    # reached a sandbox run instead of a unit test. partial() keeps it honest.
    code, body = await anyio.to_thread.run_sync(partial(verify_path, rel, root=ROOT))
    _log(request, request.method, request.url.path, code, 0, f"verify:{body.get('status')}")
    return _json_response(body, code)


async def put(request: Any) -> Response:
    # I6 — default-deny, and say why.
    if not WRITE_TOKEN:
        _log(request, request.method, request.url.path, 503, 0, "writes_disabled")
        return error_envelope(
            503,
            "writes_disabled",
            "This origin is read-only: OMEGA_EXCHANGE_WRITE_TOKEN is unset.",
            remedy="Set OMEGA_EXCHANGE_WRITE_TOKEN in the service unit and restart.",
        )

    auth = request.headers.get("authorization", "")
    presented = auth[7:] if auth.lower().startswith("bearer ") else ""
    if not presented or not hmac.compare_digest(presented, WRITE_TOKEN):
        _log(request, request.method, request.url.path, 401, 0, "unauthorized")
        return error_envelope(
            401,
            "unauthorized",
            "Publish requires `Authorization: Bearer <OMEGA_EXCHANGE_WRITE_TOKEN>`.",
        )

    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > MAX_PUT_BYTES:
                _log(request, request.method, request.url.path, 413, 0, "too_large")
                return error_envelope(
                    413,
                    "payload_too_large",
                    f"Declared {declared} bytes exceeds the {MAX_PUT_BYTES}-byte cap.",
                    max_bytes=MAX_PUT_BYTES,
                )
        except ValueError:
            return error_envelope(400, "bad_content_length", f"Unparseable Content-Length: {declared!r}")

    data = await request.body()
    if len(data) > MAX_PUT_BYTES:
        _log(request, request.method, request.url.path, 413, len(data), "too_large")
        return error_envelope(
            413,
            "payload_too_large",
            f"Body is {len(data)} bytes; cap is {MAX_PUT_BYTES}.",
            max_bytes=MAX_PUT_BYTES,
        )

    rel = request.path_params.get("path", "")
    code, body = await anyio.to_thread.run_sync(
        lambda: put_bytes(rel, data, request.headers.get("x-omega-sha256"), root=ROOT)
    )

    # I1 — after a successful publish, the derived directory manifests are
    # regenerated in the same request. There is no window in which the artifact
    # and its directory manifest disagree.
    if code in (200, 201):
        try:
            body["derived_manifests"] = await anyio.to_thread.run_sync(write_dir_manifests, ROOT)
        except OSError as exc:
            body["derived_manifests_error"] = str(exc)
            body["warning"] = "Artifact stored, but a derived manifest could not be rewritten."

    _log(
        request,
        request.method,
        request.url.path,
        code,
        len(data),
        f"put:{body.get('status') or body.get('error')}",
    )
    if code >= 400:
        # `body` is the publish result, not an envelope. Passing it through as
        # **kwargs collided with error_envelope's own parameters (a 422 came back
        # as a 500). Only non-reserved keys survive.
        extra = {
            k: v
            for k, v in body.items()
            if k not in ("status", "reason", "detail", "error")
        }
        return error_envelope(
            code,
            body.get("error", "publish_failed"),
            body.get("detail", ""),
            **extra,
        )
    return _json_response(body, code)


async def _unsupported(request: Any, exc: Exception) -> Response:
    # Starlette raises 405 when a path matches but the method does not. Without
    # this handler the default response is a bare `Allow` header with an empty
    # body — which is exactly the "short body a client could mistake for a
    # payload" shape this service exists to eliminate.
    _log(request, request.method, request.url.path, 405, 0, "method_rejected")
    return error_envelope(
        405,
        "method_not_allowed",
        f"{request.method} is not supported on this path.",
        allowed=["GET", "HEAD"] if not request.url.path.startswith("/put/") else ["POST"],
    )


async def _not_found(request: Any, exc: Exception) -> Response:
    _log(request, request.method, request.url.path, 404, 0, "route_rejected")
    return error_envelope(
        404, "not_found", f"No route {request.url.path!r}. See / or /manifest.json."
    )


app = Starlette(
    routes=[
        # Specific routes first: /{path:path} is greedy and would swallow these.
        Route("/", index, methods=["GET", "HEAD"]),
        Route("/manifest.json", manifest, methods=["GET", "HEAD"]),
        Route("/state", state, methods=["GET", "HEAD"]),
        Route("/healthz", healthz, methods=["GET", "HEAD"]),
        Route("/verify/{path:path}", verify, methods=["GET", "HEAD"]),
        Route("/put/{path:path}", put, methods=["POST"]),
        # GET/HEAD only. Every other verb on this path is refused with 405 by
        # the exception handler above.
        Route("/{path:path}", serve_file, methods=["GET", "HEAD"]),
    ],
    exception_handlers={405: _unsupported, 404: _not_found},
)


def main() -> None:
    if not ROOT.exists():
        print(f"FATAL: exchange root {ROOT} does not exist", file=sys.stderr)
        raise SystemExit(2)
    access_log(
        method="-", path="-", status=0, bytes=0,
        client_ip="-", user_agent="-",
        note=(
            f"startup root={ROOT} bind={HOST}:{PORT} "
            f"writable={bool(WRITE_TOKEN)} schema={SCHEMA_VERSION}"
        ),
    )
    uvicorn.run(
        app,
        host=HOST,
        port=PORT,
        log_config=None,      # we do our own structured access log
        access_log=False,     # disable uvicorn's own, avoid double logging
    )


# ── CLI: omega-exchange-put ───────────────────────────────────────────────────
# Same publish path as POST /put (I2). Runs locally, so it needs no token, but it
# applies the identical rules: sha256 asserted on write, atomic, idempotent, and
# read back afterwards.
def _cli_put(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="omega-exchange-put",
        description="Publish an artifact to the exchange root and verify it is listed",
    )
    parser.add_argument("source", help="Source file path")
    parser.add_argument("target_rel", help="Target relative path under exchange root")
    parser.add_argument(
        "--root",
        default=str(ROOT),
        help=f"Exchange root (default: {ROOT})",
    )
    parser.add_argument(
        "--base-url",
        default=f"https://{NODE_HOST}:{NODE_PORT}",
        help="Base URL for printed HTTPS link",
    )
    parser.add_argument(
        "--no-derived-manifests",
        action="store_true",
        help="Do not regenerate <dir>/manifest.json after publish",
    )
    args = parser.parse_args(argv)

    src = Path(args.source)
    if not src.exists() or not src.is_file():
        print(f"ERROR: source {src} does not exist or is not a file", file=sys.stderr)
        return 2

    target_root = Path(args.root)
    if not target_root.exists():
        print(f"ERROR: exchange root {target_root} does not exist", file=sys.stderr)
        return 2

    data = src.read_bytes()
    digest = _sha256_bytes(data)

    code, body = put_bytes(args.target_rel, data, digest, root=target_root)
    if code >= 400:
        print(f"ERROR: publish failed ({code}): {body}", file=sys.stderr)
        return 3

    # Verify on read, not just on write. A publish that cannot be read back is a
    # claim, and this CLI's whole purpose is to refuse claims.
    vcode, vbody = verify_path(args.target_rel, root=target_root)
    if vcode != 200:
        print(f"ERROR: post-publish verification failed ({vcode}): {vbody}", file=sys.stderr)
        return 4

    if not args.no_derived_manifests:
        written = write_dir_manifests(target_root)
        if written:
            print(f"derived: {', '.join(written)}", file=sys.stderr)

    print(f"{args.base_url}/{args.target_rel}")
    print(f"status={body.get('status')} size={body.get('size')} sha256={digest}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    # Check for CLI subcommand first (before starting server)
    if len(sys.argv) > 1 and sys.argv[1] == "put":
        sys.exit(_cli_put(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "ledger-bootstrap":
        n = ledger_bootstrap()
        print(f"ledger-bootstrap: recorded {n} artifacts under {_ledger_path(ROOT)}")
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "dir-manifests":
        written = write_dir_manifests()
        print(f"dir-manifests: wrote {len(written)} files")
        for w in written:
            print(f"  {w}")
        sys.exit(0)
    main()
