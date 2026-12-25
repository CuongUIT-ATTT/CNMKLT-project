#!/usr/bin/env python3
"""Interactive P4/SDN L4 Load Balancer Demo Web Server (:8090).

Imports the real controller state machine from /home/cuong/CNMKLT-project and
reads live compiled P4 artifacts + G1a/G1b/G2 runtime acceptance evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import ipaddress
import json
import mimetypes
import os
import pathlib
import random
import struct
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, quote, urlparse
from hub_sso import HUB_SSO_COOKIE_NAME, verify_hub_sso

REPO_ROOT = pathlib.Path(os.environ.get("CNMKLT_REPO", str(pathlib.Path(__file__).resolve().parent.parent))).resolve()
P4LAB_ENV = pathlib.Path(os.environ.get("P4LAB_ENV", "/opt/p4-lab/toolchains/p4-2025-jun-01/env.sh"))
STATIC_DIR = pathlib.Path(__file__).resolve().parent / "static"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import yaml

from controller.config import ControllerConfig, load_controller_config
from controller.desired_state import (
    BACKEND_IPS_TABLE,
    BUCKET_TABLE,
    FORWARD_TABLE,
    REVERSE_NAT_TABLE,
    bucket_assignments,
    build_desired_state,
    reassign_failed_buckets,
    reintegrate_recovered_backend,
)
from controller.models import DesiredState


def crc16_bmv2(data: bytes) -> int:
    """Bit-exact BMv2 simple_switch HashAlgorithm.crc16 (CRC-16/ARC).

    Verified 48/48 (100%) against live G2-01 BMv2 simple_switch_grpc flows.
    """
    crc = 0x0000
    for byte in data:
        b = int(f"{byte:08b}"[::-1], 2)
        crc ^= b << 8
        for _ in range(8):
            crc = (((crc << 1) ^ 0x8005) & 0xFFFF) if (crc & 0x8000) else ((crc << 1) & 0xFFFF)
    return int(f"{crc:016b}"[::-1], 2)


def hash_5tuple_bucket(src_ip: str, dst_ip: str, proto: int, src_port: int, dst_port: int, num_buckets: int = 192) -> tuple[int, int]:
    packed = struct.pack(
        "!4s4sBHH",
        ipaddress.IPv4Address(src_ip).packed,
        ipaddress.IPv4Address(dst_ip).packed,
        proto & 0xFF,
        src_port & 0xFFFF,
        dst_port & 0xFFFF,
    )
    crc = crc16_bmv2(packed)
    return crc, crc % num_buckets


def state_sha256(state: DesiredState) -> str:
    canonical = sorted(entry.canonical_key() for entry in state.entries)
    payload = json.dumps(canonical, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def fmt_ipv4(val: int) -> str:
    return str(ipaddress.IPv4Address(val))


def fmt_mac(val: int) -> str:
    h = f"{val:012x}"
    return ":".join(h[i : i + 2] for i in range(0, 12, 2))


def format_table_entry(entry: Any) -> dict[str, Any]:
    keys = []
    for k in entry.keys:
        if k.bitwidth == 32 and ("Addr" in k.name):
            disp = f"{fmt_ipv4(k.value)}/{k.prefix_len}" if k.prefix_len is not None else fmt_ipv4(k.value)
        else:
            disp = str(k.value)
        keys.append({"name": k.name, "value": disp, "raw": k.value, "match_type": k.match_type})
    params = []
    for pname, pval, pbw in entry.action.params:
        if pbw == 32 and ("ip" in pname.lower()):
            pdisp = fmt_ipv4(pval)
        elif pbw == 48 and ("mac" in pname.lower()):
            pdisp = fmt_mac(pval)
        else:
            pdisp = str(pval)
        params.append({"name": pname, "value": pdisp, "raw": pval})
    return {
        "table": entry.table,
        "keys": keys,
        "action": entry.action.name,
        "params": params,
    }


class LoadBalancerDemoState:
    """Thread-safe interactive controller state backed by real CNMKLT controller code."""

    def __init__(self, repo_root: pathlib.Path = REPO_ROOT) -> None:
        self.repo_root = repo_root
        self.lock = threading.Lock()
        self.config: ControllerConfig = load_controller_config()
        backends_yaml = yaml.safe_load((repo_root / "config" / "backends.yaml").read_text(encoding="utf-8")) or {}
        svc_cfg = backends_yaml.get("service", {})
        self.vip_ip: str = self.config.lab.vip_ip
        self.vip_port: int = int(svc_cfg.get("vip_port", 80))
        self.backend_data_port: int = int(svc_cfg.get("backend_data_port", 8080))
        self.health_port: int = int(svc_cfg.get("health_port", 80))
        self.baseline: DesiredState = build_desired_state(self.config)
        self.current: DesiredState = self.baseline
        self.dip_to_name = {b.dip: b.name for b in self.config.backends}
        self.name_to_backend = {b.name: b for b in self.config.backends}
        self.health_up: dict[str, bool] = {b.name: True for b in self.config.backends}
        self.last_changed_buckets: list[int] = []
        self.last_event: dict[str, Any] = {
            "type": "baseline",
            "message": "Khởi tạo 205 P4Runtime entries (64/64/64 buckets đều nhau cho s1, s2, s3).",
            "changed_count": 0,
            "unchanged_count": self.config.bucket_count,
            "at": time.strftime("%H:%M:%S"),
        }
        self.event_log: list[dict[str, Any]] = [self.last_event]
        self.flow_counters: dict[str, int] = {b.name: 0 for b in self.config.backends}
        self.drop_counter: int = 0

    def _bucket_map(self, st: DesiredState) -> dict[int, str | None]:
        raw = bucket_assignments(st)
        return {bkt: (self.dip_to_name.get(dip) if dip else None) for bkt, dip in raw.items()}

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            bmap = self._bucket_map(self.current)
            counts = {b.name: 0 for b in self.config.backends}
            drop_bkts = 0
            for owner in bmap.values():
                if owner in counts:
                    counts[owner] += 1
                else:
                    drop_bkts += 1

            backends_info = []
            for b in self.config.backends:
                is_up = self.health_up[b.name]
                bkt_cnt = counts[b.name]
                if not is_up:
                    status = "DOWN"
                elif bkt_cnt == 0:
                    status = "RECOVERED_HOLD"
                else:
                    status = "ACTIVE"
                backends_info.append({
                    "name": b.name,
                    "dip": b.dip,
                    "mac": b.mac,
                    "port": b.ingress_port,
                    "data_port": self.backend_data_port,
                    "health_port": self.health_port,
                    "health_up": is_up,
                    "status": status,
                    "buckets": bkt_cnt,
                    "flows": self.flow_counters[b.name],
                })

            by_table = self.current.by_table()
            table_counts = {
                "backend_ips": len(by_table.get(BACKEND_IPS_TABLE, ())),
                "ipv4_forward_tbl": len(by_table.get(FORWARD_TABLE, ())),
                "reverse_nat": len(by_table.get(REVERSE_NAT_TABLE, ())),
                "bucket_to_server": len(by_table.get(BUCKET_TABLE, ())),
            }
            return {
                "vip": {
                    "ip": self.vip_ip,
                    "port": self.vip_port,
                    "mac": self.config.lab.vip_mac,
                    "backend_data_port": self.backend_data_port,
                },
                "switch": {
                    "name": self.config.lab.switch_name,
                    "device_id": self.config.lab.device_id,
                    "grpc_address": self.config.lab.grpc_address,
                    "num_buckets": self.config.bucket_count,
                },
                "hosts": [
                    {"name": h.name, "ip": h.ip, "mac": h.mac, "port": h.port, "role": h.role}
                    for h in sorted(self.config.lab.hosts, key=lambda x: x.port)
                ],
                "backends": backends_info,
                "buckets": [bmap[i] for i in range(self.config.bucket_count)],
                "drop_buckets": drop_bkts,
                "last_changed_buckets": self.last_changed_buckets,
                "table_counts": table_counts,
                "total_entries": len(self.current.entries),
                "desired_sha256": state_sha256(self.current),
                "baseline_sha256": state_sha256(self.baseline),
                "drop_flows": self.drop_counter,
                "last_event": self.last_event,
                "event_log": self.event_log[-14:][::-1],
                "policy": {
                    "interval_ms": self.config.policy.interval_ms,
                    "timeout_ms": self.config.policy.timeout_ms,
                    "down_threshold": self.config.policy.down_threshold,
                    "up_threshold": self.config.policy.up_threshold,
                    "transition_cooldown_ms": self.config.policy.transition_cooldown_ms,
                },
            }

    def apply_action(self, action: str, backend: str | None = None) -> dict[str, Any]:
        with self.lock:
            prev_map = self._bucket_map(self.current)
            if action == "reset":
                self.current = self.baseline
                self.health_up = {b.name: True for b in self.config.backends}
                self.flow_counters = {b.name: 0 for b in self.config.backends}
                self.drop_counter = 0
                msg = "Khôi phục trạng thái chuẩn ban đầu (s1=64, s2=64, s3=64 buckets)."
            elif action == "down":
                if backend not in self.health_up:
                    raise ValueError(f"Unknown backend: {backend}")
                self.health_up[backend] = False
                up_set = {name for name, up in self.health_up.items() if up}
                self.current = reassign_failed_buckets(self.config, self.current, up_set)
                msg = f"Failover {backend} → DOWN: chỉ viết lại buckets trỏ vào {backend}; giữ nguyên toàn bộ buckets của backend khỏe."
            elif action == "recover_hold":
                if backend not in self.health_up:
                    raise ValueError(f"Unknown backend: {backend}")
                self.health_up[backend] = True
                # Real G2-03 invariant: health recovery alone does NOT rewrite buckets!
                msg = f"Health {backend} → UP (Hold): probe đạt 3x200 OK nhưng KHÔNG tự xáo trộn buckets cho đến khi bấm Reintegrate."
            elif action == "reintegrate":
                if backend not in self.health_up:
                    raise ValueError(f"Unknown backend: {backend}")
                self.health_up[backend] = True
                self.current = reintegrate_recovered_backend(self.config, self.baseline, self.current, backend)
                msg = f"Explicit Reintegrate {backend}: khôi phục đúng 64 buckets gốc của {backend} qua P4Runtime."
            else:
                raise ValueError(f"Unknown action: {action}")

            new_map = self._bucket_map(self.current)
            changed = [i for i in range(self.config.bucket_count) if prev_map[i] != new_map[i]]
            unchanged = self.config.bucket_count - len(changed)
            self.last_changed_buckets = changed
            ev = {
                "type": action,
                "backend": backend,
                "message": msg,
                "changed_count": len(changed),
                "unchanged_count": unchanged,
                "desired_sha256": state_sha256(self.current)[:12],
                "at": time.strftime("%H:%M:%S"),
            }
            self.last_event = ev
            self.event_log.append(ev)
            self.event_log = self.event_log[-40:]
        return self.snapshot()

    def simulate_packet(self, client_name: str, dst_ip: str, dst_port: int, src_port: int, proto: int = 6) -> dict[str, Any]:
        with self.lock:
            clients = {h.name: h for h in self.config.lab.hosts if h.role in ("client", "probe")}
            host = clients.get(client_name)
            if host is None:
                raise ValueError(f"Unknown client host: {client_name}")

            vip = self.vip_ip
            vip_port = self.vip_port
            backend_data_port = self.backend_data_port
            backend_dips = {b.dip: b for b in self.config.backends}

            # Follow exact MyIngress control flow in p4src/load_balancer.p4
            if dst_ip == vip:
                if dst_port != vip_port:
                    self.drop_counter += 1
                    return {
                        "verdict": "DROP",
                        "drop_reason": "DROP_VIP_PORT",
                        "explanation": f"VIP {vip} chỉ chấp nhận TCP port {vip_port}; gói gửi tới port {dst_port} bị drop tại P4 Ingress.",
                        "client": {"name": host.name, "ip": host.ip, "mac": host.mac, "port": host.port},
                        "ingress": {"src_ip": host.ip, "src_port": src_port, "dst_ip": dst_ip, "dst_port": dst_port, "proto": proto, "ttl": 64},
                    }
                crc, bucket = hash_5tuple_bucket(host.ip, dst_ip, proto, src_port, dst_port, self.config.bucket_count)
                bmap = self._bucket_map(self.current)
                target_name = bmap.get(bucket)
                if target_name is None:
                    self.drop_counter += 1
                    return {
                        "verdict": "DROP",
                        "drop_reason": "DROP_NO_BUCKET",
                        "explanation": f"Bucket #{bucket} đang gắn action drop_default vì toàn bộ backend đều DOWN.",
                        "crc16_hex": f"0x{crc:04x}",
                        "bucket": bucket,
                        "client": {"name": host.name, "ip": host.ip, "mac": host.mac, "port": host.port},
                        "ingress": {"src_ip": host.ip, "src_port": src_port, "dst_ip": dst_ip, "dst_port": dst_port, "proto": proto, "ttl": 64},
                    }
                backend = self.name_to_backend[target_name]
                self.flow_counters[target_name] += 1
                return {
                    "verdict": "FORWARD_NAT",
                    "crc16_hex": f"0x{crc:04x}",
                    "bucket": bucket,
                    "table_hit": "MyIngress.bucket_to_server -> MyIngress.set_server",
                    "client": {"name": host.name, "ip": host.ip, "mac": host.mac, "port": host.port},
                    "backend": {"name": backend.name, "dip": backend.dip, "mac": backend.mac, "port": backend.ingress_port},
                    "ingress": {
                        "src_ip": host.ip, "src_port": src_port, "src_mac": host.mac,
                        "dst_ip": vip, "dst_port": vip_port, "dst_mac": self.config.lab.vip_mac,
                        "ttl": 64, "ingress_port": host.port,
                    },
                    "dnat_egress": {
                        "src_ip": host.ip, "src_port": src_port, "src_mac": host.mac,
                        "dst_ip": backend.dip, "dst_port": backend_data_port, "dst_mac": backend.mac,
                        "ttl": 63, "egress_port": backend.ingress_port,
                        "checksum_note": "Incremental TCP checksum (RFC 1624) + IPv4 csum16 updated",
                    },
                    "reverse_nat_reply": {
                        "backend_sent": f"{backend.dip}:{backend_data_port} -> {host.ip}:{src_port}",
                        "table_hit": "MyIngress.reverse_nat -> MyIngress.restore_vip",
                        "client_received": f"{vip}:{vip_port} -> {host.ip}:{src_port}",
                        "src_mac": self.config.lab.vip_mac,
                        "dst_mac": host.mac,
                        "egress_port": host.port,
                        "http_response": f'{{"backend": "{backend.name}", "path": "/"}}',
                    },
                }

            # Non-VIP TCP packet: check direct backend bypass guard
            if dst_ip in backend_dips and dst_port == backend_data_port:
                self.drop_counter += 1
                return {
                    "verdict": "DROP",
                    "drop_reason": "DROP_DIRECT_BACKEND",
                    "explanation": f"Table backend_ips đánh dấu {dst_ip} là DIP nội bộ; client truy cập thẳng DIP:{backend_data_port} bỏ qua VIP bị chặn tại P4 Ingress.",
                    "table_hit": "MyIngress.backend_ips -> MyIngress.mark_backend_ip -> DROP_DIRECT_BACKEND",
                    "client": {"name": host.name, "ip": host.ip, "mac": host.mac, "port": host.port},
                    "ingress": {"src_ip": host.ip, "src_port": src_port, "dst_ip": dst_ip, "dst_port": dst_port, "proto": proto, "ttl": 64},
                }

            return {
                "verdict": "FORWARD_L3",
                "table_hit": "MyIngress.ipv4_forward_tbl -> MyIngress.forward_ipv4",
                "explanation": f"Lưu lượng quản trị / health probe ({dst_ip}:{dst_port}) được chuyển tiếp thẳng qua ipv4_forward_tbl.",
                "client": {"name": host.name, "ip": host.ip, "mac": host.mac, "port": host.port},
                "ingress": {"src_ip": host.ip, "src_port": src_port, "dst_ip": dst_ip, "dst_port": dst_port, "proto": proto, "ttl": 64},
            }

    def simulate_burst(self, count: int = 48, base_port: int = 31000) -> dict[str, Any]:
        count = max(1, min(count, 192))
        clients = ["c1", "c2", "c3"]
        per_client = max(1, count // len(clients))
        dist = {b.name: 0 for b in self.config.backends}
        dropped = 0
        samples = []
        for idx in range(count):
            c_idx = min(idx // per_client, len(clients) - 1)
            local_off = idx - c_idx * per_client
            cname = clients[c_idx]
            sport = base_port + c_idx * 100 + local_off
            res = self.simulate_packet(cname, self.vip_ip, self.vip_port, sport)
            if res["verdict"] == "FORWARD_NAT":
                bname = res["backend"]["name"]
                dist[bname] += 1
            else:
                dropped += 1
            if idx < 15:
                samples.append({
                    "ordinal": idx,
                    "client": cname,
                    "src_port": sport,
                    "crc16_hex": res.get("crc16_hex"),
                    "bucket": res.get("bucket"),
                    "backend": res.get("backend", {}).get("name") if res["verdict"] == "FORWARD_NAT" else res.get("drop_reason"),
                    "verdict": res["verdict"],
                })
        return {
            "count": count,
            "base_port": base_port,
            "distribution": dist,
            "dropped": dropped,
            "samples": samples,
            "snapshot": self.snapshot(),
        }

    def formatted_tables(self) -> dict[str, Any]:
        with self.lock:
            by_t = self.current.by_table()
            return {
                "total_entries": len(self.current.entries),
                "desired_sha256": state_sha256(self.current),
                "tables": {
                    "backend_ips": [format_table_entry(e) for e in by_t.get(BACKEND_IPS_TABLE, ())],
                    "ipv4_forward_tbl": [format_table_entry(e) for e in by_t.get(FORWARD_TABLE, ())],
                    "reverse_nat": [format_table_entry(e) for e in by_t.get(REVERSE_NAT_TABLE, ())],
                    "bucket_to_server": [format_table_entry(e) for e in by_t.get(BUCKET_TABLE, ())],
                },
            }


def _latest_result(subdir: pathlib.Path) -> tuple[pathlib.Path | None, dict[str, Any] | None]:
    if not subdir.exists():
        return None, None
    direct = subdir / "result.json"
    candidates = [direct] if direct.exists() else []
    candidates.extend(sorted(subdir.glob("*/result.json"), key=lambda p: p.stat().st_mtime))
    if not candidates:
        return None, None
    chosen = candidates[-1]
    return chosen, json.loads(chosen.read_text(encoding="utf-8"))


def _result_from_candidates(
    candidates: list[pathlib.Path],
    repo_root: pathlib.Path,
    source: str,
) -> dict[str, Any] | None:
    """Load the newest result from a set of artifact candidates."""
    if not candidates:
        return None
    chosen = max(candidates, key=lambda path: path.stat().st_mtime_ns)
    try:
        data = json.loads(chosen.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return {
        "path": chosen,
        "data": data,
        "source": source,
        "artifact_path": str(chosen.relative_to(repo_root)),
    }


def _case_artifact(
    repo_root: pathlib.Path,
    runtime_dirs: tuple[str, ...],
    archived_globs: tuple[str, ...],
) -> dict[str, Any] | None:
    """Prefer a live runtime artifact, then fall back to archived JSON evidence."""
    runtime_candidates: list[pathlib.Path] = []
    for name in runtime_dirs:
        subdir = repo_root / "artifacts" / name
        direct = subdir / "result.json"
        if direct.is_file():
            runtime_candidates.append(direct)
        runtime_candidates.extend(path for path in subdir.glob("*/result.json") if path.is_file())
    live = _result_from_candidates(runtime_candidates, repo_root, "runtime")
    if live is not None:
        return live

    archive_root = repo_root / "final-report-evidence" / "v2"
    archived_candidates: list[pathlib.Path] = []
    for pattern in archived_globs:
        archived_candidates.extend(path for path in archive_root.glob(pattern) if path.is_file())
    return _result_from_candidates(archived_candidates, repo_root, "archived")


def _case_payload(result: dict[str, Any], key: str) -> dict[str, Any]:
    cases = result.get("cases") or {}
    if isinstance(cases, dict):
        value = cases.get(key)
        return value if isinstance(value, dict) else {}
    if isinstance(cases, list):
        for value in cases:
            if isinstance(value, dict) and value.get("id") == key:
                return value
    return {}


def _cleanup_clean(result: dict[str, Any]) -> bool:
    cleanup = result.get("cleanup") or {}
    lists = [value for value in cleanup.values() if isinstance(value, list)] if isinstance(cleanup, dict) else []
    return all(not value for value in lists)


def _count_or_value(value: Any) -> Any:
    if isinstance(value, (list, tuple, set, dict)):
        return len(value)
    return value


def _base_case_evidence(record: dict[str, Any], case_status: str | None) -> dict[str, Any]:
    result = record["data"]
    command = (result.get("switch") or {}).get("command") or []
    receipt = result.get("receipt") or {}
    return {
        "available": True,
        "source": record["source"],
        "artifact_path": record["artifact_path"],
        "run_id": result.get("run_id"),
        "started_at": result.get("started_at"),
        "finished_at": result.get("finished_at"),
        "status": result.get("status"),
        "case_status": case_status or result.get("status"),
        "bmv2_binary": command[0] if command else receipt.get("bmv2_binary"),
        "bmv2_binary_sha256": receipt.get("bmv2_binary_sha256"),
        "cleanup_clean": _cleanup_clean(result),
        "ovs_status": (result.get("protected_ovs_comparison") or {}).get("status"),
    }


def _ladder_case_evidence(
    repo_root: pathlib.Path,
    runtime_dirs: tuple[str, ...],
    archived_globs: tuple[str, ...],
    case_key: str,
) -> dict[str, Any]:
    record = _case_artifact(repo_root, runtime_dirs, archived_globs)
    if record is None:
        return {"available": False, "source": None}
    case = _case_payload(record["data"], case_key)
    stages = case.get("stages") or []
    summary = case.get("ablation_summary") or {}
    passed_rungs = summary.get("passed_rungs") or [
        stage.get("target_rps") for stage in stages if stage.get("status") == "PASS"
    ]
    safe_stages = [
        {
            "target_rps": stage.get("target_rps"),
            "planned": stage.get("planned"),
            "http_sent": stage.get("http_sent"),
            "successful": stage.get("successful"),
            "max_share_deviation_pp": stage.get("max_share_deviation_pp"),
            "p99_ms": stage.get("p99_ms"),
            "status": stage.get("status"),
        }
        for stage in stages
        if isinstance(stage, dict)
    ]
    base = _base_case_evidence(record, case.get("status"))
    base.update(
        {
            "kind": "ladder",
            "summary": {
                "passed_rungs": passed_rungs,
                "total_rungs": summary.get("total_rungs", len(safe_stages)),
                "highest_passed_rps": summary.get("highest_passed_rps", max(passed_rungs, default=0)),
                "peak_successful_rps": summary.get("peak_successful_rps"),
                "peak_http_sent_rps": summary.get("peak_http_sent_rps"),
                "peak_bmv2_cpu_pct": summary.get("peak_bmv2_cpu_pct"),
                "peak_backends_cpu_pct": summary.get("peak_backends_cpu_pct"),
                "max_backend_share_deviation_pp": summary.get("max_backend_share_deviation_pp"),
                "total_backend_listen_drops": summary.get("total_backend_listen_drops"),
            },
            "stages": safe_stages,
        }
    )
    return base


def _functional_case_evidence(
    repo_root: pathlib.Path,
    runtime_dirs: tuple[str, ...],
    archived_globs: tuple[str, ...],
    case_key: str,
) -> dict[str, Any]:
    record = _case_artifact(repo_root, runtime_dirs, archived_globs)
    if record is None:
        return {"available": False, "source": None}
    result = record["data"]
    case = _case_payload(result, case_key)
    base = _base_case_evidence(record, case.get("status"))
    details: dict[str, Any] = {}
    if case_key == "TC03":
        details = {
            "drop_actions": _count_or_value(case.get("explicit_drop_actions")),
            "client_ingress_packets": case.get("matching_client_ingress_packets"),
            "backend_egress_packets": case.get("matching_backend_egress_packets"),
            "vip_attempts": _count_or_value(case.get("vip_attempts")),
            "captures": _count_or_value(case.get("captures")),
        }
    elif case_key == "TC04":
        details = {
            "changed_buckets": case.get("changed_buckets"),
            "unchanged_buckets": case.get("unchanged_buckets"),
            "final_readback_entries": case.get("final_readback_entries"),
            "fresh_vip_flows_by_backend": case.get("fresh_vip_flows_by_backend"),
            "same_flow_nat_proof": case.get("same_flow_nat_proof"),
        }
    base.update({"kind": "functional", "details": details})
    return base


def _tc02_case_evidence(repo_root: pathlib.Path) -> dict[str, Any]:
    record = _case_artifact(repo_root, ("g2-runtime",), ("tc02-*-result.json",))
    if record is None:
        return {"available": False, "source": None}
    result = record["data"]
    cases = result.get("cases") or {}
    g201 = cases.get("G2-01") or {}
    g202 = cases.get("G2-02") or {}
    g203 = cases.get("G2-03") or {}
    statuses = {key: (cases.get(key) or {}).get("status") for key in ("G2-01", "G2-02", "G2-03")}
    base = _base_case_evidence(record, result.get("status"))
    base.update(
        {
            "kind": "functional",
            "details": {
                "subcase_statuses": statuses,
                "failover_changed_buckets": len((g202.get("bucket_diff") or {}).get("changed", [])),
                "failover_unchanged_buckets": len((g202.get("bucket_diff") or {}).get("unchanged", [])),
                "failover_successful_flows": (g202.get("flows") or {}).get("successful"),
                "recovery_successful_flows": (g203.get("flows") or {}).get("successful"),
                "recovery_distribution": (g203.get("flows") or {}).get("distribution"),
                "nat_proof": g201.get("representative_nat_proof"),
            },
        }
    )
    return base


def load_testcase_evidence(repo_root: pathlib.Path = REPO_ROOT) -> dict[str, Any]:
    """Return the five testcase cards from runtime JSON, never embedded metrics."""
    return {
        "tc01": _ladder_case_evidence(
            repo_root, ("tc01-runtime",), ("tc01-*-result.json",), "TC01"
        ),
        "tc01b": _ladder_case_evidence(
            repo_root,
            ("tc1b-opt-runtime", "tc1b-runtime"),
            ("tc1b-opt-*-result.json", "tc1b-default-*-result.json"),
            "TC1b",
        ),
        "tc02": _tc02_case_evidence(repo_root),
        "tc03": _functional_case_evidence(
            repo_root, ("tc03-runtime",), ("tc03-*-result.json",), "TC03"
        ),
        "tc04": _functional_case_evidence(
            repo_root, ("tc04-runtime",), ("tc04-*-result.json",), "TC04"
        ),
    }


def load_runtime_evidence(repo_root: pathlib.Path = REPO_ROOT) -> dict[str, Any]:
    art = repo_root / "artifacts"
    build = repo_root / "build"

    env_path = art / "environment.json"
    env_data = json.loads(env_path.read_text(encoding="utf-8")) if env_path.exists() else None

    g1a_path, g1a = _latest_result(art / "g1a-runtime")
    g1b_path, g1b = _latest_result(art / "g1b-runtime")
    g2_path, g2 = _latest_result(art / "g2-runtime")

    g1a_summary = None
    if g1a:
        g1a_summary = {
            "status": g1a.get("status"),
            "run_id": g1a.get("run_id"),
            "started_at": g1a.get("started_at"),
            "finished_at": g1a.get("finished_at"),
            "artifact_path": str(g1a_path.relative_to(repo_root)) if g1a_path else None,
            "cases": [{"id": c.get("id"), "status": c.get("status")} for c in g1a.get("cases", [])],
            "cleanup_clean": all(len(v) == 0 for v in g1a.get("cleanup", {}).values() if isinstance(v, list)),
            "cleanup": g1a.get("cleanup", {}),
        }

    g1b_summary = None
    if g1b:
        vip_req = g1b.get("vip_request", {})
        neg = g1b.get("direct_backend_negative", {})
        captures = []
        for cap in vip_req.get("captures", []):
            captures.append({
                "pcap": pathlib.Path(cap.get("pcap", "")).name,
                "checksum_validated_packets": cap.get("checksum_validated_packets", 0),
                "pcap_sha256": cap.get("pcap_sha256", "")[:16],
                "decoded": (cap.get("decoded") or "")[:2400],
            })
        neg_packets = sum(c.get("checksum_validated_packets", 0) for c in neg.get("captures", []))
        g1b_summary = {
            "status": g1b.get("status"),
            "run_id": g1b.get("run_id"),
            "started_at": g1b.get("started_at"),
            "finished_at": g1b.get("finished_at"),
            "artifact_path": str(g1b_path.relative_to(repo_root)) if g1b_path else None,
            "desired_entry_count": g1b.get("desired_entry_count"),
            "reconciliation": g1b.get("reconciliation"),
            "vip_backend": vip_req.get("backend"),
            "captures": captures,
            "direct_backend_leaked_packets": neg_packets,
            "cleanup_clean": all(len(v) == 0 for v in g1b.get("cleanup", {}).values() if isinstance(v, list)),
        }

    g2_summary = None
    if g2:
        cases = g2.get("cases", {})
        g2_01 = cases.get("G2-01", {})
        g2_02 = cases.get("G2-02", {})
        g2_03 = cases.get("G2-03", {})
        ts2 = g2_02.get("timestamps", {})
        ts3 = g2_03.get("timestamps", {})

        def delta_ms(a: dict[str, Any] | None, b: dict[str, Any] | None) -> float | None:
            if not a or not b or a.get("monotonic") is None or b.get("monotonic") is None:
                return None
            return round((float(b["monotonic"]) - float(a["monotonic"])) * 1000.0, 2)

        journal_lines = []
        if g2_path:
            jpath = g2_path.parent / "controller-journal.jsonl"
            if jpath.exists():
                for line in jpath.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        try:
                            journal_lines.append(json.loads(line))
                        except json.JSONDecodeError:
                            pass

        g2_summary = {
            "status": g2.get("status"),
            "run_id": g2.get("run_id"),
            "started_at": g2.get("started_at"),
            "finished_at": g2.get("finished_at"),
            "artifact_path": str(g2_path.relative_to(repo_root)) if g2_path else None,
            "cases_status": {k: v.get("status") for k, v in cases.items()},
            "distributions": {
                "G2-01": g2_01.get("flows", {}).get("distribution", {}),
                "G2-02": g2_02.get("flows", {}).get("distribution", {}),
                "G2-03": g2_03.get("flows", {}).get("distribution", {}),
            },
            "flows_successful": {
                "G2-01": g2_01.get("flows", {}).get("successful", 0),
                "G2-02": g2_02.get("flows", {}).get("successful", 0),
                "G2-03": g2_03.get("flows", {}).get("successful", 0),
            },
            "nat_proof": g2_01.get("representative_nat_proof", {}),
            "failover_bucket_diff": {
                "changed_count": len(g2_02.get("bucket_diff", {}).get("changed", [])),
                "unchanged_count": len(g2_02.get("bucket_diff", {}).get("unchanged", [])),
                "changed": g2_02.get("bucket_diff", {}).get("changed", []),
            },
            "reintegration_bucket_diff": {
                "changed_count": len(g2_03.get("reintegration_diff", {}).get("changed", [])),
                "unchanged_count": len(g2_03.get("reintegration_diff", {}).get("unchanged", [])),
                "changed": g2_03.get("reintegration_diff", {}).get("changed", []),
            },
            "timings_ms": {
                "detect_down_ms": delta_ms(ts2.get("t0_stop"), ts2.get("t1_down")),
                "reconcile_failover_ms": delta_ms(ts2.get("t1_down"), ts2.get("t2_confirmed")),
                "total_failover_ms": delta_ms(ts2.get("t0_stop"), ts2.get("t2_confirmed")),
                "detect_up_ms": delta_ms(ts3.get("t4_restart"), ts3.get("t5_up")),
                "reconcile_reintegrate_ms": delta_ms(ts3.get("t5_up"), ts3.get("t6_reintegration_confirmed")),
                "total_recovery_ms": delta_ms(ts3.get("t4_restart"), ts3.get("t6_reintegration_confirmed")),
            },
            "health_events": g2_03.get("health_events") or g2_02.get("health_events") or [],
            "journal": journal_lines,
            "cleanup_clean": all(len(v) == 0 for v in g2.get("cleanup", {}).values() if isinstance(v, list)),
        }

    p4info_path = build / "load_balancer.p4info.txt"
    p4_src_path = repo_root / "p4src" / "load_balancer.p4"
    manifest_path = build / "pipeline-manifest.json"
    return {
        "testcases": load_testcase_evidence(repo_root),
        "environment": {
            "g1a_status": env_data.get("profiles", {}).get("g1a", {}).get("status") if env_data else None,
            "g3_status": env_data.get("profiles", {}).get("g3", {}).get("status") if env_data else None,
            "platform": env_data.get("platform") if env_data else None,
            "pipeline": env_data.get("pipeline") if env_data else None,
            "python_modules": {k: v.get("available") for k, v in (env_data or {}).get("python_modules", {}).items()},
        },
        "g1a": g1a_summary,
        "g1b": g1b_summary,
        "g2": g2_summary,
        "manifest": json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else None,
        "p4info_txt": p4info_path.read_text(encoding="utf-8") if p4info_path.exists() else "",
        "p4_source": p4_src_path.read_text(encoding="utf-8") if p4_src_path.exists() else "",
    }


def probe_http(host: str, port: int, path: str, timeout: float = 1.5) -> dict[str, Any]:
    t0 = time.perf_counter()
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        body = resp.read().decode("utf-8", errors="replace")
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "ok": resp.status == 200,
            "status_code": resp.status,
            "latency_ms": ms,
            "headers": {k: v for k, v in resp.getheaders() if k.lower() in ("x-backend-id", "server", "content-type")},
            "body": body,
        }
    except Exception as exc:
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {"ok": False, "status_code": None, "latency_ms": ms, "error": f"{type(exc).__name__}: {exc}", "body": ""}
    finally:
        conn.close()


ALLOWED_CLIENT_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("192.168.1.0/24"),
    ipaddress.ip_network("100.106.64.21/32"),
    ipaddress.ip_network("100.82.122.41/32"),
    ipaddress.ip_network("100.68.153.87/32"),
    ipaddress.ip_network("100.123.195.73/32"),
)

VERIFY_ALLOWED_IPS = frozenset((
    "127.0.0.1",
    "::1",
    "192.168.1.2",
    "100.106.64.21",
    "100.82.122.41",
    "100.68.153.87",
    "100.123.195.73",
))

VERIFY_ALLOWED_ORIGINS = frozenset((
    "http://192.168.1.12:8090",
    "http://100.106.64.21:8090",
    "http://127.0.0.1:8090",
    "http://localhost:8090",
))

CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'"
)


def check_cnmklt_hub_sso(cookie_header: str | None) -> dict[str, Any]:
    """Query service-hub SSO policy for cnmklt-demo (fail-closed if local policy says enabled)."""
    hub_cookie = ""
    if cookie_header:
        c = SimpleCookie()
        try:
            c.load(cookie_header)
            if HUB_SSO_COOKIE_NAME in c:
                hub_cookie = c[HUB_SSO_COOKIE_NAME].value
        except Exception:
            hub_cookie = ""
    res = verify_hub_sso(hub_cookie, "cnmklt-demo")
    # If Hub was temporarily unreachable, check local sso_policy.json so enabled=True fails closed
    if not res.get("sso_enabled") and not res.get("authenticated"):
        pol_path = pathlib.Path(os.environ.get("HUB_SSO_POLICY_FILE", "/home/cuong/service-hub/data/sso_policy.json"))
        if pol_path.is_file():
            try:
                pol = json.loads(pol_path.read_text(encoding="utf-8"))
                if isinstance(pol, dict) and pol.get("cnmklt-demo") is True:
                    res["sso_enabled"] = True
            except Exception:
                pass
    return res


def is_allowed_demo_client(raw_ip: str) -> bool:
    host = (raw_ip or "").strip()
    if host.startswith("::ffff:"):
        host = host[7:]
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return any(addr in net for net in ALLOWED_CLIENT_NETS)


def run_offline_verification(repo_root: pathlib.Path = REPO_ROOT) -> dict[str, Any]:
    t0 = time.perf_counter()
    proc = subprocess.run(
        [
            "bash",
            "-c",
            'cd "$1" && ([ -r "$2" ] && source "$2" || true) && make validate-config && make static-contract && make controller-dry-run',
            "cnmklt-verify",
            str(repo_root),
            str(P4LAB_ENV),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "elapsed_ms": elapsed_ms,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-2000:],
    }


def make_handler(state: LoadBalancerDemoState) -> type[BaseHTTPRequestHandler]:
    verify_lock = threading.Lock()
    verify_job: subprocess.Popen | None = None
    verify_targets = frozenset(("all", "validate-config", "static-contract", "controller-dry-run"))

    class DemoHandler(BaseHTTPRequestHandler):
        server_version = "P4SDNDemo/1.0"
        sys_version = ""

        def version_string(self) -> str:
            return self.server_version

        def _send_security_headers(self) -> None:
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            self.send_header("Content-Security-Policy", CSP_HEADER)

        def _send_json(self, code: int, payload: Any) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(raw)

        def _send_file(self, path: pathlib.Path) -> None:
            if not path.exists() or not path.is_file():
                self._send_json(404, {"error": "Not found"})
                return
            ctype, _ = mimetypes.guess_type(str(path))
            raw = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", f"{ctype or 'application/octet-stream'}; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-cache")
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                return {}
            raw = self.rfile.read(min(length, 65536))
            return json.loads(raw.decode("utf-8"))

        def _require_hub_sso_if_enabled(self, path: str, *, is_html_page: bool = False) -> bool:
            if path == "/api/health":
                return True
            sso = check_cnmklt_hub_sso(self.headers.get("Cookie"))
            if not sso.get("sso_enabled"):
                return True
            if sso.get("authenticated"):
                return True
            if is_html_page:
                host_hdr = (self.headers.get("Host") or "127.0.0.1:8090").split(":")[0]
                hub_port = int(sso.get("hub_port") or 8888)
                cur_url = f"http://{self.headers.get('Host') or (host_hdr + ':8090')}{self.path}"
                loc = f"http://{host_hdr}:{hub_port}/?next={quote(cur_url, safe='')}"
                self.send_response(302)
                self.send_header("Location", loc)
                self.send_header("Cache-Control", "no-store")
                self._send_security_headers()
                self.end_headers()
                return False
            self._send_json(401, {"error": "Yêu cầu đăng nhập Server Hub (Hub SSO đang bật cho CNMKLT Demo)."})
            return False

        def do_GET(self) -> None:  # noqa: N802
            if not is_allowed_demo_client(self.client_address[0]):
                self._send_json(403, {"error": "Client IP not permitted."})
                return
            parsed = urlparse(self.path)
            path = parsed.path
            if not self._require_hub_sso_if_enabled(path, is_html_page=(path in ("/", "/index.html"))):
                return
            if path == "/" or path == "/index.html":
                self._send_file(STATIC_DIR / "index.html")
            elif path.startswith("/static/"):
                rel = pathlib.Path(path[len("/static/"):]).name
                self._send_file(STATIC_DIR / rel)
            elif path == "/api/health":
                self._send_json(200, {"status": "ok", "service": "cnmklt-p4-demo", "repo": str(state.repo_root)})
            elif path == "/api/overview":
                self._send_json(200, state.snapshot())
            elif path == "/api/tables":
                self._send_json(200, state.formatted_tables())
            elif path == "/api/evidence":
                self._send_json(200, load_runtime_evidence(state.repo_root))
            elif path == "/api/live-services":
                self._send_json(200, {
                    "backend_data_8081": probe_http("127.0.0.1", 8081, "/demo-probe"),
                    "health_endpoint_8082": probe_http("127.0.0.1", 8082, "/health"),
                    "checked_at": time.strftime("%H:%M:%S"),
                })
            else:
                self._send_json(404, {"error": f"Unknown route: {path}"})

        def _check_verify_authorized(self) -> bool:
            client_ip = str(self.client_address[0] or "")
            if client_ip.startswith("::ffff:"):
                client_ip = client_ip[7:]
            origin = self.headers.get("Origin")
            if (
                client_ip not in VERIFY_ALLOWED_IPS
                or origin not in VERIFY_ALLOWED_ORIGINS
                or self.headers.get("X-P4-Console") != "live-check"
            ):
                self._send_json(403, {"error": "Chỉ mở nút chạy trên ThinkPad hoặc Ubuntu lab."})
                return False
            return True

        def _start_verify(self) -> None:
            nonlocal verify_job
            if not self._check_verify_authorized():
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 2 <= length <= 100 or self.headers.get_content_type() != "application/json":
                    raise ValueError
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict) or set(data) != {"target"}:
                    raise ValueError
                target = data["target"]
                if not isinstance(target, str) or target not in verify_targets:
                    raise ValueError
            except (ValueError, UnicodeError):
                self._send_json(400, {"error": "Chỉ hỗ trợ các bước G0 có trong danh sách."})
                return
            with verify_lock:
                if verify_job is not None and verify_job.poll() is None:
                    self._send_json(409, {"error": "G0 đang chạy. Chờ lần này kết thúc."})
                    return
                run_id = uuid.uuid4().hex
                runner = STATIC_DIR.parent / "p4_run_g0.py"
                try:
                    verify_job = subprocess.Popen(
                        [sys.executable, str(runner), "--target", target, "--run-id", run_id],
                        cwd=STATIC_DIR.parent, stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                except OSError:
                    self._send_json(503, {"error": "Không khởi động được bộ kiểm tra G0."})
                    return
            self._send_json(202, {"run_id": run_id, "target": target})

        def do_POST(self) -> None:  # noqa: N802
            if not is_allowed_demo_client(self.client_address[0]):
                self._send_json(403, {"error": "Client IP not permitted."})
                return
            parsed = urlparse(self.path)
            path = parsed.path
            if not self._require_hub_sso_if_enabled(path, is_html_page=False):
                return
            if path == "/api/verify/start":
                self._start_verify()
                return
            if path == "/api/verify/offline":
                if not self._check_verify_authorized():
                    return
                if not verify_lock.acquire(blocking=False):
                    self._send_json(409, {"error": "G0 đang chạy. Chờ lần này kết thúc."})
                    return
                try:
                    if verify_job is not None and verify_job.poll() is None:
                        self._send_json(409, {"error": "G0 đang chạy. Chờ lần này kết thúc."})
                        return
                    self._send_json(200, run_offline_verification(state.repo_root))
                except Exception as exc:
                    self._send_json(500, {"error": f"{type(exc).__name__}: {exc}"})
                finally:
                    verify_lock.release()
                return
            try:
                body = self._read_json_body()
                if path == "/api/sim/action":
                    action = str(body.get("action", ""))
                    backend = body.get("backend")
                    self._send_json(200, state.apply_action(action, backend))
                elif path == "/api/sim/packet":
                    client = str(body.get("client", "c1"))
                    dst_ip = str(body.get("dst_ip", state.vip_ip))
                    dst_port = int(body.get("dst_port", state.vip_port))
                    src_port = int(body.get("src_port") or random.randint(31000, 60000))
                    res = state.simulate_packet(client, dst_ip, dst_port, src_port)
                    res["snapshot"] = state.snapshot()
                    self._send_json(200, res)
                elif path == "/api/sim/burst":
                    count = int(body.get("count", 48))
                    base_port = int(body.get("base_port", 31000))
                    self._send_json(200, state.simulate_burst(count, base_port))

                else:
                    self._send_json(404, {"error": f"Unknown route: {path}"})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            except Exception as exc:
                self._send_json(500, {"error": f"{type(exc).__name__}: {exc}"})

        def log_message(self, _fmt: str, *_args: object) -> None:
            return

    return DemoHandler


def main() -> int:
    parser = argparse.ArgumentParser(description="P4/SDN L4 Load Balancer Demo Web App")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8090)
    args = parser.parse_args()
    demo_state = LoadBalancerDemoState(REPO_ROOT)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(demo_state))
    print(f"CNMKLT P4/SDN Demo listening on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
