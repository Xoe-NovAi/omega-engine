#!/usr/bin/env python3
"""State manifest + sync verification (P-STATE, plan §3.6 / §4.1 A7).

Single source of truth: /home/xnai/omega-exchange/state-manifest.json (shared,
not per-direction). Both nodes verify their local copies against it.

Usage:
    python3 scripts/sync_state.py            # check (exit 0 = green, 1 = drift)
    python3 scripts/sync_state.py --write    # regenerate manifest from disk
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXCHANGE_ROOT = "/home/xnai/omega-exchange"
MANIFEST_PATH = os.path.join(EXCHANGE_ROOT, "state-manifest.json")

# Pinned artifacts: (kind, repo_relpath, exchange_relpath, extra)
ARTIFACTS = [
    ("doc", "docs/wads/WAD_AUTHOR_WORKFLOW.md", "n1-to-n0/WAD_AUTHOR_WORKFLOW.md", {}),
    ("doc", "docs/wads/PUBLISHING.md", "n1-to-n0/PUBLISHING.md", {}),
    ("doc", "docs/wads/SLOTS_SYSTEM.md", "n1-to-n0/SLOTS_SYSTEM.md", {}),
    ("doc", "docs/wads/README.md", "n1-to-n0/README.md", {}),
    ("doc", "docs/ROADMAP.md", "n1-to-n0/ROADMAP.md", {}),
    ("doc", "docs/MULTI_NODE_OPERATING_PLAN_20261201.md", "n1-to-n0/MULTI_NODE_OPERATING_PLAN_20261201.md", {}),
    ("doc", "docs/REPO_TOPOLOGY.md", "n1-to-n0/REPO_TOPOLOGY.md", {}),
    ("doc", "docs/federation/N0_BRIEFING_LESSONS_TOOL_20261201.md", "n1-to-n0/N0_BRIEFING_LESSONS_TOOL_20261201.md", {}),
    ("doc", "docs/research/WELL_LESSONS_PRIOR_ART_20261201.md", "n1-to-n0/WELL_LESSONS_PRIOR_ART_20261201.md", {}),
    ("doc", "docs/WELL_SYSTEM.md", "n1-to-n0/WELL_SYSTEM.md", {}),
    ("doc", "docs/A11_WELL_LEASH_RESPONSE_20261201.md", "n1-to-n0/A11_WELL_LEASH_RESPONSE_20261201.md", {}),
    ("doc", "docs/COMMS_REFACTORING_PLAN_20261202.md", "n1-to-n0/COMMS_REFACTORING_PLAN_20261202.md", {}),
    ("doc", "docs/federation/N1_COMMS_DIAGNOSTIC_20261202.md", "n1-to-n0/N1_COMMS_DIAGNOSTIC_20261202.md", {}),
    ("code", "scripts/comms_check.py", "n1-to-n0/comms_check.py", {}),
    ("code", "scripts/sync_state.py", "n1-to-n0/sync_state.py", {}),
    ("code", "scripts/exchange_poll.sh", "n1-to-n0/exchange_poll.sh", {}),
    ("code", "tests/test_exchange_server.py", "n1-to-n0/test_exchange_server.py", {}),
    ("code", "tests/test_exchange_client.py", "n1-to-n0/test_exchange_client.py", {}),
    ("code", "tests/test_sync_state_publish.py", "n1-to-n0/test_sync_state_publish.py", {}),
    ("code", "tests/test_comms_check.py", "n1-to-n0/test_comms_check.py", {}),
    ("doc", "docs/research/KNOWLEDGE_GAPS_PAIN_POINTS_20261204.md", "n1-to-n0/KNOWLEDGE_GAPS_PAIN_POINTS_20261204.md", {}),
    ("doc", "docs/operations/EXCHANGE_V3.md", "n1-to-n0/EXCHANGE_V3.md", {}),
    ("code", "scripts/omega_exchange_server.py", "n1-to-n0/omega_exchange_server.py", {}),
    ("code", "scripts/exchange_client.py", "n1-to-n0/exchange_client.py", {}),
    ("code", "scripts/exchange_install.sh", "n1-to-n0/exchange_install.sh", {}),
    ("doc", "docs/federation/N0_EXCHANGE_V3_IMPLEMENTATION_GUIDE.md", "n1-to-n0/N0_EXCHANGE_V3_IMPLEMENTATION_GUIDE.md", {}),
    ("doc", "docs/federation/N0_EXCHANGE_V3_PROMOTION_GUIDE.md", "n1-to-n0/N0_EXCHANGE_V3_PROMOTION_GUIDE.md", {}),
    ("doc", "docs/federation/N0_REPO_MANAGER_PWAD_DELTA_20261205.md", "n1-to-n0/N0_REPO_MANAGER_PWAD_DELTA_20261205.md", {}),
    ("doc", "docs/federation/N1_REVIEW_PREEXEC_20261205.md", "n1-to-n0/N1_REVIEW_PREEXEC_20261205.md", {}),
    ("wheel", "dist/omega_wad_tools-3.0.0-py3-none-any.whl", "n1-to-n0/omega_wad_tools-3.0.0-py3-none-any.whl", {"version": "3.0.0"}),
    ("schema", "config/wad.schema.json", "n1-to-n0/wad.schema.json", {}),
]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def git_head():
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, stderr=subprocess.DEVNULL
        ).decode().strip()
    except Exception:
        return None


def git_branch():
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=REPO_ROOT, stderr=subprocess.DEVNULL
        ).decode().strip()
    except Exception:
        return None


def git_dirty():
    try:
        out = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=REPO_ROOT, stderr=subprocess.DEVNULL
        ).decode().strip()
        return bool(out)
    except Exception:
        return None


def build_manifest():
    artifacts = []
    for kind, repo_rel, ex_rel, extra in ARTIFACTS:
        repo_path = os.path.join(REPO_ROOT, repo_rel)
        ex_path = os.path.join(EXCHANGE_ROOT, ex_rel)
        entry = {
            "kind": kind,
            "path": ex_rel,  # manifest paths are Exchange-relative (handoff surface)
            "repo_path": repo_rel,
            "sha256": sha256_file(repo_path),
            "bytes": os.path.getsize(repo_path),
            "updated": datetime.now(timezone.utc).date().isoformat(),
        }
        entry.update(extra)
        artifacts.append(entry)
    manifest = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated_by": "lilith-n1",
        "repos": {
            "forge": {
                "branch": git_branch(),
                "head": git_head(),
                "dirty": git_dirty(),
            }
        },
        "artifacts": artifacts,
    }
    return manifest


def write_manifest():
    m = build_manifest()
    os.makedirs(os.path.dirname(MANIFEST_PATH), exist_ok=True)
    with open(MANIFEST_PATH, "w") as f:
        json.dump(m, f, indent=2)
        f.write("\n")
    print(f"wrote {MANIFEST_PATH} ({len(m['artifacts'])} artifacts)")


def publish():
    """Copy every pinned artifact repo -> Exchange, then re-pin.

    Why this exists: the pin says "the Exchange serves these exact bytes". If a
    repo doc changes and nobody re-publishes it, `sync-check` goes red and the
    only fix was a manual copy with no verification — which is how
    `comms_check.py` ended up in three different sizes (repo 24735, Exchange
    23919, pin 24006).

    It routes through `put_bytes`, the SAME function behind `POST /put` and the
    `put` CLI (invariant I2: one publish path). A second copy mechanism would be
    a second source of truth, which is the defect the Exchange rewrite removed.
    """
    import sys as _sys
    from pathlib import Path as _Path

    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from omega_exchange_server import put_bytes, write_dir_manifests

    exchange_root = _Path(EXCHANGE_ROOT)

    failures = 0
    changed = 0
    for kind, repo_rel, ex_rel, _extra in ARTIFACTS:
        repo_path = os.path.join(REPO_ROOT, repo_rel)
        if not os.path.exists(repo_path):
            print(f"FAIL  missing-repo  {repo_rel}")
            failures += 1
            continue
        with open(repo_path, "rb") as f:
            data = f.read()
        digest = sha256_file(repo_path)
        code, body = put_bytes(ex_rel, data, digest, root=exchange_root)
        if code >= 400:
            print(f"FAIL  publish       {ex_rel}: {code} {body.get('error')} {body.get('detail', '')}")
            failures += 1
            continue
        status = body.get("status", "?")
        if status != "unchanged":
            changed += 1
        print(f"OK    {status:<9} {ex_rel}  ({len(data)} bytes, sha {digest[:12]})")

    if failures:
        print(f"FAIL  {failures} artifact(s) not published; pin NOT regenerated")
        return 1

    written = write_dir_manifests(exchange_root)
    print(f"derived channel manifests: {', '.join(written) if written else 'none'}")
    print(f"published: {changed} changed, {len(ARTIFACTS) - changed} already current")
    write_manifest()
    return 0


def check():
    if not os.path.exists(MANIFEST_PATH):
        print(f"FAIL manifest missing: {MANIFEST_PATH}")
        return 1
    with open(MANIFEST_PATH) as f:
        m = json.load(f)
    if m.get("version") != 1:
        print(f"FAIL unknown manifest version: {m.get('version')}")
        return 1
    failures = 0
    warnings = 0
    print(f"manifest v{m['version']}  generated {m.get('generated_at')} by {m.get('generated_by')}")
    for a in m.get("artifacts", []):
        ex_rel = a["path"]
        repo_rel = a.get("repo_path")
        # resolve repo path: prefer explicit, else fall back to exchange rel
        repo_path = os.path.join(REPO_ROOT, repo_rel) if repo_rel else os.path.join(REPO_ROOT, ex_rel)
        ex_path = os.path.join(EXCHANGE_ROOT, ex_rel)
        sha = a.get("sha256")
        # existence
        if not os.path.exists(repo_path):
            print(f"FAIL  missing-repo   {ex_rel}")
            failures += 1
            continue
        if not os.path.exists(ex_path):
            print(f"FAIL  missing-exch   {ex_rel}")
            failures += 1
            continue
        r_sha = sha256_file(repo_path)
        e_sha = sha256_file(ex_path)
        ok = (r_sha == sha == e_sha)
        if a.get("kind") == "wheel" and "bytes" in a:
            if os.path.getsize(repo_path) != a["bytes"] or os.path.getsize(ex_path) != a["bytes"]:
                ok = False
        status = "OK  " if ok else "FAIL"
        print(f"{status}  {a.get('kind', '?'):6} {ex_rel}  sha={r_sha[:12]}")
        if not ok:
            failures += 1
            if r_sha != sha:
                print(f"       repo sha {r_sha} != manifest {sha}")
            if e_sha != sha:
                print(f"       exch sha {e_sha} != manifest {sha}")
            if a.get("kind") == "wheel" and "bytes" in a and os.path.getsize(ex_path) != a["bytes"]:
                print(f"       exch bytes {os.path.getsize(ex_path)} != manifest {a['bytes']}")

    # repos.forge
    forge = (m.get("repos") or {}).get("forge", {})
    head = forge.get("head")
    local_head = git_head()
    if head is None:
        print("WARN  repos.forge.head missing")
        warnings += 1
    elif head != local_head:
        print(f"FAIL  forge head mismatch: manifest {head[:12]} != local {local_head[:12] if local_head else None}")
        failures += 1
    else:
        print(f"OK    forge head {local_head[:12]}  branch={forge.get('branch')}  dirty={forge.get('dirty')}")
    if git_dirty():
        print("WARN  working tree dirty (manifest dirty flag may be stale)")
        warnings += 1

    print(f"--- {len(m.get('artifacts', []))} artifacts, {failures} failures, {warnings} warnings")
    return 1 if failures else 0


def main():
    global REPO_ROOT, EXCHANGE_ROOT, MANIFEST_PATH
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="regenerate manifest from disk")
    ap.add_argument(
        "--publish",
        action="store_true",
        help="publish every pinned artifact repo -> Exchange via the one write path, then re-pin",
    )
    ap.add_argument("--repo", default=REPO_ROOT)
    ap.add_argument("--exchange", default=EXCHANGE_ROOT)
    ap.add_argument("--manifest", default=MANIFEST_PATH)
    args = ap.parse_args()
    REPO_ROOT = os.path.abspath(args.repo)
    EXCHANGE_ROOT = os.path.abspath(args.exchange)
    MANIFEST_PATH = os.path.abspath(args.manifest)
    if args.publish:
        return publish()
    if args.write:
        write_manifest()
        return 0
    return check()


if __name__ == "__main__":
    sys.exit(main())
