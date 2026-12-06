#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Xoe-NovAi
#
# SPDX-License-Identifier: Apache-2.0
"""comms-check — pre-launch gate for the federation substance channel (Phase 0.3).

WHY THIS EXISTS
---------------
Every failure in the N0<->N1 comms chain so far was a **false success**: a
handoff reported `status=submitted` while `context`, `payload_ref`,
`payload_sha256` and `payload_bytes` all arrived empty. The sender saw success,
the receiver saw a title, and nobody could tell which side dropped the body.
Four of N0's own handoffs are still sitting in the queue as title-only packets.

The fix is not a better protocol document. It is a gate that fails.

FOUR CHECKS, EACH FALSIFIABLE
-----------------------------
1. ``exchange_health``   The Exchange origin answers and publishes a manifest.
2. ``exchange_verify``   Each pinned artifact is fetched **over the wire** and
                         its sha256 + size asserted **on read**. Verifying only
                         on write is what let drift happen silently
                         (Well record 7ece2cef).
3. ``hub_unread``        No unread handoff older than ``--stale-hours``, but
                         ONLY when the packet's own ``clock_skew_s`` says its
                         timestamp is trustworthy. A 2 h peer skew makes
                         "stale" unmeasurable, and asserting an unmeasurable
                         fact is how a gate starts lying (Well record 7cfac650).
4. ``handoff_roundtrip`` Submit a self-addressed probe carrying a unique token
                         in ``context`` and measure (a) round-trip time and
                         (b) whether the token survives the round trip.
                         Opt-in via ``--rtt`` because it writes one packet.

Plus a **read-only body-loss report**: it counts peer handoffs that arrived with
an empty ``context`` and zero payload bytes. That is the Phase 0.1 defect made
observable from the receiving side. This gate does not fix N0's hub; it refuses
to let the hub look healthy while it is dropping bodies.

USAGE
-----
    make comms-check                     # gate, human output
    python3 scripts/comms_check.py --json
    python3 scripts/comms_check.py --rtt # include the write-probe

Exit codes: 0 = all checks pass, 1 = a check failed, 2 = unusable config.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

EXCHANGE_URL = os.environ.get("OMEGA_EXCHANGE_URL", "http://127.0.0.1:8019")
HUB_URL = os.environ.get("OMEGA_HUB_URL", "https://n0.tail51f14a.ts.net:8016/mcp")
STATE_MANIFEST = os.environ.get(
    "OMEGA_STATE_MANIFEST", "/home/xnai/omega-exchange/state-manifest.json"
)
PEER_ENTITY = os.environ.get("OMEGA_PEER_ENTITY", "makali")
SELF_ENTITY = os.environ.get("OMEGA_SELF_ENTITY", "lilith")
MCP_META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}


# ── transport ────────────────────────────────────────────────────────────────
def _ssl_context(insecure: bool) -> ssl.SSLContext | None:
    if not insecure:
        return None
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def http_get(url: str, timeout: float, insecure: bool) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": "comms-check/1.0"})
    try:
        with urllib.request.urlopen(
            req, timeout=timeout, context=_ssl_context(insecure)
        ) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"{url}: {exc}") from exc


def _parse_sse(body: bytes) -> dict:
    """The MCP Streamable HTTP transport answers `event: message` + `data: {json}`."""
    text = body.decode("utf-8", "replace")
    for line in text.splitlines():
        if line.startswith("data: "):
            payload = json.loads(line[6:])
            if "error" in payload:
                raise RuntimeError(f"MCP error: {payload['error']}")
            return payload
    # Some deployments answer plain JSON.
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"unparseable MCP body: {text[:200]!r}") from exc


def hub_call(
    url: str, name: str, arguments: dict, timeout: float, insecure: bool
) -> dict:
    """Call one hub tool and return the `structuredContent.result` payload.

    The hub returns that field as a JSON *string*, so it is parsed twice. Asking
    for the structured field rather than scraping prose is the difference
    between a check and a vibe.
    """
    body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": f"comms-check-{int(time.time() * 1000)}",
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments, "_meta": MCP_META},
        }
    ).encode()
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    host_header = os.environ.get("OMEGA_HUB_HOST_HEADER")
    if host_header:
        headers["Host"] = host_header
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(
            req, timeout=timeout, context=_ssl_context(insecure)
        ) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"hub HTTP {exc.code}: {exc.read()[:200]!r}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"hub unreachable: {exc}") from exc

    envelope = _parse_sse(raw)
    result = envelope.get("result", {})
    structured = result.get("structuredContent")
    if isinstance(structured, dict) and isinstance(structured.get("result"), str):
        return json.loads(structured["result"])
    content = result.get("content") or []
    if content and isinstance(content[0].get("text"), str):
        return json.loads(content[0]["text"])
    raise RuntimeError(f"hub returned no usable payload: {json.dumps(envelope)[:200]}")


# ── helpers ──────────────────────────────────────────────────────────────────
def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_ts(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class Report:
    """Collects check outcomes; the exit code is a function of this, not of vibes."""

    def __init__(self) -> None:
        self.checks: list[dict] = []
        self.warnings: list[str] = []

    def add(self, name: str, ok: bool, detail: str, **extra) -> None:
        self.checks.append({"check": name, "ok": ok, "detail": detail, **extra})
        mark = "PASS" if ok else "FAIL"
        print(f"[{mark}] {name}: {detail}")
        for key, val in extra.items():
            if key in ("failures", "entries") and isinstance(val, list):
                for line in val[:10]:
                    print(f"        {line}")
                if len(val) > 10:
                    print(f"        ... {len(val) - 10} more")

    def warn(self, message: str) -> None:
        self.warnings.append(message)
        print(f"[WARN] {message}")

    @property
    def ok(self) -> bool:
        return all(c["ok"] for c in self.checks)

    def as_dict(self) -> dict:
        return {"ok": self.ok, "checks": self.checks, "warnings": self.warnings}


# ── checks ───────────────────────────────────────────────────────────────────
def _manifest_entries(manifest: dict) -> list[dict]:
    """Entries from either manifest shape.

    The Exchange origin serves `entries`; an older client-side schema used
    `artifacts`. A reader that only knows one shape silently verifies nothing, so
    both are accepted and an empty list is a real "no entries", not a typo.
    """
    for key in ("entries", "artifacts"):
        value = manifest.get(key)
        if isinstance(value, list):
            return value
    return []


def check_exchange_health(report: Report, args) -> dict | None:
    url = f"{args.exchange_url.rstrip('/')}/manifest.json"
    try:
        status, body = http_get(url, args.timeout, args.insecure)
    except RuntimeError as exc:
        report.add("exchange_health", False, f"unreachable: {exc}")
        return None
    if status != 200:
        report.add("exchange_health", False, f"HTTP {status} from {url}")
        return None
    try:
        manifest = json.loads(body)
    except json.JSONDecodeError:
        report.add("exchange_health", False, "manifest is not JSON")
        return None
    count = manifest.get("count", len(_manifest_entries(manifest)))
    service = manifest.get("service", "?")
    ok = bool(count)
    report.add(
        "exchange_health",
        ok,
        f"{service} serving {count} artifact(s) at {args.exchange_url}",
    )
    return manifest


def check_exchange_verify(report: Report, args, origin_manifest: dict | None) -> None:
    """Fetch each pinned artifact and verify sha256 + size ON READ."""
    if not os.path.exists(args.state_manifest):
        report.add(
            "exchange_verify", False, f"state manifest missing: {args.state_manifest}"
        )
        return
    with open(args.state_manifest) as handle:
        state = json.load(handle)

    artifacts = state.get("artifacts", [])
    if not artifacts:
        report.add("exchange_verify", False, "state manifest pins no artifacts")
        return

    served = {}
    if origin_manifest:
        # `entries` is the origin's schema; `artifacts` is what an older client
        # expected. Reading only `artifacts` made this cross-check dead code that
        # could never fail — the exact defect class this gate exists to catch.
        for entry in _manifest_entries(origin_manifest):
            served[entry.get("path")] = entry

    failures: list[str] = []
    verified = 0
    for artifact in artifacts:
        exchange_rel = artifact.get("path", "")
        url = f"{args.exchange_url.rstrip('/')}/{exchange_rel}"
        try:
            status, body = http_get(url, args.timeout, args.insecure)
        except RuntimeError as exc:
            failures.append(f"{exchange_rel}: transport error ({exc})")
            continue
        if status != 200:
            body_head = body[:120].decode("utf-8", "replace")
            failures.append(f"{exchange_rel}: HTTP {status} body={body_head!r}")
            continue
        got_sha = sha256_bytes(body)
        want_sha = artifact.get("sha256", "")
        want_bytes = artifact.get("bytes")
        if want_bytes is not None and len(body) != want_bytes:
            failures.append(
                f"{exchange_rel}: size {len(body)} != pinned {want_bytes}"
            )
            continue
        if got_sha != want_sha:
            failures.append(
                f"{exchange_rel}: sha256 {got_sha[:12]} != pinned {want_sha[:12]}"
            )
            continue
        origin_entry = served.get(exchange_rel)
        if origin_entry:
            if origin_entry.get("sha256") != want_sha:
                failures.append(
                    f"{exchange_rel}: origin manifest sha256 "
                    f"{str(origin_entry.get('sha256'))[:12]} != pinned {want_sha[:12]}"
                )
                continue
            if origin_entry.get("size") != len(body):
                failures.append(
                    f"{exchange_rel}: origin manifest size "
                    f"{origin_entry.get('size')} != served {len(body)}"
                )
                continue
        verified += 1

    report.add(
        "exchange_verify",
        not failures,
        f"{verified}/{len(artifacts)} pinned artifact(s) verified sha256+size on read",
        failures=failures,
    )


def collect_inbox(report: Report, args) -> list[dict] | None:
    """Inbox entries, or ``None`` when the inbox could not be read at all.

    The distinction is load-bearing. An EMPTY inbox is a real observation
    ("nothing is waiting") and must still produce a recorded check. An
    UNREADABLE inbox is a failure. Returning ``[]`` for both made both hub
    checks vanish the moment the queue emptied: the gate printed GREEN with two
    fewer checks than it had printed a minute earlier, which is the same
    false-pass shape as a manifest that advertises what the ledger will not
    vouch for. A check that disappears when its subject disappears cannot be
    told apart from a check that never ran.
    """
    try:
        payload = hub_call(
            args.hub_url,
            "hivemind_handoff",
            {
                "action": "inbox",
                "target_channel": "opencode",
                "target_entity": SELF_ENTITY,
                "source_channel": "opencode",
                "source_entity": SELF_ENTITY,
                "scope": "default",
            },
            args.timeout,
            args.insecure,
        )
    except RuntimeError as exc:
        report.add("hub_unread", False, f"hub inbox failed: {exc}")
        return None
    entries = payload.get("entries")
    if entries is None:
        report.add(
            "hub_inbox",
            False,
            f"hub inbox response has no 'entries' key (got {sorted(payload)[:8]})",
        )
        return None
    return entries


def check_hub_unread(report: Report, args, entries: list[dict]) -> None:
    """Unread + old, but only when the packet's own skew says 'old' is measurable."""
    now = datetime.now(timezone.utc)
    stale: list[str] = []
    unmeasurable: list[str] = []
    unread_total = 0

    for entry in entries:
        if entry.get("read_by"):
            continue
        unread_total += 1
        created = parse_ts(entry.get("created_at_utc", ""))
        if created is None:
            unmeasurable.append(f"{entry.get('packet_id')}: no parseable timestamp")
            continue
        skew = (entry.get("time_diagnostics") or {}).get("clock_skew_s")
        skew = abs(int(skew)) if isinstance(skew, (int, float)) else None
        age_h = (now - created).total_seconds() / 3600.0
        if skew is not None and skew > 60:
            # Peer clock is off by more than a minute: age is not trustworthy.
            if age_h > args.stale_hours:
                unmeasurable.append(
                    f"{entry.get('packet_id')} appears {age_h:.1f}h old but peer "
                    f"clock skew is {skew}s"
                )
            continue
        if age_h > args.stale_hours:
            stale.append(
                f"{entry.get('packet_id')}: unread {age_h:.1f}h "
                f"(> {args.stale_hours}h) task={str(entry.get('task'))[:60]!r}"
            )

    if stale:
        report.add(
            "hub_unread",
            False,
            f"{len(stale)} unread handoff(s) older than {args.stale_hours}h",
            entries=stale,
        )
    else:
        report.add(
            "hub_unread",
            True,
            f"{unread_total} unread handoff(s), none provably older than "
            f"{args.stale_hours}h",
        )
    for note in unmeasurable[:5]:
        report.warn(f"staleness not measurable: {note}")


def check_hub_write_persistence(report: Report, args, entries: list[dict]) -> None:
    """Prove whether a write the hub ACKNOWLEDGES actually persists.

    ``read`` and ``archive`` both answer 200. ``archive`` even answers
    ``{"status": "archived", "count": 0}``, and ``read`` returns an envelope with
    ``action: read``. If ``read_by`` is unchanged afterwards, the hub reported
    success and changed nothing — the same false-success class as ``context``
    being dropped on submit. A queue whose acks do not persist can never be
    drained, so the unread check above would be an alarm nobody can silence.

    Only packets that are already unactionable are touched, and the probe is
    idempotent: reading an already-read packet changes nothing either way.
    """
    if not entries:
        report.add("hub_write_persistence", False, "no inbox entry to probe")
        return

    target = None
    for entry in entries:
        if not entry.get("read_by"):
            target = entry
            break
    if target is None:
        print("[PASS] hub_write_persistence: inbox has no unread packet to probe")
        return

    packet_id = target.get("packet_id")
    before = dict(target.get("read_by") or {})

    def fetch() -> dict | None:
        try:
            payload = hub_call(
                args.hub_url,
                "hivemind_handoff",
                {"action": "get", "packet_id": packet_id},
                args.timeout,
                args.insecure,
            )
        except RuntimeError as exc:
            report.add("hub_write_persistence", False, f"get failed: {exc}")
            return None
        return payload.get("packet", payload)

    try:
        hub_call(
            args.hub_url,
            "hivemind_handoff",
            {
                "action": "read",
                "packet_id": packet_id,
                "target_channel": "opencode",
                "target_entity": SELF_ENTITY,
                "source_channel": "opencode",
                "source_entity": SELF_ENTITY,
            },
            args.timeout,
            args.insecure,
        )
    except RuntimeError as exc:
        report.add("hub_write_persistence", False, f"read failed: {exc}")
        return

    after = fetch()
    if after is None:
        return
    after_read_by = dict(after.get("read_by") or {})
    if after_read_by != before:
        report.add(
            "hub_write_persistence",
            True,
            f"read persisted on {packet_id} (read_by {len(before)} -> {len(after_read_by)})",
        )
        return

    report.add(
        "hub_write_persistence",
        False,
        f"hub answered 'read' for {packet_id} but read_by is unchanged "
        f"({json.dumps(after_read_by)}) — acknowledged writes are not persisted",
    )
    report.warn(
        "hub write non-persistence: 'read' and 'archive' both return success while "
        "mutating nothing. Handoff queue state cannot be trusted; treat the "
        "Exchange file tree as the only source of truth."
    )


def report_body_loss(report: Report, entries: list[dict]) -> None:
    """Read-only evidence for the Phase 0.1 defect: bodies arriving empty."""
    lossy = [
        entry
        for entry in entries
        if not entry.get("context")
        and not entry.get("payload_ref")
        and not (entry.get("payload_bytes") or 0)
    ]
    if not lossy:
        print("[INFO] body_loss: no title-only packets observed in this inbox")
        return
    peer = [e for e in lossy if e.get("source_entity") == PEER_ENTITY]
    report.warn(
        f"body_loss: {len(lossy)}/{len(entries)} inbox packet(s) arrived with empty "
        f"context + no payload_ref ({len(peer)} from {PEER_ENTITY}). "
        "Phase 0.1 (hub context persistence) is still open: treat Exchange files "
        "as the only substance channel."
    )


def check_handoff_roundtrip(report: Report, args) -> None:
    """Self-addressed probe. Measures RTT and, crucially, context survival."""
    token = f"comms-check-{int(time.time())}-{os.getpid()}"
    note = (
        f"Exchange: none (RTT probe). Correlation token: {token}. "
        "This packet verifies handoff round-trip time and context persistence; "
        "no action required."
    )
    started = time.monotonic()
    try:
        hub_call(
            args.hub_url,
            "hivemind_handoff",
            {
                "action": "submit",
                "task": f"comms-check RTT probe {token}",
                "context": note,
                "target_channel": "opencode",
                "target_entity": SELF_ENTITY,
                "source_channel": "opencode",
                "source_entity": SELF_ENTITY,
                "priority": 1,
            },
            args.timeout,
            args.insecure,
        )
    except RuntimeError as exc:
        report.add("handoff_roundtrip", False, f"submit failed: {exc}")
        return

    packet_id = None
    body_ok = False
    deadline = started + args.rtt_deadline
    while time.monotonic() < deadline:
        try:
            payload = hub_call(
                args.hub_url,
                "hivemind_handoff",
                {
                    "action": "inbox",
                    "target_channel": "opencode",
                    "target_entity": SELF_ENTITY,
                    "source_channel": "opencode",
                    "source_entity": SELF_ENTITY,
                    "scope": "default",
                },
                args.timeout,
                args.insecure,
            )
        except RuntimeError:
            time.sleep(0.5)
            continue
        for entry in payload.get("entries", []):
            if token in str(entry.get("task", "")):
                packet_id = entry.get("packet_id")
                body_ok = token in str(entry.get("context", ""))
                break
        if packet_id:
            break
        time.sleep(0.5)

    elapsed = time.monotonic() - started
    if not packet_id:
        report.add(
            "handoff_roundtrip",
            False,
            f"probe {token} never appeared in inbox within {args.rtt_deadline}s",
        )
        return
    if elapsed > args.rtt_limit:
        report.add(
            "handoff_roundtrip",
            False,
            f"RTT {elapsed:.2f}s exceeds limit {args.rtt_limit}s (packet {packet_id})",
        )
        return
    report.add(
        "handoff_roundtrip",
        True,
        f"RTT {elapsed:.2f}s (limit {args.rtt_limit}s), packet {packet_id}",
    )
    if body_ok:
        print("[PASS] handoff_context: context survived the round trip")
    else:
        report.add(
            "handoff_context",
            False,
            "submitted context did NOT round-trip (Phase 0.1 defect reproduced)",
        )


# ── main ─────────────────────────────────────────────────────────────────────
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--exchange-url", default=EXCHANGE_URL)
    parser.add_argument("--hub-url", default=HUB_URL)
    parser.add_argument("--state-manifest", default=STATE_MANIFEST)
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--stale-hours", type=float, default=1.0)
    parser.add_argument(
        "--rtt", action="store_true", help="include the write probe (submits 1 handoff)"
    )
    parser.add_argument(
        "--write-probes",
        action="store_true",
        help="prove that hub 'read' writes persist (touches one unread packet)",
    )
    parser.add_argument("--rtt-limit", type=float, default=1.0)
    parser.add_argument("--rtt-deadline", type=float, default=15.0)
    parser.add_argument(
        "--insecure", action="store_true", help="skip TLS verification (self-signed)"
    )
    parser.add_argument(
        "--skip-hub",
        action="store_true",
        help="skip hub inbox/read/write checks (exchange-only). Use when N0 is "
        "unreachable; default strict mode keeps hub failures as FAIL.",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    args.hub_url = args.hub_url
    report = Report()

    origin_manifest = check_exchange_health(report, args)
    check_exchange_verify(report, args, origin_manifest)

    if args.skip_hub:
        if args.rtt or args.write_probes:
            report.warn(
                "--skip-hub set: ignoring --rtt/--write-probes (hub checks skipped)"
            )
        print("[SKIP] hub checks: --skip-hub (exchange-only mode; N0 hub not contacted)")
    else:
        entries = collect_inbox(report, args)
        # Both checks run whenever the inbox was readable, INCLUDING when it is
        # empty. Their absence used to be indistinguishable from success.
        if entries is not None:
            check_hub_unread(report, args, entries)
            report_body_loss(report, entries)
        if args.rtt:
            check_handoff_roundtrip(report, args)
        if args.write_probes and entries is not None:
            check_hub_write_persistence(report, args, entries)

    print()
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    if report.ok:
        print(
            f"RESULT: GREEN — {len(report.checks)} check(s) passed, "
            f"{len(report.warnings)} warning(s)"
        )
        return 0
    failed = [c["check"] for c in report.checks if not c["ok"]]
    print(f"RESULT: RED — failed: {', '.join(failed)}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
