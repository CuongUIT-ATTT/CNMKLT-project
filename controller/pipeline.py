"""Bind controller operations to the locally compiled pipeline artifacts."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from controller.models import PipelineIdentity


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_pipeline_identity(p4info_path: Path, json_path: Path, manifest_path: Path, device_id: int, *, recovery_pins: bool = False) -> PipelineIdentity:
    """Reject stale or substituted compiler artifacts before any live operation."""
    for path in (p4info_path, json_path, manifest_path):
        if not path.is_file():
            raise RuntimeError(f"BLOCKED: required compiled artifact is absent: {path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    p4info_sha256 = _sha256(p4info_path)
    json_sha256 = _sha256(json_path)
    if manifest.get("p4info_sha256") != p4info_sha256:
        raise ValueError("P4Info SHA-256 does not match pipeline manifest")
    if manifest.get("bmv2_json_sha256") != json_sha256:
        raise ValueError("BMv2 JSON SHA-256 does not match pipeline manifest")
    tables = manifest.get("contract", {}).get("expected_tables")
    expected = ["bucket_to_server", "reverse_nat", "backend_ips", "ipv4_forward_tbl"]
    if recovery_pins:
        expected.append("flow_pin")
    if tables != expected:
        raise ValueError("pipeline manifest does not match the selected base or recovery-pin contract")
    return PipelineIdentity(device_id, p4info_sha256, json_sha256)
