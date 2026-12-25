#!/usr/bin/env python3
"""Bounded, safety-gated TC1b bottleneck-isolation acceptance runner.

Runs the EXACT same compiled 4-table P4 pipeline and 7-port Mininet/BMv2 lab
as TC01, replacing only the Python ThreadingHTTPServer/asyncio harness with
compiled C epoll binaries (build/tc1b-fast-backend & build/tc1b-fast-client)
to isolate harness bottlenecks vs BMv2 software switch CPU ceiling vs P4 algorithm.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any
import uuid

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
for entry in (str(ROOT), str(TOOLS), str(TOOLS / "tc1b")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from controller.config import ControllerConfig, load_controller_config
from controller.desired_state import bucket_assignments, build_desired_state
from controller.journal import Journal
from controller.p4info import P4InfoResolver
from controller.p4runtime_transport import BMv2P4RuntimeTransport
from controller.pipeline import load_pipeline_identity
from controller.reconciler import Reconciler
from check_p4info_contract import validate as validate_p4info_contract
from g1a_safety import (
    PRE_FLIGHT_MAX_AGE_SECONDS,
    audit,
    compare_ovs_baseline,
    effective_capabilities,
    project_path,
    runtime_python_evidence,
    safe_artifact_path,
    sha256_file,
    utc_now,
    write_json,
)
from run_g1a_runtime_acceptance import (
    AcceptanceFailure,
    assert_fresh_switch_state,
    assert_topology,
    cleanup_services,
    configure_and_validate_hosts,
    read_service_pid,
    verify_cleanup,
    wait_for_http,
)
from run_g1b_runtime_acceptance import _wait_for_grpc
from tc1b_orchestrator import run_tc1b_ladder
from topology.host_setup import cleanup_host
from topology.mininet_topology import build_network, expected_interface_pairs
from topology.switch_launcher import launch_switch, require_bmv2, stop_switch, validate_switch_command

RECEIPT_CONSUMPTION_DIR = "tc1b-preflight-consumed"
DEFAULT_FAST_BACKEND = ROOT / "build/tc1b-fast-backend"
DEFAULT_FAST_CLIENT = ROOT / "build/tc1b-fast-client"


def _resolve_bmv2(args: argparse.Namespace) -> tuple[Path, Path | None, Path | None]:
    """Resolve the exact BMv2 binary and selected toolchain directories."""
    raw_prefix = getattr(args, "bmv2_prefix", None)
    if raw_prefix is None:
        return Path(require_bmv2()).resolve(), None, None

    prefix = Path(raw_prefix).expanduser()
    if not prefix.is_absolute():
        raise RuntimeError("BLOCKED: --bmv2-prefix must be an absolute directory")
    prefix = prefix.resolve()
    binary = Path(require_bmv2(prefix / "bin" / "simple_switch_grpc"))
    library_dir = prefix / "lib"
    if not library_dir.is_dir():
        raise RuntimeError(
            f"BLOCKED: BMv2 library directory is missing: {library_dir}"
        )
    return binary, prefix, library_dir


def _configure_bmv2_environment(args: argparse.Namespace) -> None:
    """Expose the selected BMv2 runtime libraries to the switch process."""
    _binary, prefix, library_dir = _resolve_bmv2(args)
    if prefix is None or library_dir is None:
        return

    os.environ["PATH"] = os.pathsep.join(
        value for value in (str(prefix / "bin"), os.environ.get("PATH", "")) if value
    )
    os.environ["LD_LIBRARY_PATH"] = os.pathsep.join(
        value for value in (str(library_dir), os.environ.get("LD_LIBRARY_PATH", "")) if value
    )


def _controller_hashes() -> dict[str, str]:
    return {
        str(path.relative_to(ROOT)): sha256_file(path)
        for path in sorted((ROOT / "controller").glob("*.py"))
    }


def _artifact_hashes(p4info: Path, pipeline_json: Path, manifest: Path, controller_config: Path) -> dict[str, str]:
    return {
        "p4info": sha256_file(p4info),
        "pipeline_json": sha256_file(pipeline_json),
        "manifest": sha256_file(manifest),
        "controller_config": sha256_file(controller_config),
    }


def _receipt_path(path: Path) -> Path:
    return safe_artifact_path(project_path(path, artifact=True))


def _expected(args: argparse.Namespace, config: ControllerConfig) -> dict[str, Any]:
    p4info = project_path(args.p4info, require_regular=True)
    pipeline_json = project_path(args.pipeline_json, require_regular=True)
    manifest = project_path(args.manifest, require_regular=True)
    controller_config = project_path(args.controller_config, require_regular=True)
    fast_backend = project_path(args.fast_backend, require_regular=True)
    fast_client = project_path(args.fast_client, require_regular=True)
    identity = load_pipeline_identity(p4info, pipeline_json, manifest, config.lab.device_id)
    bmv2_binary, bmv2_prefix, bmv2_library_dir = _resolve_bmv2(args)
    return {
        "pipeline": identity.__dict__,
        "artifact_sha256": _artifact_hashes(p4info, pipeline_json, manifest, controller_config),
        "controller_source_sha256": _controller_hashes(),
        "runner_sha256": sha256_file(Path(__file__).resolve()),
        "orchestrator_sha256": sha256_file(TOOLS / "tc1b" / "tc1b_orchestrator.py"),
        "fast_backend_sha256": sha256_file(fast_backend),
        "fast_client_sha256": sha256_file(fast_client),
        "bmv2_binary": str(bmv2_binary),
        "bmv2_binary_sha256": sha256_file(bmv2_binary),
        "bmv2_prefix": str(bmv2_prefix) if bmv2_prefix is not None else None,
        "bmv2_library_dir": (
            str(bmv2_library_dir) if bmv2_library_dir is not None else None
        ),
        "device_id": config.lab.device_id,
        "grpc_address": config.lab.grpc_address,
        "thrift_port": config.lab.thrift_port,
        "expected_interfaces": [name for _, name in expected_interface_pairs(config.lab)],
        "case": "TC1b-bottleneck-isolation",
    }


def make_preflight(args: argparse.Namespace) -> dict[str, Any]:
    caps = effective_capabilities()
    if caps["euid"] != 0 or not caps["cap_net_admin"]:
        raise RuntimeError("BLOCKED: TC1b preflight requires root and CAP_NET_ADMIN")
    runtime = runtime_python_evidence()
    if runtime["status"] != "PASS":
        raise RuntimeError("BLOCKED: selected isolated interpreter cannot satisfy the Mininet import contract")
    config = load_controller_config()
    expected = _expected(args, config)
    validate_p4info_contract(project_path(args.p4info, require_regular=True))
    P4InfoResolver.from_file(project_path(args.p4info, require_regular=True))
    safety = audit(config.lab, project_path(args.pipeline_json, require_regular=True), privileged=True)
    if safety["status"] != "PASS":
        raise RuntimeError(f"BLOCKED: TC1b safety audit is {safety['status']}")
    return {
        "schema": "tc1b-preflight-v1",
        "run_id": uuid.uuid4().hex,
        "generated_at": utc_now(),
        "status": "PASS",
        **expected,
        "runtime_python": runtime,
        "p4info_contract": "PASS",
        "safety_audit": safety,
    }


def consume_preflight(path: Path, args: argparse.Namespace) -> dict[str, Any]:
    receipt_path = _receipt_path(path)
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"BLOCKED: invalid TC1b preflight receipt: {error}") from error
    if receipt.get("schema") != "tc1b-preflight-v1" or receipt.get("status") != "PASS":
        raise RuntimeError("BLOCKED: receipt is not a passing TC1b preflight")
    try:
        issued = datetime.fromisoformat(str(receipt["generated_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError) as error:
        raise RuntimeError("BLOCKED: receipt has an invalid timestamp") from error
    if not 0 <= (datetime.now(timezone.utc) - issued).total_seconds() <= PRE_FLIGHT_MAX_AGE_SECONDS:
        raise RuntimeError("BLOCKED: TC1b preflight receipt is stale")
    config = load_controller_config()
    expected = _expected(args, config)
    if any(receipt.get(key) != value for key, value in expected.items()):
        raise RuntimeError("BLOCKED: TC1b receipt does not match current runner, binaries, controller, or compiler artifacts")
    fresh = audit(config.lab, project_path(args.pipeline_json, require_regular=True), privileged=True)
    if fresh["status"] != "PASS":
        raise RuntimeError(f"BLOCKED: fresh TC1b collision revalidation is {fresh['status']}")
    if compare_ovs_baseline(receipt["safety_audit"]["ovs_baseline"], fresh["ovs_baseline"])["status"] != "PASS":
        raise RuntimeError("BLOCKED: protected OVS baseline changed before TC1b topology creation")
    consumption_dir = safe_artifact_path(ROOT / "artifacts" / RECEIPT_CONSUMPTION_DIR)
    consumption_dir.mkdir(parents=True, exist_ok=True)
    consumed = safe_artifact_path(consumption_dir / f"{receipt['run_id']}-{sha256_file(receipt_path)}.json")
    try:
        descriptor = os.open(consumed, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as error:
        raise RuntimeError("BLOCKED: TC1b preflight receipt was already consumed") from error
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump({"run_id": receipt["run_id"], "receipt": str(receipt_path.relative_to(ROOT)), "consumed_at": utc_now()}, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    receipt["consumption_receipt"] = str(consumed.relative_to(ROOT))
    receipt["fresh_revalidation"] = fresh
    return receipt


def _snapshot(state: Any, config: ControllerConfig) -> dict[str, Any]:
    assignments = bucket_assignments(state)
    counts: dict[str, int] = {}
    for dip in assignments.values():
        counts[dip] = counts.get(dip, 0) + 1
    return {
        "entries": len(state.entries),
        "allocation_by_dip": dict(sorted(counts.items())),
        "expected_backend_dips": [backend.dip for backend in config.backends],
    }


def _tune_lab_namespace(host: Any) -> None:
    host.cmd(
        "sysctl -q -w net.ipv4.ip_local_port_range='10000 65535' "
        "net.ipv4.tcp_tw_reuse=1 net.core.somaxconn=4096 net.ipv4.tcp_max_syn_backlog=4096 2>/dev/null || true"
    )


def run(args: argparse.Namespace) -> dict[str, Any]:
    if not args.operator_approved_runtime:
        raise RuntimeError("BLOCKED: --operator-approved-runtime is required")
    caps = effective_capabilities()
    if caps["euid"] != 0 or not caps["cap_net_admin"]:
        raise RuntimeError("BLOCKED: TC1b runtime requires root and CAP_NET_ADMIN")
    receipt = consume_preflight(args.preflight, args)
    bmv2_binary, _bmv2_prefix, _bmv2_library_dir = _resolve_bmv2(args)
    config = load_controller_config()
    identity = load_pipeline_identity(args.p4info, args.pipeline_json, args.manifest, config.lab.device_id)
    resolver = P4InfoResolver.from_file(project_path(args.p4info, require_regular=True))
    fast_backend = project_path(args.fast_backend, require_regular=True)
    fast_client = project_path(args.fast_client, require_regular=True)
    baseline = build_desired_state(config)
    artifact_dir = _receipt_path(args.artifact_dir / receipt["run_id"])
    artifact_dir.mkdir(parents=True, exist_ok=False)
    result: dict[str, Any] = {
        "phase": "TC1b-bottleneck-isolation",
        "run_id": receipt["run_id"],
        "started_at": utc_now(),
        "receipt": receipt,
        "pipeline": identity.__dict__,
        "cases": {},
    }

    network = switch = transport = None
    owned_fast_backends: list[Any] = []
    service_pids: list[str] = []
    backend_data_pids: list[int] = []
    cleanup_errors: list[str] = []
    interfaces = [name for _, name in expected_interface_pairs(config.lab)]

    try:
        assert_fresh_switch_state(config.lab, project_path(args.pipeline_json, require_regular=True))
        network, topo_switch, _ = build_network(config.lab)
        network.start()
        result["topology"] = assert_topology(network, topo_switch, config.lab, artifact_dir)
        switch = launch_switch(
            config.lab,
            project_path(args.pipeline_json, require_regular=True),
            expected_interface_pairs(config.lab),
            artifact_dir / "bmv2.log",
            executable=bmv2_binary,
        )
        validate_switch_command(
            switch.command,
            config.lab,
            project_path(args.pipeline_json, require_regular=True),
            expected_interface_pairs(config.lab),
        )
        result["switch"] = {"pid": switch.process.pid, "command": list(switch.command)}
        configure_and_validate_hosts(network, config.lab, artifact_dir, result)

        for host_name in ("c1", "c2", "c3", "s1", "s2", "s3"):
            _tune_lab_namespace(network.get(host_name))

        start_sh = ROOT / "topology/scripts/start_backend.sh"
        for backend in config.backends:
            host = network.get(backend.name)
            log_path = artifact_dir / f"{backend.name}-fast-backend.log"
            log_fh = log_path.open("w", encoding="utf-8")
            proc = host.popen(
                [str(fast_backend), "--host", "0.0.0.0", "--port", "8080", "--backend-id", backend.name],
                stdout=log_fh, stderr=subprocess.STDOUT,
            )
            log_fh.close()
            owned_fast_backends.append(proc)
            backend_data_pids.append(proc.pid)
            service_pids.append(str(proc.pid))
            host.cmd(f"BACKEND_ID={backend.name} sh {start_sh} health")
            wait_for_http(host, "http://127.0.0.1/health", 200)
            service_pids.append(read_service_pid(host, backend.name, "health"))

        transport = BMv2P4RuntimeTransport(
            config.lab.grpc_address,
            project_path(args.p4info, require_regular=True),
            project_path(args.pipeline_json, require_regular=True),
            resolver,
        )
        _wait_for_grpc(transport)
        journal = Journal(artifact_dir / "controller-journal.jsonl")
        reconciler = Reconciler(transport, journal, identity, args.election_id)
        boot = reconciler.reconcile(baseline)
        if boot.status.value != "confirmed":
            raise AcceptanceFailure(f"TC1b bootstrap not confirmed: {boot.reason}")
        initial_snapshot = _snapshot(boot.actual, config)
        result["initial_bucket_snapshot"] = initial_snapshot
        if initial_snapshot["allocation_by_dip"] != {"10.0.0.11": 64, "10.0.0.12": 64, "10.0.0.13": 64}:
            raise AcceptanceFailure("initial allocation is not the verified 64/64/64 state")

        tc1b_out = run_tc1b_ladder(network, fast_client, switch.process.pid, backend_data_pids)
        result["cases"]["TC1b"] = tc1b_out
        post_state = transport.read_managed_state()
        result["post_traffic_readback_entries"] = len(post_state.entries)
        if not Reconciler._matches(boot.actual, post_state):
            raise AcceptanceFailure("TC1b post-traffic table readback drifted from baseline")
        result["status"] = tc1b_out["status"]
    except Exception as error:
        result["error"] = {"type": type(error).__name__, "message": str(error)}
        result["status"] = "BLOCKED" if isinstance(error, RuntimeError) and str(error).startswith("BLOCKED:") else "FAIL"
    finally:
        for proc in owned_fast_backends:
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except Exception:
                    try:
                        proc.kill()
                        proc.wait(timeout=5)
                    except Exception as error:
                        cleanup_errors.append(f"fast_backend cleanup: {error}")
        if transport is not None:
            try:
                transport.close()
            except Exception as error:
                cleanup_errors.append(f"P4Runtime cleanup: {error}")
        if network is not None:
            cleanup_services(network, config.lab, cleanup_errors)
            for host in config.lab.hosts:
                try:
                    cleanup_host(network.get(host.name), host)
                except Exception as error:
                    cleanup_errors.append(f"host cleanup {host.name}: {error}")
        switch_pid = switch.process.pid if switch else None
        try:
            stop_switch(switch)
        except Exception as error:
            cleanup_errors.append(f"BMv2 cleanup: {error}")
        if network is not None:
            try:
                network.stop()
            except Exception as error:
                cleanup_errors.append(f"Mininet cleanup: {error}")
        result["cleanup"] = verify_cleanup(interfaces, switch_pid, [], service_pids, cleanup_errors)
        post = audit(config.lab, project_path(args.pipeline_json, require_regular=True), privileged=True)
        result["protected_ovs_comparison"] = compare_ovs_baseline(receipt["safety_audit"]["ovs_baseline"], post.get("ovs_baseline", {}))
        if result["protected_ovs_comparison"]["status"] != "PASS":
            cleanup_errors.append("protected OVS baseline changed or was unavailable")
        result["finished_at"] = utc_now()
        if cleanup_errors:
            result["status"] = "FAIL"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--operator-approved-runtime", action="store_true")
    parser.add_argument("--preflight", type=Path, default=ROOT / "artifacts/tc1b-preflight.json")
    parser.add_argument("--artifact-dir", type=Path, default=ROOT / "artifacts/tc1b-runtime")
    parser.add_argument("--p4info", type=Path, default=ROOT / "build/load_balancer.p4info.txt")
    parser.add_argument("--pipeline-json", type=Path, default=ROOT / "build/load_balancer.json")
    parser.add_argument("--manifest", type=Path, default=ROOT / "build/pipeline-manifest.json")
    parser.add_argument("--controller-config", type=Path, default=ROOT / "config/controller.yaml")
    parser.add_argument(
        "--bmv2-prefix",
        type=Path,
        default=None,
        help=(
            "absolute BMv2 toolchain prefix; uses PREFIX/bin/simple_switch_grpc "
            "and PREFIX/lib, and records the selected binary/hash in the receipt"
        ),
    )
    parser.add_argument("--fast-backend", type=Path, default=DEFAULT_FAST_BACKEND)
    parser.add_argument("--fast-client", type=Path, default=DEFAULT_FAST_CLIENT)
    parser.add_argument("--election-id", type=int, default=1)
    args = parser.parse_args()
    try:
        _configure_bmv2_environment(args)
        if args.preflight_only:
            receipt = make_preflight(args)
            target, digest = write_json(args.preflight, receipt)
            print(f"Wrote {target}\nartifact_sha256={digest}\nTC1b preflight status: PASS")
            return 0
        result = run(args)
    except RuntimeError as error:
        result = {"phase": "TC1b-bottleneck-isolation", "status": "BLOCKED" if str(error).startswith("BLOCKED:") else "FAIL", "error": str(error), "finished_at": utc_now()}
    except Exception as error:
        result = {"phase": "TC1b-bottleneck-isolation", "status": "FAIL", "error": f"{type(error).__name__}: {error}", "finished_at": utc_now()}
    target, digest = write_json(args.artifact_dir / str(result.get("run_id", "unstarted")) / "result.json", result)
    print(f"Wrote {target}\nartifact_sha256={digest}\nTC1b runtime status: {result['status']}")
    return {"PASS": 0, "PARTIAL_PASS_SATURATION_PROVEN": 0, "BLOCKED": 2, "FAIL": 1}.get(result["status"], 1)


if __name__ == "__main__":
    raise SystemExit(main())
