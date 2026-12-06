#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Xoe-NovAi
#
# SPDX-License-Identifier: Apache-2.0
#
# exchange_client.py — talk to any Exchange origin. Push, pull, verify, inspect.
#
# WHY THIS EXISTS
#   The origin can serve and accept artifacts, but a node still needs a client
#   that refuses to accept unverified bytes. `curl -o` writes an error body to
#   disk indistinguishably from a successful download — that is how a 48-byte
#   ASCII string once became a "zip". Every path in this client verifies sha256
#   and size BEFORE the file is allowed to exist at its destination.
#
# DESIGN RULES
#   * stdlib only (urllib). No requests, no httpx, no extra dependency to install.
#   * No async. A CLI doing one request at a time has nothing to gain from it, and
#     the repo's anyio mandate exists to stop asyncio leaking into shared code.
#   * Pull is idempotent: a file whose bytes already match is not rewritten.
#   * Writes are atomic: temp file in the destination directory + os.replace.
#   * Tokens are never taken from argv (visible in `ps`). Use --token-file or
#     OMEGA_EXCHANGE_WRITE_TOKEN.
#   * Every failure says what to do next, not just what went wrong.
#
# USAGE
#   exchange_client.py status  https://n1.example.ts.net:8019
#   exchange_client.py list    https://n1.example.ts.net:8019 --prefix n0-to-n1/
#   exchange_client.py pull    https://n1.example.ts.net:8019 ./inbox --prefix n0-to-n1/
#   exchange_client.py pull    URL ./inbox --dry-run
#   exchange_client.py push    https://n0.example.ts.net:8019 ./report.md n1-to-n0/report.md \
#                              --token-file ~/exchange/.exchange/exchange.env
#   exchange_client.py verify  URL n1-to-n0/report.md

from __future__ import annotations

import argparse
import hashlib
import json
import os
import ssl
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Iterable

CHUNK = 1024 * 256
DEFAULT_TIMEOUT = 60


# ── Errors ───────────────────────────────────────────────────────────────────
class ClientError(RuntimeError):
    """A failure with a remedy. The message is for a human under pressure."""


# ── Hashing ──────────────────────────────────────────────────────────────────
def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


# ── Transport (the only place that touches the network) ──────────────────────
class Transport:
    """Thin urllib wrapper. Replaced wholesale in tests.

    Keeping every socket call here is what makes the client testable without a
    server, and what makes the "verify before accept" rule auditable: there is
    exactly one place bytes enter the process.
    """

    def __init__(self, timeout: float = DEFAULT_TIMEOUT, insecure: bool = False):
        self.timeout = timeout
        self._ctx = ssl.create_default_context()
        if insecure:
            self._ctx.check_hostname = False
            self._ctx.verify_mode = ssl.CERT_NONE

    def request(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        req = urllib.request.Request(url, data=body, method=method)
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as resp:
                # P1-4: HTTP/2 proxies lowercase response headers (e.g.
                # x-omega-error). Normalize to lowercase so header lookups are
                # case-insensitive regardless of transport.
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                return resp.status, hdrs, resp.read()
        except urllib.error.HTTPError as exc:
            # An error status still has a body worth reading: the origin sends a
            # JSON envelope explaining exactly why it refused.
            hdrs = {k.lower(): v for k, v in (exc.headers or {}).items()}
            return exc.code, hdrs, exc.read()
        except urllib.error.URLError as exc:
            raise ClientError(
                f"cannot reach {url}: {exc.reason}\n"
                "  check: is the peer's origin running, and is this port allowed "
                "by the tailnet ACL?  Prove it from here: curl -sS <url>/healthz"
            ) from exc


# ── Manifest helpers ─────────────────────────────────────────────────────────
def manifest_entries(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Entries from either manifest shape.

    `entries` is the v3 schema; `artifacts` is what older clients expected. A
    reader that knows only one shape silently verifies nothing — that exact bug
    made a gate unable to fail.
    """
    for key in ("entries", "artifacts"):
        value = manifest.get(key)
        if isinstance(value, list):
            return value
    return []


def fetch_manifest(
    transport: Transport, base: str, *, prefix: str | None = None
) -> dict[str, Any]:
    url = f"{base.rstrip('/')}/manifest.json"
    if prefix:
        url += "?prefix=" + urllib.parse.quote(prefix, safe="/")
    status, _headers, body = transport.request("GET", url)
    if status != 200:
        raise ClientError(
            f"manifest request failed: HTTP {status}\n  body: {body[:300]!r}"
        )
    try:
        manifest = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ClientError(
            f"manifest is not JSON ({exc}). First 200 bytes: {body[:200]!r}\n"
            "  A body that is not JSON usually means you reached a proxy or an "
            "error page, not the origin. Confirm /healthz first."
        ) from exc
    if manifest.get("truncated"):
        print(
            "  ! manifest is TRUNCATED — the origin has more entries than it will list.\n"
            "    Pull with --prefix to work in smaller sets.",
            file=sys.stderr,
        )
    return manifest


# ── Verify (I3 on the client side) ───────────────────────────────────────────
def check_bytes(entry: dict[str, Any], data: bytes) -> str | None:
    """Return a failure reason, or None if the bytes are the published ones."""
    want_sha = entry.get("sha256")
    want_size = entry.get("size", entry.get("size_bytes"))
    if want_size is not None and len(data) != want_size:
        return f"size {len(data)} != published {want_size}"
    if not want_sha:
        return "manifest entry carries no sha256 — refusing to accept unverifiable bytes"
    got = sha256_bytes(data)
    if got != want_sha:
        return f"sha256 {got[:12]} != published {want_sha[:12]}"
    return None


# ── Pull ─────────────────────────────────────────────────────────────────────
def pull(
    transport: Transport,
    base: str,
    dest: Path,
    *,
    prefix: str | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Download every entry and verify it BEFORE it reaches its destination.

    Returns counts so the caller can print a truthful summary. Nothing is
    written until its bytes have been hashed.
    """
    manifest = fetch_manifest(transport, base, prefix=prefix)
    entries = manifest_entries(manifest)
    counts = {"verified": 0, "unchanged": 0, "failed": 0, "skipped": 0}
    failures: list[str] = []

    for entry in entries:
        rel = entry.get("path")
        if not rel:
            counts["skipped"] += 1
            continue

        target = (dest / rel).resolve()
        try:
            target.relative_to(dest.resolve())
        except ValueError:
            counts["failed"] += 1
            failures.append(f"{rel}: manifest path escapes the destination directory")
            continue

        if target.exists() and target.is_file():
            if sha256_file(target) == entry.get("sha256"):
                counts["unchanged"] += 1
                continue

        if dry_run:
            print(f"  would pull {rel} ({entry.get('size')} bytes)")
            counts["skipped"] += 1
            continue

        url = f"{base.rstrip('/')}/{urllib.parse.quote(rel, safe='/')}"
        status, headers, data = transport.request("GET", url)
        if status != 200:
            counts["failed"] += 1
            failures.append(f"{rel}: HTTP {status} body={data[:120]!r}")
            continue

        # A well-behaved origin sends X-Omega-Error: 1 on every error. If it ever
        # arrives with a 200, that is the false-success case — refuse it.
        # P1-4: headers are lowercased by Transport.request(), so look up the
        # lowercase key.
        if headers.get("x-omega-error", "0") == "1":
            counts["failed"] += 1
            failures.append(f"{rel}: origin marked this body as an error envelope")
            continue

        reason = check_bytes(entry, data)
        if reason:
            counts["failed"] += 1
            failures.append(f"{rel}: {reason}")
            continue

        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkstemp(prefix=".pull-", dir=str(target.parent))[1])
        try:
            tmp.write_bytes(data)
            os.replace(tmp, target)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        counts["verified"] += 1

    if failures:
        print(f"\n{len(failures)} artifact(s) FAILED verification:", file=sys.stderr)
        for line in failures:
            print(f"  ✗ {line}", file=sys.stderr)
        print(
            "  Nothing was written for those paths. Re-run to retry; if the "
            "failure repeats, the origin's manifest and its bytes disagree.",
            file=sys.stderr,
        )
    return counts


# ── Push ─────────────────────────────────────────────────────────────────────
def resolve_token(token_file: str | None) -> str | None:
    """Token from env or a file. Never from argv.

    A token in `ps` output is a leaked token. The installer writes the token to
    `<root>/.exchange/exchange.env` (mode 600) in KEY=VALUE form; this reads it.
    """
    env_token = os.environ.get("OMEGA_EXCHANGE_WRITE_TOKEN", "").strip()
    if env_token:
        return env_token
    if not token_file:
        return None
    path = Path(token_file).expanduser()
    if not path.exists():
        raise ClientError(f"token file not found: {path}")
    text = path.read_text(encoding="utf-8")
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("OMEGA_EXCHANGE_WRITE_TOKEN="):
            return line.split("=", 1)[1].strip()
    token = text.strip()
    if token and "=" not in token:
        return token
    raise ClientError(
        f"no OMEGA_EXCHANGE_WRITE_TOKEN= line in {path}\n"
        "  expected: OMEGA_EXCHANGE_WRITE_TOKEN=<token>"
    )


def push(
    transport: Transport,
    base: str,
    local: Path,
    rel: str,
    *,
    token: str | None,
) -> tuple[int, dict[str, Any]]:
    if not local.exists() or not local.is_file():
        raise ClientError(f"local file not found: {local}")

    data = local.read_bytes()
    digest = sha256_bytes(data)
    headers = {"X-Omega-SHA256": digest, "Content-Type": "application/octet-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    url = f"{base.rstrip('/')}/put/{urllib.parse.quote(rel.lstrip('/'), safe='/')}"
    status, _resp_headers, body = transport.request("POST", url, body=data, headers=headers)

    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        payload = {"raw": body[:300].decode("utf-8", "replace")}

    if status in (200, 201):
        return status, payload
    if status == 401:
        raise ClientError(
            "401 unauthorized — the token is missing or wrong.\n"
            "  the origin is up and reachable; this is an auth failure, not a network one."
        )
    if status == 503:
        raise ClientError(
            "503 writes_disabled — the peer's origin is read-only.\n"
            "  fix on the PEER: set OMEGA_EXCHANGE_WRITE_TOKEN in "
            "<root>/.exchange/exchange.env and restart its service."
        )
    if status == 422:
        raise ClientError(
            f"422 rejected: {payload.get('error')} — {payload.get('detail')}\n"
            f"  published sha256: {payload.get('expected')}\n"
            f"  actual sha256:    {payload.get('actual')}"
        )
    if status == 428:
        raise ClientError("428 checksum_required — this origin refuses unverifiable writes.")
    raise ClientError(f"push failed: HTTP {status} {payload}")


# ── Commands ─────────────────────────────────────────────────────────────────
def cmd_status(transport: Transport, base: str) -> int:
    status, _h, body = transport.request("GET", f"{base.rstrip('/')}/state")
    if status != 200:
        print(f"state: HTTP {status} {body[:200]!r}", file=sys.stderr)
        return 1
    state = json.loads(body)
    print(f"served_by        {state.get('served_by')}")
    print(f"service          {state.get('service')} (schema {state.get('schema_version')})")
    print(f"writable         {state.get('writable')}")
    print(f"files            {state.get('total_files')} "
          f"(published {state.get('published_files')}, "
          f"unlisted {state.get('unlisted_on_disk')})")
    print(f"bytes            {state.get('total_bytes')}")
    print(f"fingerprint      {str(state.get('fingerprint'))[:16]}")
    if state.get("unlisted_on_disk"):
        print(f"\n  ! {state['unlisted_on_disk']} file(s) on disk were never published:")
        for rel in state.get("unlisted_sample", []):
            print(f"      {rel}")
        print("    They will not appear in the manifest and /verify calls them unlisted.")
    for bucket in state.get("prefixes", []):
        print(f"  {bucket['prefix']:<28} {bucket['count']:>6} files  {bucket['latest_utc']}")
    return 0


def cmd_list(transport: Transport, base: str, prefix: str | None) -> int:
    manifest = fetch_manifest(transport, base, prefix=prefix)
    entries = manifest_entries(manifest)
    print(f"{manifest.get('served_by')}  total={manifest.get('total')}  "
          f"sha={str(manifest.get('manifest_sha256'))[:16]}")
    for entry in entries:
        print(f"  {str(entry.get('size', entry.get('size_bytes'))):>10}  "
              f"{str(entry.get('sha256'))[:12]}  {entry.get('path')}")
    return 0


def cmd_verify(transport: Transport, base: str, rel: str) -> int:
    url = f"{base.rstrip('/')}/verify/{urllib.parse.quote(rel.lstrip('/'), safe='/')}"
    status, _h, body = transport.request("GET", url)
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        print(f"HTTP {status}: {body[:300]!r}", file=sys.stderr)
        return 1
    verdict = payload.get("status", "?")
    print(f"{verdict}: {rel}")
    for key in ("sha256", "sha256_published", "sha256_on_disk", "published_at", "detail"):
        if payload.get(key):
            print(f"  {key:<18} {payload[key]}")
    return 0 if verdict == "match" else 1


# ── Entry point ──────────────────────────────────────────────────────────────
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exchange_client",
        description="Push, pull and verify Exchange artifacts. Verifies before accepting.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("url", help="origin base URL, e.g. https://n1.example.ts.net:8019")
        sp.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
        sp.add_argument("--insecure", action="store_true", help="skip TLS verification (testing only)")

    sp = sub.add_parser("status", help="per-prefix state + published/unlisted counts")
    common(sp)

    sp = sub.add_parser("list", help="list manifest entries")
    common(sp)
    sp.add_argument("--prefix", default=None)

    sp = sub.add_parser("pull", help="download + verify every entry into DEST")
    common(sp)
    sp.add_argument("dest", help="local destination directory")
    sp.add_argument("--prefix", default=None)
    sp.add_argument("--dry-run", action="store_true")

    sp = sub.add_parser("push", help="publish one file to a peer origin")
    common(sp)
    sp.add_argument("local", help="local file path")
    sp.add_argument("rel", help="target path relative to the origin root, e.g. n1-to-n0/report.md")
    sp.add_argument("--token-file", default=None, help="file containing OMEGA_EXCHANGE_WRITE_TOKEN=...")

    sp = sub.add_parser("verify", help="ask the origin to verify one path on disk")
    common(sp)
    sp.add_argument("path", help="origin-relative path")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    transport = Transport(timeout=args.timeout, insecure=args.insecure)

    try:
        if args.command == "status":
            return cmd_status(transport, args.url)
        if args.command == "list":
            return cmd_list(transport, args.url, args.prefix)
        if args.command == "verify":
            return cmd_verify(transport, args.url, args.path)
        if args.command == "pull":
            counts = pull(transport, args.url, Path(args.dest).expanduser(),
                          prefix=args.prefix, dry_run=args.dry_run)
            print(f"verified={counts['verified']} unchanged={counts['unchanged']} "
                  f"failed={counts['failed']} skipped={counts['skipped']}")
            return 0 if counts["failed"] == 0 else 1
        if args.command == "push":
            token = resolve_token(args.token_file)
            status, payload = push(transport, args.url, Path(args.local).expanduser(),
                                   args.rel, token=token)
            print(f"{status} {payload.get('status')} {args.rel} "
                  f"({payload.get('size')} bytes, sha {str(payload.get('sha256'))[:12]})")
            if payload.get("url"):
                print(payload["url"])
            return 0
    except ClientError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
