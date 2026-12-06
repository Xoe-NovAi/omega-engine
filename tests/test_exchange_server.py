#!/usr/bin/env python3
"""Exchange origin v3 — negative controls for invariants I1–I6.

A gate that only ever says PASS is decoration. Each test here drives an invariant
into its FAIL branch, then back into PASS so the alarm is proven to be specific.
Nothing binds a socket: the pure functions are called directly, and the route
handlers are driven through a minimal fake request.

The production failures these tests exist to prevent (all observed 2026-12-04):
  * I1 — `n1-to-n0/manifest.json` went stale at 58 entries while the root
    manifest held 469, and N0's intake reads the directory manifest.
  * I2 — the origin had no write verb at all, so "N1 publishes to N0" was not
    expressible and the two nodes built incompatible designs.
  * I3 — sha256 was asserted on write and never on read, so drift was silent.
"""

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "scripts" / "omega_exchange_server.py"


def load_module():
    spec = importlib.util.spec_from_file_location("exchange_server_under_test", SRC)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeClient:
    host = "127.0.0.1"


class FakeURL:
    def __init__(self, path: str):
        self.path = path


class FakeRequest:
    """The smallest surface the handlers actually touch."""

    def __init__(self, path="/", method="GET", headers=None, query=None, params=None, body=b""):
        self.url = FakeURL(path)
        self.method = method
        self.headers = headers or {}
        self.query_params = query or {}
        self.path_params = params or {}
        self._body = body
        self.client = FakeClient()

    async def body(self):
        return self._body


def body_of(response):
    return json.loads(response.body)


class ExchangeTestCase(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.mod._hash_cache.clear()
        self.mod._manifest_cache.update({"key": None, "entries": []})
        self._orig_root = self.mod.ROOT
        self._orig_token = self.mod.WRITE_TOKEN
        self.mod.ROOT = self.root

    def tearDown(self):
        self.mod.ROOT = self._orig_root
        self.mod.WRITE_TOKEN = self._orig_token
        self._tmp.cleanup()

    # helpers ---------------------------------------------------------------
    def publish(self, rel, data, *, expected=None, root=None):
        return self.mod.put_bytes(rel, data, expected if expected is not None else sha(data),
                                  root=root or self.root)

    def write(self, rel, data: bytes):
        """A file that arrived through a legitimate publish (fixture baseline)."""
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        self.mod._ledger_append(self.root, rel, len(data), sha(data), "test-fixture")
        return p

    def drop(self, rel, data: bytes):
        """A file that appeared on disk with no publish record — untrusted."""
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p


class TestI1OneManifestAuthor(ExchangeTestCase):
    def test_prefix_view_equals_filter_of_full_manifest(self):
        self.write("n1-to-n0/a.md", b"alpha")
        self.write("n0-to-n1/b.md", b"beta")
        full = self.mod.build_manifest_payload(self.root)
        pref = self.mod.build_manifest_payload(self.root, prefix="n1-to-n0/")
        self.assertEqual(pref["total"], 1)
        self.assertEqual([e["path"] for e in pref["entries"]], ["n1-to-n0/a.md"])
        self.assertEqual(full["total"], 2)

    def test_directory_manifest_is_derived_and_never_lists_itself(self):
        self.write("n1-to-n0/a.md", b"alpha")
        self.mod.write_dir_manifests(self.root)
        body = json.loads((self.root / "n1-to-n0/manifest.json").read_text())
        self.assertEqual(body["schema_version"], self.mod.SCHEMA_VERSION)
        self.assertEqual(body["generated_by"], self.mod.SERVICE_NAME)
        self.assertEqual(body["source"], "/manifest.json?prefix=n1-to-n0/")
        self.assertEqual(body["file_count"], 1)
        self.assertEqual([f["path"] for f in body["files"]], ["a.md"])
        self.assertNotIn("manifest.json", [f["path"] for f in body["files"]])
        # The stamp is real: it must equal the digest of the files it lists.
        expected = self.mod._entries_digest(
            [{"path": f["path"], "size": f["size_bytes"], "sha256": f["sha256"]}
             for f in body["files"]]
        )
        self.assertEqual(body["manifest_sha256"], expected)

    def test_regenerating_picks_up_a_new_file_the_stale_manifest_bug(self):
        self.write("n1-to-n0/a.md", b"alpha")
        self.mod.write_dir_manifests(self.root)
        before = json.loads((self.root / "n1-to-n0/manifest.json").read_text())
        self.assertEqual(before["file_count"], 1)

        self.write("n1-to-n0/NEW_REPORT.md", b"the report N0 could not find")
        self.mod.write_dir_manifests(self.root)
        after = json.loads((self.root / "n1-to-n0/manifest.json").read_text())
        self.assertEqual(after["file_count"], 2)
        self.assertIn("NEW_REPORT.md", [f["path"] for f in after["files"]])
        self.assertNotEqual(before["manifest_sha256"], after["manifest_sha256"])

    def test_direction_is_derived_from_node_identity_not_stored(self):
        self.mod.NODE_NAME = "n1"
        try:
            self.assertEqual(self.mod._direction_for("n1-to-n0"), "outbound")
            self.assertEqual(self.mod._direction_for("n0-to-n1"), "inbound")
            self.assertEqual(self.mod._direction_for("assets"), "unknown")
        finally:
            self.mod.NODE_NAME = "n0"
        # The same directory reads differently on the other node — which is why
        # storing `direction` as a field was wrong.
        self.assertEqual(self.mod._direction_for("n1-to-n0"), "inbound")

    def test_only_channel_directories_get_a_derived_manifest(self):
        self.write("n1-to-n0/a.md", b"alpha")
        self.write("n1-to-n0/bundle/deep/b.md", b"beta")
        self.write("scripts/tool.py", b"# not a channel")
        written = self.mod.write_dir_manifests(self.root)
        self.assertEqual(written, ["n1-to-n0/manifest.json"])
        self.assertFalse((self.root / "n1-to-n0/bundle/manifest.json").exists())
        self.assertFalse((self.root / "scripts/manifest.json").exists())

    def test_channel_manifest_covers_nested_paths_without_extra_files(self):
        self.write("n1-to-n0/a.md", b"alpha")
        self.write("n1-to-n0/bundle/deep/b.md", b"beta")
        self.mod.write_dir_manifests(self.root)
        body = json.loads((self.root / "n1-to-n0/manifest.json").read_text())
        self.assertEqual(body["file_count"], 2)
        self.assertEqual(
            sorted(f["path"] for f in body["files"]),
            ["a.md", "bundle/deep/b.md"],
        )

    def test_manifest_does_not_advertise_an_unpublished_file(self):
        """Found in the first sandbox run: `smuggled.md` was listed and would
        have been downloaded and byte-verified by a peer, even though it never
        passed through the publish path. The manifest is an advertisement; the
        ledger decides what may be advertised."""
        self.write("n1-to-n0/real.md", b"published")
        self.drop("n1-to-n0/smuggled.md", b"never published")
        paths = [e["path"] for e in self.mod.build_manifest_payload(self.root)["entries"]]
        self.assertEqual(paths, ["n1-to-n0/real.md"])

    def test_state_reports_the_unlisted_count_and_a_sample(self):
        self.write("n1-to-n0/real.md", b"published")
        self.drop("n1-to-n0/smuggled.md", b"never published")
        payload = self.mod.state_payload(self.root)
        self.assertEqual(payload["total_files"], 2)
        self.assertEqual(payload["published_files"], 1)
        self.assertEqual(payload["unlisted_on_disk"], 1)
        self.assertEqual(payload["unlisted_sample"], ["n1-to-n0/smuggled.md"])

    def test_manifest_carries_its_own_digest(self):
        self.write("n1-to-n0/a.md", b"alpha")
        body = self.mod.build_manifest_payload(self.root)
        self.assertEqual(
            body["manifest_sha256"],
            self.mod._entries_digest(body["entries"]),
        )


class TestI2OnePublishPath(ExchangeTestCase):
    def test_publish_without_checksum_is_refused_and_writes_nothing(self):
        code, body = self.mod.put_bytes("n1-to-n0/x.md", b"data", None, root=self.root)
        self.assertEqual(code, 428)
        self.assertEqual(body["error"], "checksum_required")
        self.assertFalse((self.root / "n1-to-n0/x.md").exists())

    def test_publish_with_wrong_checksum_is_refused_and_writes_nothing(self):
        code, body = self.mod.put_bytes("n1-to-n0/x.md", b"data", sha(b"other"), root=self.root)
        self.assertEqual(code, 422)
        self.assertEqual(body["error"], "checksum_mismatch")
        self.assertEqual(body["actual"], sha(b"data"))
        self.assertFalse((self.root / "n1-to-n0/x.md").exists())

    def test_publish_creates_and_is_read_back(self):
        code, body = self.publish("n1-to-n0/x.md", b"data")
        self.assertEqual(code, 201)
        self.assertEqual(body["status"], "created")
        self.assertEqual((self.root / "n1-to-n0/x.md").read_bytes(), b"data")

    def test_publish_is_idempotent(self):
        self.publish("n1-to-n0/x.md", b"data")
        code, body = self.publish("n1-to-n0/x.md", b"data")
        self.assertEqual(code, 200)
        self.assertEqual(body["status"], "unchanged")

    def test_unchanged_publish_still_records_the_promise(self):
        """A file already on disk with the right bytes but no ledger row could
        never verify as `match`. The `unchanged` path must record it."""
        path = self.drop("n1-to-n0/x.md", b"data")
        self.assertEqual(self.mod.verify_path("n1-to-n0/x.md", root=self.root)[1]["status"], "unlisted")
        code, body = self.publish("n1-to-n0/x.md", b"data")
        self.assertEqual(code, 200)
        self.assertEqual(body["status"], "unchanged")
        self.assertEqual(self.mod.verify_path("n1-to-n0/x.md", root=self.root)[1]["status"], "match")
        self.assertEqual(path.read_bytes(), b"data")

    def test_publish_overwrites_with_a_different_payload(self):
        self.publish("n1-to-n0/x.md", b"one")
        code, body = self.publish("n1-to-n0/x.md", b"two")
        self.assertEqual(code, 201)
        self.assertEqual(body["status"], "updated")
        self.assertEqual((self.root / "n1-to-n0/x.md").read_bytes(), b"two")

    def test_publish_refuses_path_escape(self):
        outside = self.root.parent / "escaped.md"
        code, body = self.publish("../escaped.md", b"nope")
        self.assertEqual(code, 422)
        self.assertEqual(body["error"], "path_escape")
        self.assertFalse(outside.exists())

    def test_python_bytecode_is_never_an_artifact(self):
        """The unit runs with --app-dir $ROOT/scripts, so __pycache__ lands inside
        the artifact tree. Publishing it would make every restart look like a
        content change and leave permanently unlisted files."""
        self.write("n1-to-n0/a.md", b"alpha")
        self.drop("scripts/__pycache__/mod.cpython-314.pyc", b"\x00bytecode")
        self.drop("scripts/legacy.pyc", b"\x00bytecode")
        paths = [e["path"] for e in self.mod.build_manifest_payload(self.root)["entries"]]
        self.assertEqual(paths, ["n1-to-n0/a.md"])
        self.assertEqual(self.mod.state_payload(self.root)["total_files"], 1)

    def test_staging_files_never_appear_in_the_manifest(self):
        self.write("n1-to-n0/a.md", b"alpha")
        self.drop(f"n1-to-n0/{self.mod.TMP_PREFIX}deadbeef", b"half-written")
        paths = [e["path"] for e in self.mod.build_manifest_payload(self.root)["entries"]]
        self.assertEqual(paths, ["n1-to-n0/a.md"])

    def test_publish_leaves_no_temp_litter(self):
        self.publish("n1-to-n0/x.md", b"data")
        litter = [p for p in self.root.rglob("*") if p.name.startswith(self.mod.TMP_PREFIX)]
        self.assertEqual(litter, [])

    def test_cli_put_uses_the_same_rules_and_verifies_on_read(self):
        src = self.root / "source.md"
        src.write_bytes(b"cli payload")
        rc = self.mod._cli_put(
            [str(src), "n1-to-n0/cli.md", "--root", str(self.root), "--no-derived-manifests"]
        )
        self.assertEqual(rc, 0)
        self.assertEqual((self.root / "n1-to-n0/cli.md").read_bytes(), b"cli payload")


class TestI3VerifyOnRead(ExchangeTestCase):
    def test_verify_matches_after_publish(self):
        self.publish("n1-to-n0/x.md", b"data")
        code, body = self.mod.verify_path("n1-to-n0/x.md", root=self.root)
        self.assertEqual(code, 200)
        self.assertEqual(body["status"], "match")

    def test_verify_detects_drift_the_silent_corruption(self):
        self.publish("n1-to-n0/x.md", b"data")
        # Corrupt in place, exactly as a bad copy or a partial rsync would.
        (self.root / "n1-to-n0/x.md").write_bytes(b"DATA")
        code, body = self.mod.verify_path("n1-to-n0/x.md", root=self.root)
        self.assertEqual(code, 409)
        self.assertEqual(body["status"], "drift")
        self.assertEqual(body["sha256_published"], sha(b"data"))
        self.assertEqual(body["sha256_on_disk"], sha(b"DATA"))

    def test_verify_reports_unlisted_rather_than_pretending(self):
        self.drop("n1-to-n0/smuggled.md", b"not published through put")
        code, body = self.mod.verify_path("n1-to-n0/smuggled.md", root=self.root)
        self.assertEqual(code, 409)
        self.assertEqual(body["status"], "unlisted")
        self.assertIn("sha256_on_disk", body)

    def test_verify_drift_names_both_digests_and_the_publisher(self):
        self.publish("n1-to-n0/x.md", b"data")
        (self.root / "n1-to-n0/x.md").write_bytes(b"DATA")
        code, body = self.mod.verify_path("n1-to-n0/x.md", root=self.root)
        self.assertEqual(code, 409)
        self.assertEqual(body["sha256_published"], sha(b"data"))
        self.assertEqual(body["sha256_on_disk"], sha(b"DATA"))
        self.assertIn("published_at", body)

    def test_bootstrap_makes_pre_existing_artifacts_verifiable(self):
        self.drop("n1-to-n0/legacy.md", b"was here before the ledger")
        self.assertEqual(self.mod.verify_path("n1-to-n0/legacy.md", root=self.root)[1]["status"], "unlisted")
        count = self.mod.ledger_bootstrap(self.root)
        self.assertEqual(count, 1)
        code, body = self.mod.verify_path("n1-to-n0/legacy.md", root=self.root)
        self.assertEqual(code, 200)
        self.assertEqual(body["status"], "match")

    def test_bootstrap_is_idempotent_and_never_launders_drift(self):
        self.drop("n1-to-n0/legacy.md", b"original")
        self.assertEqual(self.mod.ledger_bootstrap(self.root), 1)
        self.assertEqual(self.mod.ledger_bootstrap(self.root), 0)

        # Bytes change on disk with no publish. Bootstrap must NOT re-bless them.
        (self.root / "n1-to-n0/legacy.md").write_bytes(b"tampered")
        self.assertEqual(self.mod.ledger_bootstrap(self.root), 0)
        code, body = self.mod.verify_path("n1-to-n0/legacy.md", root=self.root)
        self.assertEqual(code, 409)
        self.assertEqual(body["status"], "drift")

    def test_ledger_is_not_an_artifact_and_is_not_served(self):
        self.publish("n1-to-n0/x.md", b"data")
        paths = [e["path"] for e in self.mod.build_manifest_payload(self.root)["entries"]]
        self.assertFalse(any(p.startswith(self.mod.LEDGER_DIR) for p in paths))

    def test_scripts_dir_is_reserved_service_state_not_an_artifact(self):
        """N0 hardening: the server's own install dir must never be scanned or served.
        Serving it exposes the implementation; scanning it makes restarts look like changes."""
        self.publish("n1-to-n0/x.md", b"data")
        self.drop("scripts/omega_exchange_server.py", b"# server source")
        paths = [e["path"] for e in self.mod.build_manifest_payload(self.root)["entries"]]
        self.assertFalse(any(p.startswith("scripts/") for p in paths))
        # direct stat: it exists on disk but is not a publishable artifact
        self.assertTrue((self.root / "scripts/omega_exchange_server.py").exists())

    def test_verify_reports_missing(self):
        code, body = self.mod.verify_path("n1-to-n0/absent.md", root=self.root)
        self.assertEqual(code, 404)
        self.assertEqual(body["status"], "missing")

    def test_verify_refuses_path_escape(self):
        code, body = self.mod.verify_path("../etc/passwd", root=self.root)
        self.assertEqual(code, 422)
        self.assertEqual(body["error"], "path_escape")


class TestI4IncrementalPull(ExchangeTestCase):
    def test_limit_and_offset_paginate_without_losing_entries(self):
        for i in range(5):
            self.write(f"n1-to-n0/f{i}.md", f"body-{i}".encode())
        page1 = self.mod.build_manifest_payload(self.root, limit=2)
        self.assertEqual(page1["count"], 2)
        self.assertEqual(page1["total"], 5)
        self.assertEqual(page1["next_offset"], 2)
        page2 = self.mod.build_manifest_payload(self.root, limit=2, offset=2)
        self.assertEqual(page2["next_offset"], 4)
        page3 = self.mod.build_manifest_payload(self.root, limit=2, offset=4)
        self.assertIsNone(page3["next_offset"])
        seen = [e["path"] for p in (page1, page2, page3) for e in p["entries"]]
        self.assertEqual(len(seen), 5)
        self.assertEqual(len(set(seen)), 5)

    def test_since_filters_by_instant(self):
        self.write("n1-to-n0/old.md", b"old")
        payload = self.mod.build_manifest_payload(self.root)
        stamp = payload["entries"][0]["modified_utc"]
        self.assertEqual(self.mod.build_manifest_payload(self.root, since=stamp)["total"], 1)
        future = "2999-01-01T00:00:00Z"
        self.assertEqual(self.mod.build_manifest_payload(self.root, since=future)["total"], 0)

    def test_unparseable_since_raises_rather_than_silently_matching(self):
        with self.assertRaises(ValueError):
            self.mod._parse_ts("yesterday-ish")

    def test_state_is_cheap_and_changes_when_bytes_change(self):
        self.write("n1-to-n0/a.md", b"alpha")
        before = self.mod.state_payload(self.root)
        self.assertEqual(before["total_files"], 1)
        self.assertEqual(before["prefixes"][0]["prefix"], "n1-to-n0")
        self.assertEqual(before["prefixes"][0]["count"], 1)

        self.write("n1-to-n0/a.md", b"alpha changed")
        after = self.mod.state_payload(self.root)
        self.assertNotEqual(before["fingerprint"], after["fingerprint"])


class TestI5CheapHonestHealth(ExchangeTestCase):
    def test_healthz_never_walks_or_hashes_the_tree(self):
        """Prove O(1) by making the expensive paths explode."""
        self.write("n1-to-n0/a.md", b"alpha")

        def explode(*_a, **_kw):
            raise AssertionError("/healthz must not walk or hash the tree")

        self.mod._scan = explode
        self.mod._sha256 = explode
        self.mod._build_manifest = explode
        self.mod.WRITE_TOKEN = ""

        import anyio

        response = anyio.run(self.mod.healthz, FakeRequest(path="/healthz"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body_of(response)["status"], "ok")

    def test_healthz_reports_degraded_when_root_is_absent(self):
        import anyio

        self.mod.ROOT = self.root / "does-not-exist"
        response = anyio.run(self.mod.healthz, FakeRequest(path="/healthz"))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(body_of(response)["status"], "degraded")


class TestI6DefaultDenyWrites(ExchangeTestCase):
    def test_put_is_503_when_no_token_is_configured(self):
        import anyio

        self.mod.WRITE_TOKEN = ""
        req = FakeRequest(path="/put/n1-to-n0/x.md", method="POST", body=b"data")
        req.path_params = {"path": "n1-to-n0/x.md"}
        req.headers = {"x-omega-sha256": sha(b"data")}
        response = anyio.run(self.mod.put, req)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(body_of(response)["error"], "writes_disabled")
        self.assertFalse((self.root / "n1-to-n0/x.md").exists())

    def test_put_is_401_with_the_wrong_bearer(self):
        import anyio

        self.mod.WRITE_TOKEN = "correct-token"
        req = FakeRequest(path="/put/n1-to-n0/x.md", method="POST", body=b"data")
        req.path_params = {"path": "n1-to-n0/x.md"}
        req.headers = {
            "authorization": "Bearer wrong-token",
            "x-omega-sha256": sha(b"data"),
        }
        response = anyio.run(self.mod.put, req)
        self.assertEqual(response.status_code, 401)
        self.assertFalse((self.root / "n1-to-n0/x.md").exists())

    def test_put_succeeds_with_the_right_bearer_and_regenerates_dir_manifests(self):
        import anyio

        self.mod.WRITE_TOKEN = "correct-token"
        payload = b"published over http"
        req = FakeRequest(path="/put/n1-to-n0/x.md", method="POST", body=payload)
        req.path_params = {"path": "n1-to-n0/x.md"}
        req.headers = {
            "authorization": "Bearer correct-token",
            "x-omega-sha256": sha(payload),
        }
        response = anyio.run(self.mod.put, req)
        self.assertEqual(response.status_code, 201)
        self.assertEqual((self.root / "n1-to-n0/x.md").read_bytes(), payload)
        derived = self.root / "n1-to-n0/manifest.json"
        self.assertTrue(derived.exists())
        self.assertEqual(json.loads(derived.read_text())["file_count"], 1)

    def test_put_refuses_a_body_over_the_cap(self):
        import anyio

        self.mod.WRITE_TOKEN = "correct-token"
        self.mod.MAX_PUT_BYTES = 8
        req = FakeRequest(path="/put/n1-to-n0/big.md", method="POST", body=b"0123456789")
        req.path_params = {"path": "n1-to-n0/big.md"}
        req.headers = {
            "authorization": "Bearer correct-token",
            "x-omega-sha256": sha(b"0123456789"),
        }
        response = anyio.run(self.mod.put, req)
        self.assertEqual(response.status_code, 413)
        self.assertFalse((self.root / "n1-to-n0/big.md").exists())


class TestRouteWiring(ExchangeTestCase):
    """The pure functions were green while the HANDLERS were broken.

    Both defects found by the first sandbox run lived in the wiring, not the
    logic: `run_sync(verify_path, rel, root=ROOT)` raised TypeError because
    run_sync takes no kwargs, and `error_envelope(..., **body)` raised TypeError
    because `body["detail"]` collided with the `detail` parameter — turning a 422
    into a 500. Neither is reachable by calling verify_path/put_bytes directly.
    """

    def test_verify_route_answers_json_not_500(self):
        import anyio

        self.publish("n1-to-n0/x.md", b"data")
        req = FakeRequest(path="/verify/n1-to-n0/x.md", params={"path": "n1-to-n0/x.md"})
        response = anyio.run(self.mod.verify, req)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body_of(response)["status"], "match")

    def test_verify_route_reports_drift_with_a_409(self):
        import anyio

        self.publish("n1-to-n0/x.md", b"data")
        (self.root / "n1-to-n0/x.md").write_bytes(b"DATA")
        req = FakeRequest(path="/verify/n1-to-n0/x.md", params={"path": "n1-to-n0/x.md"})
        response = anyio.run(self.mod.verify, req)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(body_of(response)["status"], "drift")

    def test_put_route_returns_422_not_500_on_checksum_mismatch(self):
        import anyio

        self.mod.WRITE_TOKEN = "correct-token"
        req = FakeRequest(path="/put/n1-to-n0/x.md", method="POST", body=b"data")
        req.path_params = {"path": "n1-to-n0/x.md"}
        req.headers = {
            "authorization": "Bearer correct-token",
            "x-omega-sha256": sha(b"other"),
        }
        response = anyio.run(self.mod.put, req)
        self.assertEqual(response.status_code, 422)
        payload = body_of(response)
        self.assertEqual(payload["error"], "checksum_mismatch")
        self.assertEqual(payload["actual"], sha(b"data"))
        self.assertFalse((self.root / "n1-to-n0/x.md").exists())

    def test_put_route_returns_428_when_the_checksum_header_is_absent(self):
        import anyio

        self.mod.WRITE_TOKEN = "correct-token"
        req = FakeRequest(path="/put/n1-to-n0/x.md", method="POST", body=b"data")
        req.path_params = {"path": "n1-to-n0/x.md"}
        req.headers = {"authorization": "Bearer correct-token"}
        response = anyio.run(self.mod.put, req)
        self.assertEqual(response.status_code, 428)
        self.assertEqual(body_of(response)["error"], "checksum_required")
        self.assertFalse((self.root / "n1-to-n0/x.md").exists())

    def test_error_envelope_never_collides_with_a_payload_key(self):
        response = self.mod.error_envelope(
            422, "checksum_mismatch", "detail text", detail="duplicate", status="dup"
        )
        payload = body_of(response)
        self.assertEqual(payload["error"], "checksum_mismatch")
        self.assertEqual(payload["status"], 422)
        self.assertEqual(response.headers["x-omega-error"], "1")


class TestManifestCacheCorrectness(ExchangeTestCase):
    def test_same_size_rewrite_with_preserved_mtime_is_still_detected(self):
        """v2's key was (max_mtime, count) and `shutil.copy2` preserves mtime."""
        path = self.write("n1-to-n0/x.md", b"aaaa")
        first = self.mod.build_manifest_payload(self.root)
        stat = path.stat()

        path.write_bytes(b"bbbb")           # same size
        import os
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))  # same mtime

        second = self.mod.build_manifest_payload(self.root)
        self.assertNotEqual(first["entries"][0]["sha256"], second["entries"][0]["sha256"])

    def test_truncation_is_reported_not_silent(self):
        self.mod.MANIFEST_MAX_ENTRIES = 1
        try:
            self.write("n1-to-n0/a.md", b"a")
            self.write("n1-to-n0/b.md", b"b")
            payload = self.mod.build_manifest_payload(self.root)
            self.assertEqual(payload["count"], 1)
            self.assertEqual(payload["scanned_entries"], 2)
            self.assertTrue(payload["truncated"])
        finally:
            self.mod.MANIFEST_MAX_ENTRIES = 20000


if __name__ == "__main__":
    unittest.main()
