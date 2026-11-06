#!/usr/bin/env python3
"""Collect read-only Ubuntu APT evidence for protected systemd changes.

The tool intentionally uses only package metadata queries and ``apt-get -s``.
It writes the unmodified command output before drawing a transaction verdict.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess
from typing import Any

PROTECTED = {
    "openssh-server",
    "openssh-client",
    "network-manager",
    "netplan.io",
    "iproute2",
    "openvswitch-switch",
    "openvswitch-common",
    "ufw",
    "nftables",
    "iptables",
    "wpasupplicant",
    "systemd",
    "systemd-sysv",
    "systemd-networkd",
}
WATCHED = (
    "libsystemd-dev",
    "libsystemd0",
    "systemd",
    "systemd-sysv",
    "systemd-networkd",
    "libudev1",
    "libudev-dev",
)
BASELINE = tuple(
    "autoconf automake bison build-essential cmake flex git "
    "libboost-dev libboost-filesystem-dev libboost-graph-dev "
    "libboost-iostreams-dev libboost-program-options-dev libboost-regex-dev "
    "libboost-system-dev libboost-test-dev libboost-thread-dev libevent-dev "
    "libffi-dev libfl-dev libgc-dev libgmp-dev libgrpc++-dev libgrpc-dev "
    "libgtest-dev libpcap-dev libprotobuf-dev libreadline-dev libssl-dev "
    "libthrift-dev libtool libtool-bin mininet ninja-build pkg-config "
    "protobuf-compiler protobuf-compiler-grpc python3-dev python3-pip "
    "python3-venv tcpdump thrift-compiler valgrind".split()
)
CANDIDATES: dict[str, tuple[tuple[str, ...], tuple[str, ...], str]] = {
    "full-baseline": (BASELINE, (), "reviewed-bootstrap-semantics"),
    "full-no-recommends": (
        BASELINE,
        ("--no-install-recommends",),
        "diagnostic-only-different-install-semantics",
    ),
    "source-build-minimal": (
        tuple(p for p in BASELINE if p not in {"mininet", "tcpdump", "valgrind"}),
        ("--no-install-recommends",),
        "G0-source-build-only",
    ),
    "source-build-plus-runtime": (
        tuple(p for p in BASELINE if p not in {"mininet", "valgrind"}),
        ("--no-install-recommends",),
        "G0-source-build-plus-capture-only",
    ),
    "full-runtime-minimal": (
        tuple(p for p in BASELINE if p != "valgrind"),
        ("--no-install-recommends",),
        "full-toolchain-but-different-install-semantics",
    ),
}


def normalized_package(token: str) -> str:
    """Remove an architecture suffix from an APT action's package token."""
    return token.split(":", 1)[0]


def run(command: list[str], output: Path) -> dict[str, Any]:
    """Run one read-only command and preserve stdout/stderr verbatim."""
    env = os.environ | {"LC_ALL": "C"}
    result = subprocess.run(command, text=True, capture_output=True, check=False, env=env)
    output.parent.mkdir(parents=True, exist_ok=True)
    body = result.stdout
    if result.stderr:
        body += "\n[stderr]\n" + result.stderr
    output.write_text(body, encoding="utf-8")
    return {
        "command": command,
        "returncode": result.returncode,
        "output": str(output),
    }


def action_lines(raw: str, prefix: str) -> list[str]:
    return [line for line in raw.splitlines() if line.startswith(prefix)]


def action_package(line: str) -> str | None:
    fields = line.split()
    if len(fields) < 2:
        return None
    return normalized_package(fields[1])


def parse_simulation(raw: str) -> dict[str, Any]:
    """Normalize APT action lines without discarding their original text."""
    upgrades = [
        line
        for line in action_lines(raw, "Inst ")
        if re.match(r"^Inst \S+ \[[^]]+\]", line)
    ]
    additions = [line for line in action_lines(raw, "Inst ") if line not in upgrades]
    removals = action_lines(raw, "Remv ")
    changed = additions + upgrades + removals
    changed_packages = {package for line in changed if (package := action_package(line))}
    totals = [
        line
        for line in raw.splitlines()
        if re.search(r"(?:upgraded,|newly installed|to remove|Need to get|After this operation)", line, re.I)
    ]
    disk_estimate = [line for line in raw.splitlines() if "After this operation" in line]
    return {
        "additions": additions,
        "upgrades": upgrades,
        "removals": removals,
        "protected_changes": [line for line in changed if action_package(line) in PROTECTED],
        "watched_chain_changes": [line for line in changed if action_package(line) in WATCHED],
        "changed_packages": sorted(changed_packages),
        "apt_totals": totals,
        "apt_estimated_package_delta": disk_estimate,
    }


def write_delta_files(directory: Path, deltas: dict[str, Any]) -> None:
    for category in (
        "additions",
        "upgrades",
        "removals",
        "protected_changes",
        "watched_chain_changes",
        "apt_totals",
        "apt_estimated_package_delta",
    ):
        lines = deltas[category]
        (directory / f"{category}.txt").write_text(
            "\n".join(lines) + ("\n" if lines else "(none)\n"), encoding="utf-8"
        )


def policy_candidate(policy_file: Path) -> str | None:
    match = re.search(r"^\s*Candidate:\s*(\S+)", policy_file.read_text(encoding="utf-8"), re.M)
    return match.group(1) if match else None


def package_available(metadata: dict[str, Any], package: str) -> bool:
    candidate = policy_candidate(Path(metadata[package]["policy"]["output"]))
    return candidate not in {None, "(none)"}


def collect_package_metadata(root: Path) -> dict[str, dict[str, Any]]:
    """Collect installed/candidate/dependency facts, including absent packages."""
    metadata: dict[str, dict[str, Any]] = {}
    for package in (*WATCHED, *BASELINE):
        directory = root / "availability" / package
        metadata[package] = {
            "installed": run(
                [
                    "dpkg-query",
                    "-W",
                    "-f=${binary:Package}\\t${db:Status-Status}\\t${Version}\\t${Architecture}\\n",
                    package,
                ],
                directory / "installed.txt",
            ),
            "policy": run(["apt-cache", "policy", package], directory / "policy.txt"),
            "show": run(
                ["apt-cache", "show", "--no-all-versions", package], directory / "show.txt"
            ),
            "depends": run(["apt-cache", "depends", package], directory / "depends.txt"),
        }
    for package in ("systemd", "libsystemd0", "libsystemd-dev"):
        run(
            ["apt-cache", "rdepends", "--installed", package],
            root / "commands" / f"{package}-rdepends-installed.txt",
        )
    return metadata


def direct_libsystemd_dev_parents(metadata: dict[str, dict[str, Any]]) -> list[str]:
    """Return top-level packages whose direct dependency output names libsystemd-dev."""
    parents = []
    for package in BASELINE:
        dependency_text = Path(metadata[package]["depends"]["output"]).read_text(encoding="utf-8")
        if re.search(r"^\s*(?:Depends|PreDepends):\s+libsystemd-dev(?:\s|$)", dependency_text, re.M):
            parents.append(package)
    return parents


def simulate(
    directory: Path,
    identifier: str,
    packages: tuple[str, ...],
    options: tuple[str, ...],
    metadata: dict[str, dict[str, Any]],
    classification: str,
) -> dict[str, Any]:
    directory.mkdir(parents=True, exist_ok=False)
    record = run(["apt-get", "-s", "install", *options, *packages], directory / "apt-simulate.raw.txt")
    deltas = parse_simulation(Path(record["output"]).read_text(encoding="utf-8"))
    write_delta_files(directory, deltas)
    unavailable = [package for package in packages if not package_available(metadata, package)]
    return {
        "id": identifier,
        "classification": classification,
        "packages": list(packages),
        "apt_options": list(options),
        "simulation": record,
        "unavailable_packages": unavailable,
        "deltas": deltas,
    }


def candidate_verdict(candidate: dict[str, Any]) -> tuple[str, list[str]]:
    reasons: list[str] = []
    if candidate["simulation"]["returncode"]:
        reasons.append("APT simulation failed")
    if candidate["unavailable_packages"]:
        reasons.append("requested package unavailable")
    if candidate["deltas"]["removals"]:
        reasons.append("package removals proposed")
    if candidate["deltas"]["protected_changes"]:
        reasons.append("protected package changes proposed")
    classification = candidate["classification"]
    if classification.startswith("G0-"):
        reasons.append("candidate omits Mininet and/or tcpdump")
    if "different-install-semantics" in classification:
        reasons.append("candidate changes reviewed bootstrap APT semantics")
    return ("GO" if not reasons else "NO-GO", reasons)


def summarize_probe(probe: dict[str, Any]) -> dict[str, Any]:
    changes = probe["deltas"]["watched_chain_changes"]
    changed_packages = set(probe["deltas"]["changed_packages"])
    if probe["simulation"]["returncode"]:
        finding = "simulation-failed"
    elif "libsystemd-dev" in changed_packages:
        finding = "introduces-libsystemd-dev"
    elif changes:
        finding = "changes-watched-systemd-chain-without-libsystemd-dev"
    else:
        finding = "no-watched-systemd-chain-change"
    return {
        "package": probe["id"].removeprefix("probe-"),
        "finding": finding,
        "watched_chain_changes": changes,
        "protected_changes": probe["deltas"]["protected_changes"],
        "returncode": probe["simulation"]["returncode"],
    }


def write_checksums(root: Path) -> None:
    files = sorted(path for path in root.rglob("*") if path.is_file() and path.name != "checksums.sha256")
    (root / "checksums.sha256").write_text(
        "".join(
            f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(root)}\n"
            for path in files
        ),
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", type=Path, required=True)
    parser.add_argument("--candidate", choices=tuple(CANDIDATES))
    parser.add_argument("--probe-package", choices=BASELINE)
    parser.add_argument("--root-available-gib", type=int)
    parser.add_argument("--p4-lab-available-gib", type=int)
    args = parser.parse_args()
    if args.candidate and args.probe_package:
        parser.error("--candidate and --probe-package are mutually exclusive")

    root = args.report_dir
    root.mkdir(parents=True, exist_ok=False)
    (root / "commands").mkdir()
    metadata = collect_package_metadata(root)
    direct_parents = direct_libsystemd_dev_parents(metadata)

    candidate_names = (
        [args.candidate]
        if args.candidate
        else ([] if args.probe_package else list(CANDIDATES))
    )
    candidate_results: list[dict[str, Any]] = []
    for name in candidate_names:
        packages, options, classification = CANDIDATES[name]
        candidate = simulate(
            root / "candidates" / name, name, packages, options, metadata, classification
        )
        verdict, reasons = candidate_verdict(candidate)
        candidate["verdict"] = verdict
        candidate["reasons"] = reasons
        (root / "candidates" / name / "summary.json").write_text(
            json.dumps(candidate, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        candidate_results.append(candidate)

    probe_packages = [args.probe_package] if args.probe_package else list(BASELINE)
    probe_results: list[dict[str, Any]] = []
    for package in probe_packages:
        probe = simulate(
            root / "probes" / package,
            f"probe-{package}",
            (package,),
            ("--no-install-recommends",),
            metadata,
            "single-top-level-causal-probe",
        )
        probe_results.append(summarize_probe(probe))

    causal = {
        "static_direct_libsystemd_dev_parents": direct_parents,
        "single_package_probes": probe_results,
        "interpretation": (
            "A probe that introduces libsystemd-dev is direct solver evidence for that "
            "top-level package. If no individual probe introduces it while a grouped "
            "candidate does, the available evidence demonstrates a group interaction, "
            "not a unique top-level cause."
        ),
    }
    document = {
        "schema_version": 2,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "apt_mutations_performed": False,
        "observed_capacity_before_gib": {
            "root": args.root_available_gib,
            "p4_lab": args.p4_lab_available_gib,
        },
        "protected_policy": sorted(PROTECTED),
        "watched_packages": list(WATCHED),
        "package_metadata": metadata,
        "causal_analysis": causal,
        "candidate_sets": candidate_results,
    }
    (root / "causal-analysis.json").write_text(
        json.dumps(causal, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (root / "investigation.json").write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    decisions = [
        f"{candidate['id']}: {candidate['verdict']} "
        f"({'; '.join(candidate['reasons']) or 'no simulated violation'})"
        for candidate in candidate_results
    ]
    (root / "decision.txt").write_text(
        ("\n".join(decisions) + "\n") if decisions else "",
        encoding="utf-8",
    )
    write_checksums(root)
    print(f"Wrote read-only investigation to {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
