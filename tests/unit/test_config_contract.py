from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ConfigContractTests(unittest.TestCase):
    def test_configuration_matches_mvp_contract(self) -> None:
        validator = load_module("validate_config", ROOT / "tools" / "validate_config.py")
        validator.validate()

    def test_static_p4_source_contract(self) -> None:
        checker = load_module("check_p4_source", ROOT / "tools" / "check_p4_source.py")
        self.assertEqual(checker.main(), 0)


if __name__ == "__main__":
    unittest.main()
