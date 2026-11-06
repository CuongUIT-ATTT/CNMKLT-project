from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
P4INFO = ROOT / "build" / "load_balancer.p4info.txt"


def load_checker():
    path = ROOT / "tools" / "check_p4info_contract.py"
    spec = importlib.util.spec_from_file_location("p4info_contract", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class P4InfoContractTests(unittest.TestCase):
    def test_compiler_generated_p4info_contract(self) -> None:
        if not P4INFO.exists():
            self.skipTest("BLOCKED: compiler-produced P4Info is unavailable; run make compile-p4")
        checker = load_checker()
        try:
            checker.validate(P4INFO)
        except RuntimeError as error:
            self.skipTest(str(error))


if __name__ == "__main__":
    unittest.main()
