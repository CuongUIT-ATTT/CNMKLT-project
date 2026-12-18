from __future__ import annotations

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

TOOLS = Path(__file__).resolve().parents[2] / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from controller.config import load_controller_config
from run_g1a_runtime_acceptance import AcceptanceFailure
from tools.acceptance_v2.tc03_runtime import _bounded_attempts, PROBE_SOURCE_PORTS


class Tc03WorkerTests(unittest.TestCase):
    def test_exactly_three_intended_timeouts_against_vip(self):
        config=load_controller_config()
        net=Mock()
        net.get.return_value.cmd.return_value="curl: (28) timeout\nTC03_CURL_STATUS=28\n"
        events=_bounded_attempts(net,config)
        self.assertEqual([event["source_port"] for event in events],list(PROBE_SOURCE_PORTS))
        self.assertEqual(net.get.return_value.cmd.call_count,3)
        for call in net.get.return_value.cmd.call_args_list:
            self.assertIn("http://10.0.0.100/",call.args[0])
            self.assertIn("--noproxy '*'",call.args[0])

    def test_refusal_local_error_or_http_response_is_not_silent_drop(self):
        config=load_controller_config()
        for output in (
            "curl: (7) refused\nTC03_CURL_STATUS=7\n",
            "curl: (45) bind error\nTC03_CURL_STATUS=45\n",
            "HTTP/1.1 503 Service Unavailable\nTC03_CURL_STATUS=0\n",
            "HTTP/1.1 200 OK\nTC03_CURL_STATUS=0\n",
        ):
            net=Mock()
            net.get.return_value.cmd.return_value=output
            with self.assertRaisesRegex(AcceptanceFailure,"expected silent timeout"):
                _bounded_attempts(net,config)
