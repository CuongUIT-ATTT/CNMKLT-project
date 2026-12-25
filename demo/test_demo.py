"""Unit and API tests for the CNMKLT P4/SDN Load Balancer Demo server."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

import server


class DemoServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.state = server.LoadBalancerDemoState(server.REPO_ROOT)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cls.state))
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _req(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        conn = HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            headers = {"Content-Type": "application/json"} if body is not None else {}
            payload = json.dumps(body).encode("utf-8") if body is not None else None
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw.startswith(("{", "[")) else {"raw": raw}
        finally:
            conn.close()

    def test_health_and_overview(self) -> None:
        code, data = self._req("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(data["status"], "ok")

        code, ov = self._req("GET", "/api/overview")
        self.assertEqual(code, 200)
        self.assertEqual(ov["total_entries"], 205)
        self.assertEqual(len(ov["buckets"]), 192)
        self.assertEqual(ov["table_counts"]["bucket_to_server"], 192)

    def test_crc16_matches_live_g2_flows(self) -> None:
        ev = server.load_runtime_evidence(server.REPO_ROOT)
        self.assertEqual(ev["g1a"]["status"], "PASS")
        self.assertEqual(ev["g1b"]["status"], "PASS")
        self.assertEqual(ev["g2"]["status"], "PASS")
        # Reset baseline and check 48-flow burst matches live G2-01 (14/14/20)
        self._req("POST", "/api/sim/action", {"action": "reset"})
        code, burst = self._req("POST", "/api/sim/burst", {"count": 48, "base_port": 31000})
        self.assertEqual(code, 200)
        self.assertEqual(burst["distribution"], ev["g2"]["distributions"]["G2-01"])

    def test_failover_and_explicit_reintegration_invariants(self) -> None:
        self._req("POST", "/api/sim/action", {"action": "reset"})
        code, st_down = self._req("POST", "/api/sim/action", {"action": "down", "backend": "s2"})
        self.assertEqual(code, 200)
        self.assertEqual(len(st_down["last_changed_buckets"]), 64)
        self.assertEqual(st_down["last_event"]["unchanged_count"], 128)

        # Health recovery alone holds at 0 buckets (G2-03 invariant)
        code, st_hold = self._req("POST", "/api/sim/action", {"action": "recover_hold", "backend": "s2"})
        self.assertEqual(code, 200)
        self.assertEqual(len(st_hold["last_changed_buckets"]), 0)
        s2 = next(b for b in st_hold["backends"] if b["name"] == "s2")
        self.assertEqual(s2["status"], "RECOVERED_HOLD")
        self.assertEqual(s2["buckets"], 0)

        # Explicit reintegration restores exactly 64 original buckets
        code, st_re = self._req("POST", "/api/sim/action", {"action": "reintegrate", "backend": "s2"})
        self.assertEqual(code, 200)
        self.assertEqual(len(st_re["last_changed_buckets"]), 64)
        self.assertEqual(st_re["desired_sha256"], st_re["baseline_sha256"])

    def test_direct_backend_drop_and_tables(self) -> None:
        code, res = self._req("POST", "/api/sim/packet", {
            "client": "c1", "dst_ip": "10.0.0.11", "dst_port": 8080, "src_port": 40000
        })
        self.assertEqual(code, 200)
        self.assertEqual(res["verdict"], "DROP")
        self.assertEqual(res["drop_reason"], "DROP_DIRECT_BACKEND")

        code, tbls = self._req("GET", "/api/tables")
        self.assertEqual(code, 200)
        self.assertEqual(tbls["total_entries"], 205)


    def test_verify_offline_requires_origin_and_console_header_and_security_headers(self) -> None:
        conn = HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET", "/api/health")
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.getheader("X-Frame-Options"), "DENY")
            self.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff")
            self.assertIn("default-src 'self'", resp.getheader("Content-Security-Policy") or "")
            self.assertNotIn("Python", resp.getheader("Server") or "")
        finally:
            conn.close()

        # Unauthenticated / missing Origin & X-P4-Console must return 403
        code, data = self._req("POST", "/api/verify/offline", {})
        self.assertEqual(code, 403)
        code2, _ = self._req("POST", "/api/verify/start", {"target": "all"})
        self.assertEqual(code2, 403)

        # External Tailscale peer explicitly blocked
        self.assertTrue(server.is_allowed_demo_client("127.0.0.1"))
        self.assertTrue(server.is_allowed_demo_client("100.82.122.41"))
        self.assertFalse(server.is_allowed_demo_client("100.123.33.12"))


    def test_hub_sso_toggle_enforcement_on_cnmklt_demo(self) -> None:
        orig_check = server.check_cnmklt_hub_sso
        try:
            # When SSO enabled in Hub and unauthenticated -> GET / redirects 302 to Hub, API returns 401
            server.check_cnmklt_hub_sso = lambda cookie_hdr: {
                "sso_enabled": True,
                "authenticated": bool(cookie_hdr and "service_hub_session=ok" in cookie_hdr),
                "hub_port": 8888,
            }
            conn = HTTPConnection("127.0.0.1", self.port, timeout=10)
            try:
                conn.request("GET", "/", headers={"Host": "100.106.64.21:8090"})
                r = conn.getresponse()
                r.read()
                self.assertEqual(r.status, 302)
                self.assertIn("http://100.106.64.21:8888/?next=", r.getheader("Location") or "")
            finally:
                conn.close()

            code_unauth, _ = self._req("GET", "/api/overview")
            self.assertEqual(code_unauth, 401)
            code_health, _ = self._req("GET", "/api/health")
            self.assertEqual(code_health, 200)

            # With valid Hub SSO cookie -> allowed (200)
            conn2 = HTTPConnection("127.0.0.1", self.port, timeout=10)
            try:
                conn2.request("GET", "/api/overview", headers={"Cookie": "service_hub_session=ok"})
                r2 = conn2.getresponse()
                r2.read()
                self.assertEqual(r2.status, 200)
            finally:
                conn2.close()
        finally:
            server.check_cnmklt_hub_sso = orig_check


class RuntimeEvidenceCardTests(unittest.TestCase):
    def test_all_testcase_cards_read_json_artifacts(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)

            def write(relative: str, payload: dict) -> None:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(payload), encoding="utf-8")

            write(
                "artifacts/tc01-runtime/run/result.json",
                {"status": "NOT_ALL_STAGES_PASS", "cases": {"TC01": {"status": "NOT_ALL_STAGES_PASS", "stages": [{"target_rps": 1000, "status": "NOT_REACHED", "planned": 3000, "http_sent": 1000, "successful": 900}]}}},
            )
            write(
                "artifacts/tc1b-opt-runtime/run/result.json",
                {"status": "PARTIAL_PASS_SATURATION_PROVEN", "cases": {"TC1b": {"status": "PARTIAL_PASS_SATURATION_PROVEN", "ablation_summary": {"passed_rungs": [200, 400], "total_rungs": 2, "highest_passed_rps": 400}, "stages": [{"target_rps": 200, "status": "PASS", "planned": 600, "http_sent": 600, "successful": 600}]}}},
            )
            write(
                "artifacts/g2-runtime/run/result.json",
                {"status": "PASS", "cases": {"G2-01": {"status": "PASS"}, "G2-02": {"status": "PASS", "bucket_diff": {"changed": [1], "unchanged": [2]}, "flows": {"successful": 48}}, "G2-03": {"status": "PASS", "flows": {"successful": 48}}}},
            )
            write(
                "artifacts/tc03-runtime/run/result.json",
                {"status": "PASS", "cases": {"TC03": {"status": "PASS", "explicit_drop_actions": [1, 2], "captures": []}}},
            )
            write(
                "artifacts/tc04-runtime/run/result.json",
                {"status": "PASS", "cases": {"TC04": {"status": "PASS", "changed_buckets": [1], "unchanged_buckets": [2]}}},
            )

            evidence = server.load_testcase_evidence(root)
            self.assertEqual(set(evidence), {"tc01", "tc01b", "tc02", "tc03", "tc04"})
            self.assertEqual(evidence["tc01"]["summary"]["highest_passed_rps"], 0)
            self.assertEqual(evidence["tc01b"]["summary"]["highest_passed_rps"], 400)
            self.assertEqual(evidence["tc02"]["details"]["failover_changed_buckets"], 1)
            self.assertEqual(evidence["tc03"]["details"]["drop_actions"], 2)
            self.assertEqual(evidence["tc04"]["details"]["changed_buckets"], [1])


if __name__ == "__main__":
    unittest.main()
