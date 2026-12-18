from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "tc1b"))
import tc1b_orchestrator as tc1b


class TC1bUnitTests(unittest.TestCase):
    def test_netstat_parser_extracts_listen_drops_and_syn_retrans(self) -> None:
        sample = (
            "TcpExt: SyncookiesSent ListenOverflows ListenDrops TCPReqQFullDrop TCPSynRetrans\n"
            "TcpExt: 0 12 34 5 78\n"
        )
        parsed = tc1b.parse_tcpext_netstat(sample)
        self.assertEqual(parsed, {"ListenOverflows": 12, "ListenDrops": 34, "TCPReqQFullDrop": 5, "TCPSynRetrans": 78})

    def test_summarize_strict_rules_match_tc01(self) -> None:
        rows = []
        for i, b in enumerate(tc1b.BACKENDS):
            n = tc1b.samples_count(1000, i)
            rows.append({"client": i, "target_rps": 1000, "planned": n, "counts": {b: n}, "http_sent": n, "lat_ms": [1.2] * n})
        out = tc1b.summarize(1000, rows)
        self.assertEqual(out["status"], "PASS")
        self.assertEqual(out["successful_per_stage_second"], 1000.0)
        self.assertEqual(out["max_share_deviation_pp"], 0.0)

        rows_miss = []
        for i, b in enumerate(tc1b.BACKENDS):
            n = tc1b.samples_count(1000, i)
            rows_miss.append({"client": i, "target_rps": 1000, "planned": n, "counts": {b: n - 30, "generator_miss": 30}, "http_sent": n - 30, "lat_ms": [1.2] * (n - 30)})
        self.assertEqual(tc1b.summarize(1000, rows_miss)["status"], "NOT_REACHED")

    def test_fast_client_refuses_host_namespace_without_loopback_flag(self) -> None:
        client = ROOT / "build" / "tc1b-fast-client"
        self.assertTrue(client.is_file())
        start = repr(time.monotonic() + 1.0)
        proc = subprocess.run([str(client), "--client", "0", "--rate", "200", "--start", start], capture_output=True, text=True, timeout=5)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("non-host network namespace", proc.stderr)

    def test_fast_backend_and_client_loopback_contract(self) -> None:
        backend = ROOT / "build" / "tc1b-fast-backend"
        client = ROOT / "build" / "tc1b-fast-client"
        srv = subprocess.Popen([str(backend), "--host", "127.0.0.1", "--port", "18882", "--backend-id", "s2"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(0.15)
            start = repr(time.monotonic() + 0.3)
            procs = [
                subprocess.Popen([str(client), "--client", str(i), "--rate", "1000", "--start", start, "--allow-loopback-test", "18882"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for i in range(3)
            ]
            rows = []
            for p in procs:
                out, err = p.communicate(timeout=10)
                self.assertEqual(p.returncode, 0, err)
                rows.append(json.loads(out))
            self.assertEqual(sum(r["http_sent"] for r in rows), 3000)
            self.assertEqual(sum(r["counts"].get("s2", 0) for r in rows), 3000)
        finally:
            srv.terminate()
            srv.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
