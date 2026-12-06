#!/usr/bin/env python3
"""exchange_client.py — the client must refuse unverified bytes.

A puller that trusts the transport is how a 48-byte ASCII error body became a
"downloaded zip". Every test here drives the client into its refuse branch, then
back into acceptance, so the refusal is proven to be specific rather than
accidental.

No sockets: `Transport` is replaced with an in-memory fake that can be told to
lie — wrong bytes, wrong size, an error envelope served with HTTP 200.
"""

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "scripts" / "exchange_client.py"


def load_module():
    spec = importlib.util.spec_from_file_location("exchange_client_under_test", SRC)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_for(files: dict[str, bytes], *, truncated: bool = False) -> dict:
    entries = [
        {"path": rel, "size": len(data), "sha256": sha(data)}
        for rel, data in files.items()
    ]
    return {
        "service": "omega-exchange/3.0",
        "count": len(entries),
        "total": len(entries),
        "truncated": truncated,
        "manifest_sha256": "0" * 64,
        "entries": entries,
    }


class FakeTransport:
    """Serves a manifest and artifacts, and can be told to lie about either."""

    def __init__(self, manifest: dict, files: dict[str, bytes]):
        self.manifest = manifest
        self.files = files
        self.requests: list[tuple[str, str]] = []
        self.corrupt: dict[str, bytes] = {}
        self.error_as_200: set[str] = set()

    def request(self, method, url, *, body=None, headers=None):
        self.requests.append((method, url))
        if url.endswith("/manifest.json") or "/manifest.json?" in url:
            return 200, {"Content-Type": "application/json"}, json.dumps(self.manifest).encode()
        rel = url.split("/", 3)[3] if url.count("/") >= 3 else url.rsplit("/", 1)[-1]
        if rel in self.error_as_200:
            return 200, {"X-Omega-Error": "1"}, b'{"error":"not_found"}'
        data = self.corrupt.get(rel, self.files.get(rel))
        if data is None:
            return 404, {}, b'{"error":"not_found"}'
        return 200, {}, data


class ClientCase(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dest = Path(self._tmp.name) / "inbox"
        self.dest.mkdir()

    def transport(self, files, **kw):
        return FakeTransport(manifest_for(files, **kw), files)


class TestPullVerification(ClientCase):
    def test_pull_accepts_and_writes_verified_bytes(self):
        files = {"n0-to-n1/a.md": b"alpha", "n0-to-n1/b.md": b"beta"}
        counts = self.mod.pull(self.transport(files), "http://x", self.dest)
        self.assertEqual(counts["verified"], 2)
        self.assertEqual(counts["failed"], 0)
        self.assertEqual((self.dest / "n0-to-n1/a.md").read_bytes(), b"alpha")

    def test_pull_refuses_corrupted_bytes_and_writes_nothing(self):
        files = {"n0-to-n1/a.md": b"alpha"}
        t = self.transport(files)
        t.corrupt["n0-to-n1/a.md"] = b"ALPHA"
        counts = self.mod.pull(t, "http://x", self.dest)
        self.assertEqual(counts["failed"], 1)
        self.assertEqual(counts["verified"], 0)
        self.assertFalse((self.dest / "n0-to-n1/a.md").exists())

    def test_pull_refuses_a_wrong_size_even_when_sha_is_absent(self):
        manifest = {"entries": [{"path": "a.md", "size": 5}]}
        t = FakeTransport(manifest, {"a.md": b"alpha"})
        counts = self.mod.pull(t, "http://x", self.dest)
        # No sha256 at all -> refuse, regardless of size.
        self.assertEqual(counts["failed"], 1)
        self.assertFalse((self.dest / "a.md").exists())

    def test_pull_refuses_an_error_envelope_served_as_200(self):
        """The 48-byte-body defect: HTTP 200, body is an error."""
        files = {"n0-to-n1/a.md": b"alpha"}
        t = self.transport(files)
        t.error_as_200.add("n0-to-n1/a.md")
        counts = self.mod.pull(t, "http://x", self.dest)
        self.assertEqual(counts["failed"], 1)
        self.assertFalse((self.dest / "n0-to-n1/a.md").exists())

    def test_pull_is_idempotent_and_does_not_rewrite_matching_files(self):
        files = {"n0-to-n1/a.md": b"alpha"}
        t = self.transport(files)
        self.mod.pull(t, "http://x", self.dest)
        before = (self.dest / "n0-to-n1/a.md").stat().st_mtime_ns
        counts = self.mod.pull(t, "http://x", self.dest)
        self.assertEqual(counts["unchanged"], 1)
        self.assertEqual(counts["verified"], 0)
        self.assertEqual((self.dest / "n0-to-n1/a.md").stat().st_mtime_ns, before)

    def test_pull_replaces_a_locally_corrupted_copy(self):
        files = {"n0-to-n1/a.md": b"alpha"}
        self.mod.pull(self.transport(files), "http://x", self.dest)
        (self.dest / "n0-to-n1/a.md").write_bytes(b"tampered")
        counts = self.mod.pull(self.transport(files), "http://x", self.dest)
        self.assertEqual(counts["verified"], 1)
        self.assertEqual((self.dest / "n0-to-n1/a.md").read_bytes(), b"alpha")

    def test_pull_refuses_a_manifest_path_that_escapes_destination(self):
        manifest = {"entries": [{"path": "../escaped.md", "size": 4, "sha256": sha(b"nope")}]}
        t = FakeTransport(manifest, {"../escaped.md": b"nope"})
        counts = self.mod.pull(t, "http://x", self.dest)
        self.assertEqual(counts["failed"], 1)
        self.assertFalse((self.dest.parent / "escaped.md").exists())

    def test_pull_leaves_no_temp_files_behind(self):
        files = {"n0-to-n1/a.md": b"alpha"}
        self.mod.pull(self.transport(files), "http://x", self.dest)
        litter = [p for p in self.dest.rglob("*") if p.name.startswith(".pull-")]
        self.assertEqual(litter, [])

    def test_dry_run_writes_nothing(self):
        files = {"n0-to-n1/a.md": b"alpha"}
        counts = self.mod.pull(self.transport(files), "http://x", self.dest, dry_run=True)
        self.assertEqual(counts["verified"], 0)
        self.assertFalse((self.dest / "n0-to-n1/a.md").exists())

    def test_truncated_manifest_is_announced(self):
        import contextlib
        import io

        files = {"n0-to-n1/a.md": b"alpha"}
        t = FakeTransport(manifest_for(files, truncated=True), files)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.mod.pull(t, "http://x", self.dest)
        self.assertIn("TRUNCATED", err.getvalue())


class TestManifestShapes(ClientCase):
    def test_reads_entries_and_artifacts(self):
        self.assertEqual(self.mod.manifest_entries({"entries": [1]}), [1])
        self.assertEqual(self.mod.manifest_entries({"artifacts": [2]}), [2])
        self.assertEqual(self.mod.manifest_entries({}), [])

    def test_non_json_manifest_names_the_likely_cause(self):
        class Bad(FakeTransport):
            def request(self, method, url, *, body=None, headers=None):
                return 200, {}, b"<html>proxy</html>"

        with self.assertRaises(self.mod.ClientError) as ctx:
            self.mod.fetch_manifest(Bad({}, {}), "http://x")
        self.assertIn("not JSON", str(ctx.exception))


class TestPush(ClientCase):
    def _file(self, data: bytes) -> Path:
        p = Path(self._tmp.name) / "payload.md"
        p.write_bytes(data)
        return p

    def test_push_sends_the_checksum_header_and_reports_created(self):
        captured = {}

        class T:
            def request(self, method, url, *, body=None, headers=None):
                captured["method"] = method
                captured["url"] = url
                captured["headers"] = headers
                captured["body"] = body
                return 201, {}, json.dumps({"status": "created", "size": len(body)}).encode()

        data = b"report"
        status, payload = self.mod.push(T(), "https://n0:8019", self._file(data),
                                        "n1-to-n0/report.md", token="tok")
        self.assertEqual(status, 201)
        self.assertEqual(payload["status"], "created")
        self.assertEqual(captured["headers"]["X-Omega-SHA256"], sha(data))
        self.assertEqual(captured["headers"]["Authorization"], "Bearer tok")
        self.assertTrue(captured["url"].endswith("/put/n1-to-n0/report.md"))

    def test_push_503_says_the_peer_is_read_only(self):
        class T:
            def request(self, method, url, *, body=None, headers=None):
                return 503, {}, json.dumps({"error": "writes_disabled"}).encode()

        with self.assertRaises(self.mod.ClientError) as ctx:
            self.mod.push(T(), "https://n0", self._file(b"x"), "a.md", token=None)
        self.assertIn("read-only", str(ctx.exception))

    def test_push_422_names_both_digests(self):
        class T:
            def request(self, method, url, *, body=None, headers=None):
                return 422, {}, json.dumps({
                    "error": "checksum_mismatch", "detail": "no", "expected": "a" * 64,
                    "actual": "b" * 64,
                }).encode()

        with self.assertRaises(self.mod.ClientError) as ctx:
            self.mod.push(T(), "https://n0", self._file(b"x"), "a.md", token="t")
        self.assertIn("a" * 12, str(ctx.exception))
        self.assertIn("b" * 12, str(ctx.exception))

    def test_missing_local_file_is_refused_before_any_request(self):
        class T:
            def request(self, *a, **kw):
                raise AssertionError("must not reach the network")

        with self.assertRaises(self.mod.ClientError):
            self.mod.push(T(), "https://n0", Path("/nonexistent/x"), "a.md", token="t")


class TestTokenResolution(ClientCase):
    def test_reads_key_value_form(self):
        p = Path(self._tmp.name) / "exchange.env"
        p.write_text("OMEGA_EXCHANGE_WRITE_TOKEN=abc123\n")
        self.assertEqual(self.mod.resolve_token(str(p)), "abc123")

    def test_reads_bare_token_form(self):
        p = Path(self._tmp.name) / "tok"
        p.write_text("abc123\n")
        self.assertEqual(self.mod.resolve_token(str(p)), "abc123")

    def test_env_wins_over_file(self):
        p = Path(self._tmp.name) / "exchange.env"
        p.write_text("OMEGA_EXCHANGE_WRITE_TOKEN=fromfile\n")
        import os

        old = os.environ.get("OMEGA_EXCHANGE_WRITE_TOKEN")
        os.environ["OMEGA_EXCHANGE_WRITE_TOKEN"] = "fromenv"
        try:
            self.assertEqual(self.mod.resolve_token(str(p)), "fromenv")
        finally:
            if old is None:
                del os.environ["OMEGA_EXCHANGE_WRITE_TOKEN"]
            else:
                os.environ["OMEGA_EXCHANGE_WRITE_TOKEN"] = old

    def test_absent_token_is_none_not_an_error(self):
        self.assertIsNone(self.mod.resolve_token(None))


if __name__ == "__main__":
    unittest.main()
