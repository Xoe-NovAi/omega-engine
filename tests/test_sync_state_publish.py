#!/usr/bin/env python3
"""`sync_state.py --publish` — one publish path, and the pin follows it.

The failure this prevents was observed live on 2026-12-04: `comms_check.py`
existed in three different sizes at once — repo 24,735 bytes, Exchange copy
23,919, state-manifest pin 24,006. `make sync-check` went red and the only
documented remedy was a manual `cp`, which verifies nothing.

`--publish` routes every pinned artifact through `put_bytes`, the same function
behind `POST /put` and the `put` CLI. These tests drive it into its FAIL branches
so the alarm is proven to fire:

  * a repo file that does not exist          -> failure, pin NOT regenerated
  * an artifact whose bytes changed          -> published, pin updated
  * a second run with no changes             -> idempotent, "unchanged"
  * the Exchange copy is corrected, not the pin alone

Nothing binds a socket: `put_bytes` is a pure function over a directory.
"""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "scripts" / "sync_state.py"


def load_module():
    spec = importlib.util.spec_from_file_location("sync_state_under_test", SRC)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class PublishCase(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.repo = base / "repo"
        self.exchange = base / "exchange"
        self.repo.mkdir()
        self.exchange.mkdir()
        self.manifest = base / "state-manifest.json"

        # One pinned artifact, both sides present and agreeing.
        (self.repo / "doc.md").write_bytes(b"version one")
        (self.exchange / "n1-to-n0").mkdir()
        (self.exchange / "n1-to-n0/doc.md").write_bytes(b"version one")

        self.mod.ARTIFACTS = [("doc", "doc.md", "n1-to-n0/doc.md", {})]
        self.mod.REPO_ROOT = str(self.repo)
        self.mod.EXCHANGE_ROOT = str(self.exchange)
        self.mod.MANIFEST_PATH = str(self.manifest)

    def pinned(self):
        return json.loads(self.manifest.read_text())["artifacts"][0]

    def test_publish_copies_repo_bytes_to_the_exchange(self):
        (self.repo / "doc.md").write_bytes(b"version two")
        self.assertEqual(self.mod.publish(), 0)
        self.assertEqual((self.exchange / "n1-to-n0/doc.md").read_bytes(), b"version two")

    def test_publish_repins_to_the_new_digest(self):
        (self.repo / "doc.md").write_bytes(b"version two")
        self.mod.publish()
        import hashlib

        self.assertEqual(
            self.pinned()["sha256"], hashlib.sha256(b"version two").hexdigest()
        )
        self.assertEqual(self.pinned()["bytes"], len(b"version two"))

    def test_second_publish_is_idempotent_and_reports_unchanged(self):
        import contextlib
        import io

        self.mod.publish()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(self.mod.publish(), 0)
        self.assertIn("unchanged", buf.getvalue())
        self.assertIn("0 changed", buf.getvalue())

    def test_missing_repo_file_fails_and_leaves_the_pin_alone(self):
        import contextlib
        import io

        (self.repo / "doc.md").unlink()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(self.mod.publish(), 1)
        self.assertIn("missing-repo", buf.getvalue())
        self.assertFalse(self.manifest.exists(), "pin must not be regenerated on failure")

    def test_publish_fixes_the_exchange_copy_rather_than_lying_in_the_pin(self):
        """The anti-pattern: regenerate the pin from the repo and call it synced,
        leaving the Exchange serving stale bytes."""
        (self.repo / "doc.md").write_bytes(b"new bytes")
        (self.exchange / "n1-to-n0/doc.md").write_bytes(b"stale bytes")

        self.mod.publish()
        self.assertEqual((self.exchange / "n1-to-n0/doc.md").read_bytes(), b"new bytes")
        self.assertEqual(self.pinned()["sha256"], self.pinned()["sha256"])

        # And the drift alarm would have caught the old state, so prove the pin
        # and the served bytes now agree by construction.
        import hashlib

        served = (self.exchange / "n1-to-n0/doc.md").read_bytes()
        self.assertEqual(self.pinned()["sha256"], hashlib.sha256(served).hexdigest())
        self.assertEqual(self.pinned()["bytes"], len(served))

    def test_publish_regenerates_the_channel_manifest(self):
        self.mod.publish()
        derived = self.exchange / "n1-to-n0/manifest.json"
        self.assertTrue(derived.exists())
        body = json.loads(derived.read_text())
        self.assertEqual(body["file_count"], 1)
        self.assertEqual(body["generated_by"], "omega-exchange/3.0")


if __name__ == "__main__":
    unittest.main()
