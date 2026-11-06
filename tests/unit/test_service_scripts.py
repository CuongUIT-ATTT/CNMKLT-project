from __future__ import annotations
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "topology" / "scripts"


class ServiceScriptTests(unittest.TestCase):
    def test_start_stop_and_cleanup_are_real_commands(self) -> None:
        start = (SCRIPTS / "start_backend.sh").read_text(encoding="utf-8")
        stop = (SCRIPTS / "stop_backend.sh").read_text(encoding="utf-8")
        cleanup = (SCRIPTS / "cleanup.sh").read_text(encoding="utf-8")
        self.assertIn("services/backend_data/app.py", start)
        self.assertIn("services/health_endpoint/app.py", start)
        self.assertIn("kill -0", stop)
        self.assertIn("rm -f", stop)
        self.assertIn("s1 s2 s3", cleanup)
        self.assertIn("|| true", cleanup)

    def test_static_arp_and_offload_scripts_are_operational(self) -> None:
        arp = (SCRIPTS / "configure_static_arp.sh").read_text(encoding="utf-8")
        offload = (SCRIPTS / "disable_offload.sh").read_text(encoding="utf-8")
        self.assertIn("ip neigh replace", arp)
        self.assertIn("02:00:00:00:00:64", arp)
        self.assertIn("ethtool -K", offload)
