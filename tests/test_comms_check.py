#!/usr/bin/env python3
"""comms-check gate — negative controls.

A gate that only ever says PASS is decoration. Each test here drives the gate
into its FAIL branch so the alarm is proven to fire, then into its PASS branch
so the alarm is proven to be specific. Nothing touches the network: `http_get`
and `hub_call` are replaced with in-memory fakes.

The two defects this gate exists to catch, both observed live on 2026-12-03:
  * `exchange_verify` — bytes that differ from the pinned sha256, and a fetch
    that returns an error body with HTTP 200 (the historical 48-byte defect).
  * `hub_write_persistence` — the hub answering `read` while `read_by` stays
    empty. That is how `ho_c67038b4092e` survived two "read" acks.
"""

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "scripts" / "comms_check.py"


def load_module():
    spec = importlib.util.spec_from_file_location("comms_check_under_test", SRC)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Args:
    exchange_url = "http://fake"
    hub_url = "http://fake"
    state_manifest = ""
    timeout = 1.0
    stale_hours = 1.0
    rtt_limit = 1.0
    rtt_deadline = 1.0
    insecure = False


class BaseCase(unittest.TestCase):
    def setUp(self):
        self.cc = load_module()
        self.args = Args()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.args.state_manifest = str(Path(self.tmp.name) / "state-manifest.json")

    def write_state_manifest(self, entries):
        Path(self.args.state_manifest).write_text(json.dumps({"artifacts": entries}))

    def run_check(self, fn, *extra):
        report = self.cc.Report()
        with contextlib.redirect_stdout(io.StringIO()):
            fn(report, self.args, *extra)
        return report


class TestExchangeVerify(BaseCase):
    def test_passes_when_bytes_match_pin(self):
        body = b"pinned-payload"
        sha = self.cc.sha256_bytes(body)
        self.write_state_manifest(
            [{"path": "n1-to-n0/a.md", "sha256": sha, "bytes": len(body)}]
        )
        self.cc.http_get = lambda url, timeout, insecure: (200, body)
        report = self.run_check(self.cc.check_exchange_verify, None)
        self.assertTrue(report.ok, [c for c in report.checks])

    def test_fails_on_sha_mismatch(self):
        body = b"tampered-payload"
        self.write_state_manifest(
            [{"path": "n1-to-n0/a.md", "sha256": "0" * 64, "bytes": len(body)}]
        )
        self.cc.http_get = lambda url, timeout, insecure: (200, body)
        report = self.run_check(self.cc.check_exchange_verify, None)
        self.assertFalse(report.ok)
        self.assertIn("sha256", report.checks[-1]["detail"])

    def test_fails_on_error_body_served_as_success(self):
        """The 48-byte ASCII body that once passed for a zip download."""
        good = b"real-artifact"
        sha = self.cc.sha256_bytes(good)
        self.write_state_manifest(
            [{"path": "n1-to-n0/a.md", "sha256": sha, "bytes": len(good)}]
        )
        error_body = b"client sent an HTTP request to an HTTPS server\n"[:48]
        self.cc.http_get = lambda url, timeout, insecure: (200, error_body)
        report = self.run_check(self.cc.check_exchange_verify, None)
        self.assertFalse(report.ok)
        self.assertIn("size", report.checks[-1]["detail"])

    def test_fails_on_non_200(self):
        self.write_state_manifest([{"path": "n1-to-n0/a.md", "sha256": "0" * 64}])
        self.cc.http_get = lambda url, timeout, insecure: (404, b'{"error":1}')
        report = self.run_check(self.cc.check_exchange_verify, None)
        self.assertFalse(report.ok)
        self.assertTrue(
            any("HTTP 404" in f for f in report.checks[-1]["failures"]),
            report.checks[-1]["failures"],
        )

    def test_fails_when_origin_manifest_disagrees_using_the_real_entries_shape(self):
        """The origin serves `entries`; the older test only ever built
        `artifacts`, so the cross-check was dead against production."""
        body = b"payload"
        sha = self.cc.sha256_bytes(body)
        self.write_state_manifest(
            [{"path": "n1-to-n0/a.md", "sha256": sha, "bytes": len(body)}]
        )
        self.cc.http_get = lambda url, timeout, insecure: (200, body)
        origin = {"entries": [{"path": "n1-to-n0/a.md", "sha256": "f" * 64, "size": len(body)}]}
        report = self.run_check(self.cc.check_exchange_verify, origin)
        self.assertFalse(report.ok)
        self.assertTrue(
            any("origin manifest sha256" in f for f in report.checks[-1]["failures"]),
            report.checks[-1]["failures"],
        )

    def test_passes_when_origin_entries_agree(self):
        body = b"payload"
        sha = self.cc.sha256_bytes(body)
        self.write_state_manifest(
            [{"path": "n1-to-n0/a.md", "sha256": sha, "bytes": len(body)}]
        )
        self.cc.http_get = lambda url, timeout, insecure: (200, body)
        origin = {"entries": [{"path": "n1-to-n0/a.md", "sha256": sha, "size": len(body)}]}
        report = self.run_check(self.cc.check_exchange_verify, origin)
        self.assertTrue(report.ok, report.checks[-1])

    def test_fails_when_origin_manifest_disagrees(self):
        body = b"payload"
        sha = self.cc.sha256_bytes(body)
        self.write_state_manifest(
            [{"path": "n1-to-n0/a.md", "sha256": sha, "bytes": len(body)}]
        )
        self.cc.http_get = lambda url, timeout, insecure: (200, body)
        origin = {"artifacts": [{"path": "n1-to-n0/a.md", "sha256": "f" * 64, "size": len(body)}]}
        report = self.run_check(self.cc.check_exchange_verify, origin)
        self.assertFalse(report.ok)
        self.assertTrue(
            any("origin manifest" in f for f in report.checks[-1]["failures"]),
            report.checks[-1]["failures"],
        )


class TestHubUnread(BaseCase):
    def _entry(self, packet_id, age_hours, skew=None, read_by=None):
        from datetime import datetime, timedelta, timezone

        created = datetime.now(timezone.utc) - timedelta(hours=age_hours)
        entry = {
            "packet_id": packet_id,
            "created_at_utc": created.isoformat(),
            "read_by": read_by or {},
            "task": "x",
        }
        if skew is not None:
            entry["time_diagnostics"] = {"clock_skew_s": skew}
        return entry

    def test_fails_on_provably_stale_unread(self):
        report = self.run_check(
            self.cc.check_hub_unread, [self._entry("ho_a", 3.0, skew=0)]
        )
        self.assertFalse(report.ok)

    def test_passes_when_recent(self):
        report = self.run_check(
            self.cc.check_hub_unread, [self._entry("ho_a", 0.2, skew=0)]
        )
        self.assertTrue(report.ok)

    def test_skips_when_peer_clock_skew_makes_age_unmeasurable(self):
        """A WARN, not a FAIL: do not assert what you cannot measure."""
        report = self.run_check(
            self.cc.check_hub_unread, [self._entry("ho_a", 3.0, skew=7154)]
        )
        self.assertTrue(report.ok)
        self.assertTrue(any("not measurable" in w for w in report.warnings))

    def test_ignores_read_packets(self):
        report = self.run_check(
            self.cc.check_hub_unread,
            [self._entry("ho_a", 30.0, skew=0, read_by={"lilith-n1": "2026-12-03"})],
        )
        self.assertTrue(report.ok)


class TestHubWritePersistence(BaseCase):
    def _patch_hub(self, packets, on_read=None):
        calls = []

        def fake(url, name, arguments, timeout, insecure):
            calls.append(arguments)
            action = arguments.get("action")
            packet_id = arguments.get("packet_id")
            if action == "get":
                return {"packet": dict(packets[packet_id])}
            if action == "read" and on_read:
                on_read(packets, packet_id)
            return {"status": "ok"}

        self.cc.hub_call = fake
        return calls

    def test_passes_when_read_persists(self):
        packets = {"ho_a": {"packet_id": "ho_a", "read_by": {}}}

        def do_read(store, pid):
            store[pid]["read_by"] = {"lilith-n1": "2026-12-03T12:00:00+00:00"}

        self._patch_hub(packets, on_read=do_read)
        report = self.run_check(
            self.cc.check_hub_write_persistence, [{"packet_id": "ho_a", "read_by": {}}]
        )
        self.assertTrue(report.ok)

    def test_fails_when_hub_acks_but_nothing_changes(self):
        packets = {"ho_a": {"packet_id": "ho_a", "read_by": {}}}
        self._patch_hub(packets, on_read=lambda store, pid: None)
        report = self.run_check(
            self.cc.check_hub_write_persistence, [{"packet_id": "ho_a", "read_by": {}}]
        )
        self.assertFalse(report.ok)
        self.assertIn("not persisted", report.checks[-1]["detail"])
        self.assertTrue(any("non-persistence" in w for w in report.warnings))


class TestSkipHub(BaseCase):
    def test_skip_hub_does_not_contact_hub(self):
        called = []
        def boom(*a, **k):
            called.append(True)
            raise AssertionError("collect_inbox must not run under --skip-hub")
        self.cc.collect_inbox = boom
        self.cc.hub_call = boom
        self.args.skip_hub = True
        self.cc.http_get = lambda url, timeout, insecure: (200, json.dumps({"service":"x","count":3}))
        report = self.run_check(self.cc.check_exchange_health)
        self.assertTrue(report.ok)
        self.assertEqual(called, [])
        self.assertTrue(report.ok)
        self.assertIn("exchange_health", [c["check"] for c in report.checks])


class TestBodyLoss(BaseCase):
    def test_reports_title_only_packets(self):
        report = self.cc.Report()
        entries = [
            {"packet_id": "ho_a", "context": "", "payload_ref": "", "payload_bytes": 0,
             "source_entity": "makali"},
            {"packet_id": "ho_b", "context": "body", "source_entity": "makali"},
        ]
        with contextlib.redirect_stdout(io.StringIO()):
            self.cc.report_body_loss(report, entries)
        self.assertTrue(any("body_loss: 1/2" in w for w in report.warnings))

    def test_silent_when_all_bodies_present(self):
        report = self.cc.Report()
        entries = [{"packet_id": "ho_b", "context": "body", "source_entity": "makali"}]
        with contextlib.redirect_stdout(io.StringIO()):
            self.cc.report_body_loss(report, entries)
        self.assertEqual(report.warnings, [])


class TestEmptyInboxIsStillChecked(BaseCase):
    """A check that vanishes when the queue empties is not a check.

    Observed 2026-12-04: acknowledging the last unread packet took the report
    from three checks to two and printed GREEN. The gate got greener because the
    thing it measured went away. `hub_unread` must run — and record — whether the
    inbox has entries or not, and `body_loss` must still look.
    """

    def test_empty_inbox_yields_an_observation_not_a_silence(self):
        self.cc.hub_call = lambda *a, **k: {"entries": []}
        report = self.cc.Report()
        entries = self.cc.collect_inbox(report, self.args)
        self.assertEqual(entries, [])
        with contextlib.redirect_stdout(io.StringIO()):
            self.cc.check_hub_unread(report, self.args, entries)
            self.cc.report_body_loss(report, entries)
        names = [c["check"] for c in report.checks]
        self.assertIn("hub_unread", names)
        self.assertTrue(report.ok)

    def test_missing_entries_key_is_a_failure(self):
        self.cc.hub_call = lambda *a, **k: {"ok": True, "count": 0}
        report = self.cc.Report()
        self.assertIsNone(self.cc.collect_inbox(report, self.args))
        self.assertFalse(report.ok)
        self.assertEqual([c["check"] for c in report.checks], ["hub_inbox"])

    def test_unreachable_hub_is_a_failure_not_an_empty_inbox(self):
        def boom(*a, **k):
            raise RuntimeError("connection refused")

        self.cc.hub_call = boom
        report = self.cc.Report()
        self.assertIsNone(self.cc.collect_inbox(report, self.args))
        self.assertFalse(report.ok)

    def test_main_keeps_all_its_checks_on_an_empty_inbox(self):
        self.cc.check_exchange_health = lambda report, args: report.add(
            "exchange_health", True, "fake"
        ) or {"entries": []}
        self.cc.check_exchange_verify = lambda report, args, m: report.add(
            "exchange_verify", True, "fake"
        )
        self.cc.hub_call = lambda *a, **k: {"entries": []}

        argv = sys.argv
        sys.argv = ["comms_check.py", "--state-manifest", self.args.state_manifest]
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                code = self.cc.main()
        finally:
            sys.argv = argv
        self.assertEqual(code, 0)
        self.assertIn("3 check(s) passed", out.getvalue())


if __name__ == "__main__":
    unittest.main()
