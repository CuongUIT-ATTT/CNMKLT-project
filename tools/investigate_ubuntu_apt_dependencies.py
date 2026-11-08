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
CORE_SYSTEMD_CONSTRAINTS = ("systemd", "systemd-sysv", "systemd-networkd")
CONSTRAINT_PROFILES = {
    "core-systemd": CORE_SYSTEMD_CONSTRAINTS,
    "all-protected": tuple(sorted(PROTECTED)),
}
# This is the exact top-level transaction used by the bootstrap and the only
# candidate eligible for a full G0/G1a APT-safety verdict.  On the target,
# libboost-dev provides the Boost.System development capability, so requesting
# the virtual libboost-system-dev name separately is redundant and unreliable.
BASELINE = tuple(
    "autoconf automake bison build-essential cmake flex git "
    "libboost-dev libboost-filesystem-dev libboost-graph-dev "
    "libboost-iostreams-dev libboost-program-options-dev libboost-regex-dev "
    "libboost-test-dev libboost-thread-dev libevent-dev libffi-dev libfl-dev "
    "libgc-dev libgmp-dev libgrpc++-dev libgrpc-dev libgtest-dev libpcap-dev "
    "libprotobuf-dev libreadline-dev libssl-dev libthrift-dev libtool libtool-bin "
    "mininet ninja-build pkg-config protobuf-compiler protobuf-compiler-grpc "
    "python3-dev python3-pip python3-venv tcpdump thrift-compiler valgrind".split()
)
METADATA_ONLY = (
    "libboost-system-dev",  # virtual capability provided by libboost-dev on target
    "libboost1.90-dev",  # concrete Boost.System implementation dependency
    "libboost-system1.90-dev",
    "libboost-system1.90.0",
    "libpcap0.8-dev",  # inspect implementation semantics; do not request yet
)
CAPABILITY_REQUIREMENTS = {
    "boost-system-development": {
        "virtual_package": "libboost-system-dev",
        "provider": "libboost-dev",
        "provider_dependency": "libboost1.90-dev",
        "reason": "PI proto/configure.ac links Boost.System and Boost.Thread",
    },
    "pcap-development": {
        "package": "libpcap-dev",
        "implementation_metadata": "libpcap0.8-dev",
        "reason": "BMv2 configure.ac checks libpcap pcap_create",
    },
    "g1a-mininet": {"package": "mininet", "reason": "G1a topology runtime"},
    "g1a-capture": {"package": "tcpdump", "reason": "G1a packet-capture evidence"},
}
SOURCE_CONSTRAINTS = {
    "PI": {
        "pin": "d28b31e4fa05b51f93b9810f5a3ef4a57fbfb8a8",
        "enabled_flags": ["--with-proto", "--without-internal-rpc", "--without-cli", "--without-bmv2"],
        "build_time_requirements": [
            "Boost.Thread and Boost.System (PI proto/configure.ac)",
            "protobuf, gRPC, protoc, grpc_cpp_plugin",
        ],
    },
    "behavioral-model": {
        "pin": "c0ff3aba77a78ed08dfcb8634f0875fa172e18ab",
        "enabled_flags": ["--with-pi", "--with-thrift", "--without-nanomsg"],
        "build_time_requirements": [
            "libpcap (configure AC_CHECK_LIB pcap_create)",
            "Boost.Thread, Boost.ProgramOptions, Boost.Filesystem, and Boost headers",
            "PI, Thrift, protobuf, and gRPC",
        ],
    },
    "p4c": {
        "pin": "45bbb002e86e5dafcbbb61499d122bb9982698c6",
        "enabled_flags": ["-DENABLE_BMV2=ON", "-DENABLE_GTESTS=OFF", "-DENABLE_TEST_TOOLS=OFF"],
        "build_time_requirements": [
            "Boost.Iostreams",
            "Boehm GC and BMv2 discovery",
            "Boost.Graph is optional; absent graph support is disabled",
        ],
    },
}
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
    "revised-source-compatible": (
        BASELINE,
        (),
        "full-g0-g1a-reviewed-bootstrap-semantics-pending-source-build-verification",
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


def version_transition(line: str) -> dict[str, str | None] | None:
    """Extract an APT action's observed package version transition, if present."""
    package = action_package(line)
    if package is None:
        return None
    upgrade = re.match(r"^Inst \S+ \[([^]]+)\] \(([^ )]+)", line)
    install = re.match(r"^Inst \S+ \(([^ )]+)", line)
    removal = re.match(r"^Remv \S+ \[([^]]+)\]", line)
    if upgrade:
        return {"package": package, "from": upgrade.group(1), "to": upgrade.group(2), "action": "upgrade"}
    if install:
        return {"package": package, "from": None, "to": install.group(1), "action": "install"}
    if removal:
        return {"package": package, "from": removal.group(1), "to": None, "action": "remove"}
    return {"package": package, "from": None, "to": None, "action": "observed"}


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
        "version_transitions": [
            transition for line in changed if (transition := version_transition(line)) is not None
        ],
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


def installed_record(metadata: dict[str, Any], package: str) -> dict[str, str | None]:
    """Return the observed dpkg record for a package without inferring availability."""
    raw = Path(metadata[package]["installed"]["output"]).read_text(encoding="utf-8")
    fields = raw.splitlines()[0].split("\t") if raw.splitlines() else []
    return {
        "package": fields[0] if len(fields) > 0 else package,
        "status": fields[1] if len(fields) > 1 else None,
        "installed_version": fields[2] if len(fields) > 2 and fields[2] else None,
        "architecture": fields[3] if len(fields) > 3 else None,
    }


def installed_status(metadata: dict[str, Any], package: str) -> str | None:
    """Return the dpkg status recorded for a package, if present."""
    return installed_record(metadata, package)["status"]


def package_resolution(metadata: dict[str, Any], package: str) -> dict[str, Any]:
    """Describe concrete APT package availability without guessing providers."""
    candidate = policy_candidate(Path(metadata[package]["policy"]["output"]))
    status = installed_status(metadata, package)
    if candidate not in {None, "(none)"}:
        state = "direct-candidate"
    elif status == "installed":
        state = "installed-without-candidate"
    else:
        state = "unavailable"
    return {
        "package": package,
        "candidate": candidate,
        **installed_record(metadata, package),
        "state": state,
        "available": state != "unavailable",
    }


def relation_present(raw: str, field: str, package: str) -> bool:
    """Match a Debian control relationship while tolerating version constraints."""
    return bool(
        re.search(
            rf"^\s*{field}:.*(?:[ ,]){re.escape(package)}(?:\s|\(|,|$)", raw, re.M
        )
    )


def capability_resolution(metadata: dict[str, Any], name: str) -> dict[str, Any]:
    """Resolve a declared build capability through its reviewed concrete provider."""
    requirement = CAPABILITY_REQUIREMENTS[name]
    if "virtual_package" not in requirement:
        package = requirement["package"]
        resolution = package_resolution(metadata, package)
        return {"name": name, "required_package": package, "satisfied": resolution["available"], **resolution}

    provider = requirement["provider"]
    provider_resolution = package_resolution(metadata, provider)
    show = Path(metadata[provider]["show"]["output"]).read_text(encoding="utf-8")
    depends = Path(metadata[provider]["depends"]["output"]).read_text(encoding="utf-8")
    provides_virtual = relation_present(show, "Provides", requirement["virtual_package"])
    depends_on_implementation = relation_present(
        depends, "Depends", requirement["provider_dependency"]
    )
    satisfied = provider_resolution["available"] and provides_virtual and depends_on_implementation
    return {
        "name": name,
        "virtual_package": requirement["virtual_package"],
        "provider": provider,
        "provider_resolution": provider_resolution,
        "provider_dependency": requirement["provider_dependency"],
        "provider_declares_virtual_capability": provides_virtual,
        "provider_depends_on_implementation": depends_on_implementation,
        "satisfied": satisfied,
        "state": "provided-by-concrete-package" if satisfied else "unresolved",
    }


def collect_package_metadata(root: Path) -> dict[str, dict[str, Any]]:
    """Collect installed/candidate/dependency facts, including absent packages."""
    metadata: dict[str, dict[str, Any]] = {}
    for package in dict.fromkeys((*WATCHED, *PROTECTED, *BASELINE, *METADATA_ONLY)):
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


def declared_dependency_edges(metadata: dict[str, dict[str, Any]], package: str) -> list[dict[str, str | None]]:
    """Preserve declared Depends/PreDepends relations; they are not solver causality."""
    raw = Path(metadata[package]["depends"]["output"]).read_text(encoding="utf-8")
    edges = []
    for line in raw.splitlines():
        match = re.match(r"^\s*(PreDepends|Depends):\s+([^ ]+)(?:\s+\(([^)]+)\))?", line)
        if match:
            edges.append({"from": package, "relation": match.group(1), "to": match.group(2), "constraint": match.group(3)})
    return edges


def direct_libsystemd_dev_parents(metadata: dict[str, dict[str, Any]]) -> list[str]:
    """Return direct declared parents, not a claim about solver-selected causality."""
    return [
        package
        for package in BASELINE
        if any(edge["to"] == "libsystemd-dev" for edge in declared_dependency_edges(metadata, package))
    ]


def protected_constraints(metadata: dict[str, dict[str, Any]], packages: tuple[str, ...]) -> list[dict[str, Any]]:
    """Construct exact installed-version solver requests without mutating package state."""
    constraints = []
    for package in packages:
        resolution = package_resolution(metadata, package)
        installed_version = resolution["installed_version"]
        constraints.append(
            {
                "package": package,
                "installed_version": installed_version,
                "candidate_version": resolution["candidate"],
                "requested": f"{package}={installed_version}" if installed_version else None,
                "available": bool(installed_version and resolution["available"]),
            }
        )
    return constraints


def simulate(
    directory: Path,
    identifier: str,
    packages: tuple[str, ...],
    options: tuple[str, ...],
    metadata: dict[str, dict[str, Any]],
    classification: str,
    constraints: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    directory.mkdir(parents=True, exist_ok=False)
    requested_constraints = constraints or []
    constraint_arguments = [
        constraint["requested"] for constraint in requested_constraints if constraint["requested"]
    ]
    record = run(
        ["apt-get", "-s", "install", *options, *packages, *constraint_arguments],
        directory / "apt-simulate.raw.txt",
    )
    deltas = parse_simulation(Path(record["output"]).read_text(encoding="utf-8"))
    write_delta_files(directory, deltas)
    package_resolutions = [package_resolution(metadata, package) for package in packages]
    unavailable = [
        resolution["package"] for resolution in package_resolutions if not resolution["available"]
    ]
    capabilities = {
        name: capability_resolution(metadata, name) for name in CAPABILITY_REQUIREMENTS
    }
    unresolved_capabilities = [name for name, resolution in capabilities.items() if not resolution["satisfied"]]
    unavailable_constraints = [
        constraint["package"] for constraint in requested_constraints if not constraint["available"]
    ]
    return {
        "id": identifier,
        "classification": classification,
        "packages": list(packages),
        "apt_options": list(options),
        "constraints": requested_constraints,
        "unavailable_installed_constraints": unavailable_constraints,
        "simulation": record,
        "package_resolutions": package_resolutions,
        "unavailable_packages": unavailable,
        "capability_resolutions": capabilities,
        "unresolved_capabilities": unresolved_capabilities,
        "deltas": deltas,
    }


def diagnostic_classification(candidate: dict[str, Any]) -> str:
    """Classify constrained evidence without claiming a causal dependency edge."""
    if candidate.get("unavailable_installed_constraints"):
        return "installed-version-unavailable"
    if candidate["simulation"]["returncode"]:
        return "protected-version-incompatibility"
    if candidate["deltas"]["protected_changes"]:
        return "protected-change-persists-under-constraint"
    return "no-reproduced-protected-change"


def summarize_constraint_diagnostic(candidate: dict[str, Any]) -> dict[str, Any]:
    """Return a compact comparison while retaining the complete candidate record."""
    return {
        "id": candidate["id"],
        "finding": candidate["diagnostic_finding"],
        "returncode": candidate["simulation"]["returncode"],
        "constraints": candidate["constraints"],
        "unavailable_installed_constraints": candidate["unavailable_installed_constraints"],
        "protected_changes": candidate["deltas"]["protected_changes"],
        "solver_observed_transitions": candidate["deltas"]["version_transitions"],
        "interpretation": (
            "This is diagnostic incompatibility evidence only. It does not authorize "
            "changes to APT sources, pins, holds, or installed packages."
        ),
    }


def candidate_verdict(candidate: dict[str, Any]) -> tuple[str, list[str]]:
    reasons: list[str] = []
    if candidate["simulation"]["returncode"]:
        reasons.append("APT simulation failed")
    if candidate["unavailable_packages"]:
        reasons.append("requested package unavailable")
    if candidate.get("unresolved_capabilities"):
        reasons.append("required package capability unresolved")
    if candidate.get("unavailable_installed_constraints"):
        reasons.append("installed protected version unavailable to solver")
    if candidate["deltas"]["removals"]:
        reasons.append("package removals proposed")
    if candidate["deltas"]["protected_changes"]:
        reasons.append("protected package changes proposed")
    classification = candidate["classification"]
    if classification.startswith("G0-"):
        reasons.append("candidate omits Mininet and/or tcpdump")
    if "different-install-semantics" in classification:
        reasons.append("candidate changes reviewed bootstrap APT semantics")
    if "pending-source-build-verification" in classification:
        reasons.append("source compatibility requires isolated PI/BMv2/P4C build evidence")
    if "diagnostic-only" in classification:
        reasons.append("diagnostic version constraint changes reviewed transaction semantics")
    return ("GO" if not reasons else "NO-GO", reasons)


def write_candidate_summary(directory: Path, candidate: dict[str, Any]) -> None:
    """Write a candidate's complete evidence after its raw output is preserved."""
    (directory / "summary.json").write_text(
        json.dumps(candidate, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def constrained_candidates(
    metadata: dict[str, dict[str, Any]],
) -> list[tuple[str, list[dict[str, Any]], str]]:
    """Return diagnostic-only protected-version simulations for the exact control set."""
    return [
        (
            f"revised-source-compatible-{identifier}-installed-versions",
            protected_constraints(metadata, packages),
            "diagnostic-only-protected-version-constraint-pending-source-build-verification",
        )
        for identifier, packages in CONSTRAINT_PROFILES.items()
    ]


def declared_edges_for_trace(metadata: dict[str, dict[str, Any]]) -> dict[str, list[dict[str, str | None]]]:
    """Collect declared relations separately from solver-observed transitions."""
    packages = (*("libpcap-dev", "libpcap0.8-dev"), *WATCHED, *CORE_SYSTEMD_CONSTRAINTS)
    return {
        package: declared_dependency_edges(metadata, package)
        for package in dict.fromkeys(packages)
    }


def isolated_libpcap_design() -> dict[str, Any]:
    """Document future validation requirements without treating them as build evidence."""
    return {
        "status": "design-only-not-built",
        "prefix": "/opt/p4-lab/toolchains/p4-2025-jun-01/third_party/libpcap/<version>/prefix",
        "containment": "all source, build, install, logs, manifests, and temporary paths stay under /opt/p4-lab",
        "forbidden_global_changes": ["/usr/local", "ldconfig", "/etc/ld.so.conf.d", "system library replacement"],
        "build_environment": ["PKG_CONFIG_PATH", "CMAKE_PREFIX_PATH", "process-local runtime library path"],
        "validation": [
            "record immutable upstream source identifier, checksum, license, and any patch checksums",
            "verify pinned BMv2 configure output/cache selects isolated libpcap headers and library",
            "verify BMv2 link command or binary dependency inspection resolves the isolated library",
            "verify runtime loader resolution is process-local and does not use global loader configuration",
            "run unchanged pinned BMv2 configure flags and later component gates only after separate approval",
        ],
    }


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
    parser.add_argument("--probe-package", choices=tuple(dict.fromkeys((*BASELINE, "libpcap0.8-dev"))))
    parser.add_argument("--constraint-profile", choices=tuple(CONSTRAINT_PROFILES))
    parser.add_argument("--root-available-gib", type=int)
    parser.add_argument("--p4-lab-available-gib", type=int)
    args = parser.parse_args()
    if args.candidate and args.probe_package:
        parser.error("--candidate and --probe-package are mutually exclusive")
    if args.constraint_profile and args.candidate != "revised-source-compatible":
        parser.error("--constraint-profile requires --candidate revised-source-compatible")
    if args.constraint_profile and args.probe_package:
        parser.error("--constraint-profile and --probe-package are mutually exclusive")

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
        write_candidate_summary(root / "candidates" / name, candidate)
        candidate_results.append(candidate)

    constraint_profiles = (
        [(args.constraint_profile, CONSTRAINT_PROFILES[args.constraint_profile])]
        if args.constraint_profile
        else ([] if args.candidate or args.probe_package else list(CONSTRAINT_PROFILES.items()))
    )
    constraint_results: list[dict[str, Any]] = []
    control_packages, control_options, _ = CANDIDATES["revised-source-compatible"]
    for profile_name, protected_packages in constraint_profiles:
        identifier = f"revised-source-compatible-{profile_name}-installed-versions"
        candidate = simulate(
            root / "constraints" / profile_name,
            identifier,
            control_packages,
            control_options,
            metadata,
            "diagnostic-only-protected-version-constraint-pending-source-build-verification",
            protected_constraints(metadata, protected_packages),
        )
        candidate["constraint_profile"] = profile_name
        candidate["diagnostic_finding"] = diagnostic_classification(candidate)
        verdict, reasons = candidate_verdict(candidate)
        candidate["verdict"] = verdict
        candidate["reasons"] = reasons
        write_candidate_summary(root / "constraints" / profile_name, candidate)
        constraint_results.append(candidate)

    probe_packages = [args.probe_package] if args.probe_package else list((*BASELINE, "libpcap0.8-dev"))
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
        "declared_dependency_edges": declared_edges_for_trace(metadata),
        "static_direct_libsystemd_dev_parents": direct_parents,
        "single_package_probes": probe_results,
        "interpretation": (
            "Declared Depends/PreDepends edges describe repository metadata, not a "
            "solver-selected cause. A probe that introduces libsystemd-dev is direct "
            "solver evidence for that top-level package. If no individual probe "
            "introduces it while a grouped candidate does, the available evidence "
            "demonstrates a group interaction, not a unique top-level cause."
        ),
    }
    constraint_diagnostics = [
        summarize_constraint_diagnostic(candidate) for candidate in constraint_results
    ]
    document = {
        "schema_version": 4,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "apt_mutations_performed": False,
        "observed_capacity_before_gib": {
            "root": args.root_available_gib,
            "p4_lab": args.p4_lab_available_gib,
        },
        "protected_policy": sorted(PROTECTED),
        "watched_packages": list(WATCHED),
        "capability_requirements": CAPABILITY_REQUIREMENTS,
        "source_constraints": SOURCE_CONSTRAINTS,
        "package_metadata": metadata,
        "declared_dependency_edges": causal["declared_dependency_edges"],
        "causal_analysis": causal,
        "candidate_sets": candidate_results,
        "constraint_diagnostics": constraint_diagnostics,
        "isolated_libpcap_design": isolated_libpcap_design(),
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
    decisions.extend(
        f"{candidate['id']}: {candidate['verdict']} "
        f"({candidate['diagnostic_finding']}; {'; '.join(candidate['reasons'])})"
        for candidate in constraint_results
    )
    (root / "decision.txt").write_text(
        ("\n".join(decisions) + "\n") if decisions else "",
        encoding="utf-8",
    )
    write_checksums(root)
    print(f"Wrote read-only investigation to {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
