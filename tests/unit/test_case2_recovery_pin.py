from __future__ import annotations
from dataclasses import replace
import unittest
from controller.config import load_controller_config
from controller.desired_state import bucket_assignments, build_desired_state, reassign_failed_buckets
from controller.models import DesiredState
from controller.recovery_pin import (PIN_TABLE, TCPFlow, build_pin_state, crc16_arc, flow_bucket,
                                     release_closed_pins, safe_failback_state)

class ControlledRecoveryPinTest(unittest.TestCase):
    def setUp(self):
        self.conf = load_controller_config()
        self.base = build_desired_state(self.conf)
        self.fail = reassign_failed_buckets(self.conf, self.base, {"s1", "s3"})
        self.src = self.conf.lab.by_name["c1"].ip
        self.flow = next(TCPFlow(self.src, port) for port in range(34000, 34100)
                         if flow_bucket(self.conf, TCPFlow(self.src, port)) % 3 == 1)
        self.pinned, self.expected = build_pin_state(self.conf, self.base, self.fail, "s2",
                                                    {"s1", "s3"}, (self.flow,))

    def test_crc16_arc_known_vector(self):
        self.assertEqual(crc16_arc(b"123456789"), 0xBB3D)

    def test_exact_tuple_pin_does_not_change_failover_buckets(self):
        self.assertEqual(len(self.expected[0].keys), 5)
        self.assertTrue(all(k.match_type == "EXACT" for k in self.expected[0].keys))
        self.assertEqual(bucket_assignments(self.fail), bucket_assignments(self.pinned))

    def test_safe_failback_restores_buckets_retains_pin_and_gates_cleanup(self):
        active = safe_failback_state(self.conf, self.base, self.pinned, "s2", self.expected,
                                     recovered_health_confirmed=True)
        self.assertEqual(bucket_assignments(self.base), bucket_assignments(active))
        self.assertEqual(active.by_table()[PIN_TABLE], self.expected)
        with self.assertRaises(ValueError):
            release_closed_pins(active, self.expected, held_sockets_confirmed_closed=False)
        self.assertNotIn(PIN_TABLE, release_closed_pins(active, self.expected, held_sockets_confirmed_closed=True).by_table())

    def test_hold_failback_for_unhealthy_or_inexact_readback(self):
        for readback, healthy in [(self.fail, True), (self.pinned, False),
            (DesiredState(self.fail.entries + (replace(self.expected[0],
                action=replace(self.expected[0].action, name="Changed")),)), True)]:
            with self.subTest(healthy=healthy):
                with self.assertRaises(ValueError):
                    safe_failback_state(self.conf, self.base, readback, "s2", self.expected,
                                        recovered_health_confirmed=healthy)

    def test_reject_duplicate_unregistered_or_wrong_bucket(self):
        unregistered = TCPFlow("10.0.0.250", 34001)
        other = next(TCPFlow(self.src, p) for p in range(34000,34100)
                     if flow_bucket(self.conf,TCPFlow(self.src,p))%3 != 1)
        for flows in ((self.flow, self.flow), (unregistered,), (other,), ()):
            with self.assertRaises(ValueError):
                build_pin_state(self.conf, self.base, self.fail, "s2", {"s1", "s3"}, flows)

class HeldSocketFixtureTest(unittest.TestCase):
    def test_no_reconnect_and_request_crosses_split_on_real_loopback_socket(self):
        from unittest.mock import patch
        from pathlib import Path
        import os
        import subprocess
        import sys
        import threading
        from services.backend_data.app import create_server
        from tools.recovery_hold_runtime import exchange, close_flows
        with patch.dict(os.environ, {"CASE2_KEEPALIVE": "1"}):
            server = create_server("127.0.0.1", 0, "s1")
        # The fixture verifies the TCP/HTTP client on loopback, not BMv2.
        port = server.server_address[1]
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        project = Path(__file__).resolve().parents[2]
        proc = subprocess.Popen([sys.executable, "-I", str(project/"tools/recovery_hold_client.py"),
            "127.0.0.1", "0", "127.0.0.1", str(port)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            before = exchange(proc, "GET", "before")
            self.assertEqual(before["backend"], "s1")
            self.assertEqual(exchange(proc, "SPLIT", "crossing"), {"token": "crossing", "in_flight": True, "prefix_acknowledged": True})
            crossing = exchange(proc, "FINISH", "crossing")
            after = exchange(proc, "GET", "after")
            self.assertEqual([x["client_port"] for x in (before, crossing, after)], [before["client_port"]]*3)
            self.assertEqual([x["backend"] for x in (before, crossing, after)], ["s1"]*3)
            self.assertEqual([x["socket_reconnects"] for x in (before, crossing, after)], [0]*3)
            close_flows([proc])
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            proc.stdin.close()
            proc.stdout.close()
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)
