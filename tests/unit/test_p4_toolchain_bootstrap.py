from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = ROOT / "tools" / "bootstrap_ubuntu_p4_toolchain.sh"
LOCK = ROOT / "config" / "p4-toolchain.lock.yaml"
REQUIREMENTS = ROOT / "requirements-p4-toolchain.txt"
INVESTIGATOR = ROOT / "tools" / "investigate_ubuntu_apt_dependencies.py"


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_verifier():
    return load_module(ROOT / "tools" / "verify_p4_toolchain.py", "p4_toolchain_verifier")


def load_investigator():
    return load_module(INVESTIGATOR, "p4_toolchain_investigator")


class ToolchainBootstrapTests(unittest.TestCase):
    def run_shell(self, script: str, *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        if env:
            environment.update(env)
        return subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            check=False,
            env=environment,
            timeout=15,
        )

    def write_stub(self, directory: Path, name: str, body: str) -> Path:
        path = directory / name
        path.write_text(f"#!/usr/bin/env bash\nset -eu\n{body}\n", encoding="utf-8")
        path.chmod(0o755)
        return path

    def apt_simulation_shell(self, report: Path) -> str:
        return (
            f"source {shlex.quote(str(BOOTSTRAP))}; "
            "require_ubuntu_26() { :; }; "
            f"main --apt-simulate --report-dir {shlex.quote(str(report))}"
        )

    def fake_preflight_environment(
        self,
        fake_bin: Path,
        *,
        target: str = "/opt/p4-lab",
        source: str = "/dev/sda3",
        fstype: str = "ext4",
        options: str = "rw,relatime",
        root_gib: int = 5,
        lab_gib: int = 30,
        apt_output: str = "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.",
        apt_exit: int = 0,
    ) -> Path:
        calls = fake_bin / "calls.log"
        self.write_stub(
            fake_bin,
            "findmnt",
            "case \"$2\" in\n"
            f"  TARGET) printf '%s\\n' {shlex.quote(target)} ;;\n"
            f"  SOURCE) printf '%s\\n' {shlex.quote(source)} ;;\n"
            f"  FSTYPE) printf '%s\\n' {shlex.quote(fstype)} ;;\n"
            f"  OPTIONS) printf '%s\\n' {shlex.quote(options)} ;;\n"
            "  *) exit 2 ;;\n"
            "esac",
        )
        self.write_stub(
            fake_bin,
            "df",
            "case \"$3\" in\n"
            f"  /) printf 'Avail\\n{root_gib}G\\n' ;;\n"
            f"  /opt/p4-lab) printf 'Avail\\n{lab_gib}G\\n' ;;\n"
            "  *) exit 2 ;;\n"
            "esac",
        )
        self.write_stub(
            fake_bin,
            "apt-get",
            f"printf '%s\\n' \"$*\" >> {shlex.quote(str(calls))}\n"
            f"printf '%s\\n' {shlex.quote(apt_output)}\n"
            f"exit {apt_exit}",
        )
        return calls

    def test_lock_keeps_all_isolated_paths_under_p4_lab(self) -> None:
        source = LOCK.read_text(encoding="utf-8")
        for key in ("sources", "builds", "toolchain", "prefix", "venv", "manifests", "logs", "artifacts"):
            self.assertIn(f"{key}: /opt/p4-lab/", source)
        self.assertIn("experimental", source)
        self.assertIn("Ubuntu 26.04", source)

    def test_manifest_uses_exact_reference_commits(self) -> None:
        source = LOCK.read_text(encoding="utf-8")
        for commit in (
            "3387e5dc8d74595c04a050bf36b52a54de13b698",
            "d28b31e4fa05b51f93b9810f5a3ef4a57fbfb8a8",
            "c0ff3aba77a78ed08dfcb8634f0875fa172e18ab",
            "45bbb002e86e5dafcbbb61499d122bb9982698c6",
            "e29ef7ec0bd34d4ceef88016383e53238ab5383c",
        ):
            self.assertIn(commit, source)

    def test_bootstrap_rejects_missing_approval_before_side_effects(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            fake_bin = Path(temporary) / "bin"
            fake_bin.mkdir()
            calls = self.fake_preflight_environment(fake_bin)
            result = self.run_shell(
                f"bash {shlex.quote(str(BOOTSTRAP))} --bootstrap",
                env={"PATH": f"{fake_bin}:{os.environ['PATH']}"},
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("refusing installation without --approve-install", result.stderr)
            self.assertFalse(calls.exists(), result.stdout + result.stderr)

    def test_simulation_rejects_unmounted_and_wrong_filesystems_before_apt(self) -> None:
        cases = (
            ("unmounted", None, "/opt/p4-lab", "/dev/sda3", "ext4", "rw,relatime", "/opt/p4-lab is not a mount point"),
            ("wrong-target", "/unexpected", "/unexpected", "/dev/sda3", "ext4", "rw,relatime", "unexpected mount target"),
            ("wrong-device", "/opt/p4-lab", "/opt/p4-lab", "/dev/sdb1", "ext4", "rw,relatime", "expected /opt/p4-lab on /dev/sda3"),
            ("wrong-type", "/opt/p4-lab", "/opt/p4-lab", "/dev/sda3", "xfs", "rw,relatime", "expected ext4 /opt/p4-lab"),
            ("read-only", "/opt/p4-lab", "/opt/p4-lab", "/dev/sda3", "ext4", "ro,relatime", "not mounted read-write"),
        )
        for name, first_target, target, source, fstype, options, message in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                temporary_path = Path(temporary)
                fake_bin = temporary_path / "bin"
                fake_bin.mkdir()
                calls = self.fake_preflight_environment(
                    fake_bin, target=target, source=source, fstype=fstype, options=options
                )
                if first_target is None:
                    self.write_stub(fake_bin, "findmnt", "exit 1")
                result = self.run_shell(
                    self.apt_simulation_shell(temporary_path / "report"),
                    env={"PATH": f"{fake_bin}:{os.environ['PATH']}"},
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertFalse(calls.exists(), result.stdout + result.stderr)

    def test_simulation_rejects_low_capacity_before_apt_and_accepts_thresholds(self) -> None:
        for name, root_gib, lab_gib, message in (
            ("root", 4, 30, "requires at least 5 GiB free on /"),
            ("lab", 5, 29, "requires at least 30 GiB free on /opt/p4-lab"),
        ):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                temporary_path = Path(temporary)
                fake_bin = temporary_path / "bin"
                fake_bin.mkdir()
                calls = self.fake_preflight_environment(fake_bin, root_gib=root_gib, lab_gib=lab_gib)
                result = self.run_shell(
                    self.apt_simulation_shell(temporary_path / "report"),
                    env={"PATH": f"{fake_bin}:{os.environ['PATH']}"},
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertFalse(calls.exists(), result.stdout + result.stderr)

        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            fake_bin = temporary_path / "bin"
            fake_bin.mkdir()
            calls = self.fake_preflight_environment(fake_bin, root_gib=5, lab_gib=30)
            result = self.run_shell(
                self.apt_simulation_shell(temporary_path / "report"),
                env={"PATH": f"{fake_bin}:{os.environ['PATH']}"},
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("-s install", calls.read_text(encoding="utf-8"))

    def test_apt_summary_separates_additions_upgrades_removals_and_root_estimate(self) -> None:
        apt_output = "\n".join(
            (
                "Inst new-package (1.0 Ubuntu:26.04/resolute [amd64])",
                "Inst old-package [1.0] (1.1 Ubuntu:26.04/resolute [amd64])",
                "0 upgraded, 1 newly installed, 0 to remove and 0 not upgraded.",
                "After this operation, 123 kB of additional disk space will be used.",
            )
        )
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            fake_bin = temporary_path / "bin"
            fake_bin.mkdir()
            self.fake_preflight_environment(fake_bin, apt_output=apt_output)
            report = temporary_path / "report"
            result = self.run_shell(
                self.apt_simulation_shell(report), env={"PATH": f"{fake_bin}:{os.environ['PATH']}"}
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            summary = (report / "apt-simulate-summary.txt").read_text(encoding="utf-8")
            self.assertIn("additions:\nInst new-package", summary)
            self.assertIn("upgrades:\nInst old-package", summary)
            self.assertIn("removals:\n(none)", summary)
            self.assertIn("protected_transaction=pass", summary)
            self.assertIn("root_available_before_gib=5", summary)
            self.assertIn("apt_estimated_root_filesystem_package_delta:", summary)

    def test_apt_simulation_preserves_reports_for_removal_protected_and_command_failure(self) -> None:
        cases = (
            ("removal", "Remv obsolete-package [1.0]", 0, "APT simulation rejects package removals"),
            ("protected", "Inst openssh-server (1:10.0)", 0, "APT simulation touches protected SSH/network/OVS package(s)"),
            ("failure", "E: Unable to locate package unavailable", 100, "apt simulation itself failed"),
        )
        for name, apt_output, apt_exit, message in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                temporary_path = Path(temporary)
                fake_bin = temporary_path / "bin"
                fake_bin.mkdir()
                self.fake_preflight_environment(fake_bin, apt_output=apt_output, apt_exit=apt_exit)
                report = temporary_path / "report"
                result = self.run_shell(
                    self.apt_simulation_shell(report), env={"PATH": f"{fake_bin}:{os.environ['PATH']}"}
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertTrue((report / "apt-simulate.raw.txt").is_file())
                summary = (report / "apt-simulate-summary.txt").read_text(encoding="utf-8")
                if name == "removal":
                    self.assertIn("removal_transaction=rejected", summary)
                if name == "protected":
                    self.assertIn("protected_transaction=rejected", summary)
                    self.assertIn("Inst openssh-server", summary)
                if name == "failure":
                    self.assertIn("simulation_command_status=fail", summary)

    def fake_investigation_environment(
        self, fake_bin: Path, *, apt_output: str = "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded."
    ) -> Path:
        calls = fake_bin / "calls.log"
        self.write_stub(
            fake_bin,
            "apt-get",
            f"printf '%s\\n' \"$*\" >> {shlex.quote(str(calls))}\n"
            "case \"$*\" in\n"
            "  *'install --no-install-recommends libevent-dev') printf '%s\\n' 'Inst libsystemd-dev (1.0)' 'Inst libsystemd0 [1.0] (1.1)' ;;\n"
            f"  *) printf '%s\\n' {shlex.quote(apt_output)} ;;\n"
            "esac",
        )
        self.write_stub(
            fake_bin,
            "dpkg-query",
            "printf '%s\\tinstalled\\t1.0\\tamd64\\n' \"${@: -1}\"",
        )
        self.write_stub(
            fake_bin,
            "apt-cache",
            "case \"$1\" in\n"
            "  policy) printf '  Installed: 1.0\\n  Candidate: 1.1\\n' ;;\n"
            "  depends) if [ \"$2\" = libevent-dev ]; then printf '  Depends: libsystemd-dev\\n'; else printf '  Depends: libc6\\n'; fi ;;\n"
            "  show) printf 'Package: %s\\nVersion: 1.1\\n' \"$3\" ;;\n"
            "  rdepends) printf 'Reverse Depends:\\n' ;;\n"
            "  *) exit 2 ;;\n"
            "esac",
        )
        return calls

    def investigation_shell(self, report: Path, *arguments: str) -> str:
        quoted_arguments = " ".join(shlex.quote(argument) for argument in arguments)
        return (
            f"source {shlex.quote(str(BOOTSTRAP))}; "
            "require_ubuntu_26() { :; }; "
            f"main --apt-investigate-systemd --report-dir {shlex.quote(str(report))} {quoted_arguments}"
        )

    def test_investigation_requires_explicit_report_and_rejects_invalid_modes(self) -> None:
        missing_report = self.run_shell(
            f"source {shlex.quote(str(BOOTSTRAP))}; main --apt-investigate-systemd"
        )
        self.assertNotEqual(missing_report.returncode, 0)
        self.assertIn("requires --report-dir DIR", missing_report.stderr)

        approved = self.run_shell(
            f"source {shlex.quote(str(BOOTSTRAP))}; "
            "main --apt-investigate-systemd --report-dir /tmp/report --approve-install"
        )
        self.assertNotEqual(approved.returncode, 0)
        self.assertIn("not valid with --apt-investigate-systemd", approved.stderr)

        wrong_mode = self.run_shell(
            f"source {shlex.quote(str(BOOTSTRAP))}; "
            "main --apt-simulate --candidate full-baseline"
        )
        self.assertNotEqual(wrong_mode.returncode, 0)
        self.assertIn("valid only with --apt-investigate-systemd", wrong_mode.stderr)

    def test_investigation_preflight_runs_before_metadata_or_apt_queries(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            fake_bin = temporary_path / "bin"
            fake_bin.mkdir()
            calls = self.fake_preflight_environment(fake_bin, root_gib=4)
            result = self.run_shell(
                self.investigation_shell(temporary_path / "report", "--probe-package", "libevent-dev"),
                env={"PATH": f"{fake_bin}:{os.environ['PATH']}"},
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("requires at least 5 GiB free on /", result.stderr)
            self.assertFalse(calls.exists(), result.stdout + result.stderr)

    def test_investigation_preserves_causal_and_transaction_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            fake_bin = temporary_path / "bin"
            fake_bin.mkdir()
            self.fake_preflight_environment(fake_bin)
            calls = self.fake_investigation_environment(fake_bin)
            report = temporary_path / "report"
            result = self.run_shell(
                self.investigation_shell(report, "--probe-package", "libevent-dev"),
                env={"PATH": f"{fake_bin}:{os.environ['PATH']}"},
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            document = (report / "investigation.json").read_text(encoding="utf-8")
            causal = (report / "causal-analysis.json").read_text(encoding="utf-8")
            decision = (report / "decision.txt").read_text(encoding="utf-8")
            self.assertIn('"root": 5', document)
            self.assertIn('"p4_lab": 30', document)
            self.assertIn("libevent-dev", causal)
            self.assertIn("introduces-libsystemd-dev", causal)
            self.assertEqual(decision, "")
            self.assertTrue((report / "checksums.sha256").is_file())
            self.assertIn("-s install --no-install-recommends libevent-dev", calls.read_text(encoding="utf-8"))
            self.assertTrue((report / "probes" / "libevent-dev" / "watched_chain_changes.txt").is_file())

    def test_investigation_classifies_protected_changes_and_absent_candidates(self) -> None:
        investigator = load_investigator()
        deltas = investigator.parse_simulation(
            "\n".join(
                (
                    "Inst libsystemd-dev (1.1)",
                    "Inst systemd [1.0] (1.1)",
                    "Remv obsolete-package [1.0]",
                )
            )
        )
        candidate = {
            "simulation": {"returncode": 0},
            "unavailable_packages": ["missing-package"],
            "deltas": deltas,
            "classification": "reviewed-bootstrap-semantics",
        }
        verdict, reasons = investigator.candidate_verdict(candidate)
        self.assertEqual(verdict, "NO-GO")
        self.assertIn("requested package unavailable", reasons)
        self.assertIn("package removals proposed", reasons)
        self.assertIn("protected package changes proposed", reasons)
        self.assertTrue(any(line.startswith("Inst systemd ") for line in deltas["protected_changes"]))

    def test_investigation_source_contains_only_read_only_apt_operations(self) -> None:
        source = INVESTIGATOR.read_text(encoding="utf-8")
        self.assertIn('["apt-get", "-s", "install"', source)
        self.assertIn('"dpkg-query"', source)
        self.assertIn('"apt-cache"', source)
        for forbidden in ("apt-get update", "apt-get install", "apt-mark", "sudo", "sources.list"):
            self.assertNotIn(forbidden, source)

    def test_clone_pinned_rejects_incorrect_resolved_commit_before_submodules(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            fake_bin = temporary_path / "bin"
            fake_bin.mkdir()
            calls = temporary_path / "git-calls.txt"
            self.write_stub(
                fake_bin,
                "git",
                f"printf '%s\\n' \"$*\" >> {shlex.quote(str(calls))}\n"
                "if [ \"$1\" = clone ]; then mkdir -p \"$4\"; exit 0; fi\n"
                "if [ \"$3\" = rev-parse ]; then printf '%040d\\n' 7; exit 0; fi\n"
                "exit 0",
            )
            command = (
                f"source {shlex.quote(str(BOOTSTRAP))}; "
                f"SRC_ROOT={shlex.quote(str(temporary_path / 'src'))}; "
                f"LOG_ROOT={shlex.quote(str(temporary_path / 'logs'))}; "
                f"MANIFEST_DIR={shlex.quote(str(temporary_path / 'manifest'))}; "
                "mkdir -p \"$SRC_ROOT\" \"$LOG_ROOT\" \"$MANIFEST_DIR\"; "
                "clone_pinned PI https://example.invalid/PI.git 1111111111111111111111111111111111111111 1"
            )
            result = self.run_shell(command, env={"PATH": f"{fake_bin}:{os.environ['PATH']}"})
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("PI commit verification failed", result.stderr)
            recorded = calls.read_text(encoding="utf-8")
            self.assertNotIn("submodule update", recorded)
            self.assertFalse((temporary_path / "manifest" / "PI-status.txt").exists())

    def test_partial_component_failures_retain_logs_and_stop_before_later_work(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            log_root = temporary_path / "logs"
            pi = temporary_path / "PI"
            pi.mkdir()
            (pi / "autogen.sh").write_text("#!/usr/bin/env bash\nexit 9\n", encoding="utf-8")
            (pi / "autogen.sh").chmod(0o755)
            marker = temporary_path / "later-stage-marker"
            command = (
                f"source {shlex.quote(str(BOOTSTRAP))}; "
                f"SRC_ROOT={shlex.quote(str(temporary_path))}; LOG_ROOT={shlex.quote(str(log_root))}; "
                "mkdir -p \"$LOG_ROOT\"; "
                "build_pi; touch " + shlex.quote(str(marker))
            )
            result = self.run_shell(command)
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue((log_root / "PI-build.log").is_file())
            self.assertFalse(marker.exists())

    def test_bmv2_and_p4c_failures_retain_stage_logs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            log_root = temporary_path / "logs"
            bmv2 = temporary_path / "behavioral-model"
            bmv2.mkdir()
            (bmv2 / "autogen.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            (bmv2 / "autogen.sh").chmod(0o755)
            (bmv2 / "configure").write_text("#!/usr/bin/env bash\nexit 12\n", encoding="utf-8")
            (bmv2 / "configure").chmod(0o755)
            result = self.run_shell(
                f"source {shlex.quote(str(BOOTSTRAP))}; "
                f"SRC_ROOT={shlex.quote(str(temporary_path))}; LOG_ROOT={shlex.quote(str(log_root))}; "
                f"PREFIX={shlex.quote(str(temporary_path / 'prefix'))}; mkdir -p \"$LOG_ROOT\"; build_bmv2"
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue((log_root / "behavioral-model-build.log").is_file())
            self.assertFalse((temporary_path / "prefix" / "bin" / "simple_switch_grpc").exists())

        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            fake_bin = temporary_path / "bin"
            fake_bin.mkdir()
            self.write_stub(fake_bin, "cmake", "exit 13")
            log_root = temporary_path / "logs"
            source = temporary_path / "p4c"
            source.mkdir()
            result = self.run_shell(
                f"source {shlex.quote(str(BOOTSTRAP))}; "
                f"SRC_ROOT={shlex.quote(str(temporary_path))}; BUILD_ROOT={shlex.quote(str(temporary_path / 'build'))}; "
                f"LOG_ROOT={shlex.quote(str(log_root))}; PREFIX={shlex.quote(str(temporary_path / 'prefix'))}; "
                "mkdir -p \"$LOG_ROOT\"; build_p4c",
                env={"PATH": f"{fake_bin}:{os.environ['PATH']}"},
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue((log_root / "p4c-configure.log").is_file())
            self.assertFalse((log_root / "p4c-build.log").exists())
            self.assertFalse((temporary_path / "prefix" / "bin" / "p4c-bm2-ss").exists())

    def test_bootstrap_installs_p4runtime_lib_into_venv_site_packages(self) -> None:
        source = BOOTSTRAP.read_text(encoding="utf-8")
        self.assertIn("site.getsitepackages()[0]", source)
        self.assertIn("p4runtime_lib", source)
        self.assertIn("unset PYTHONPATH", source)
        self.assertIn("export PYTHON=$VENV/bin/python", source)
        self.assertIn("export P4C=$PREFIX/bin/p4c-bm2-ss", source)
        self.assertIn("-I -c", source)

    def test_python_dependency_pins_are_exact(self) -> None:
        requirements = REQUIREMENTS.read_text(encoding="utf-8")
        for requirement in (
            "PyYAML==6.0.3",
            "requests==2.32.5",
            "grpcio==1.85.1",
            "protobuf==6.33.6",
            "scapy==2.8.0",
        ):
            self.assertIn(requirement, requirements)

    def test_verifier_requires_isolated_imports_and_resolved_versions(self) -> None:
        verifier = load_verifier()
        source = (ROOT / "tools" / "verify_p4_toolchain.py").read_text(encoding="utf-8")
        self.assertIn('environment.pop("PYTHONPATH", None)', source)
        self.assertIn('"-I"', source)
        self.assertIn("p4runtime_lib", source)
        self.assertIn("p4info_pb2", source)
        self.assertEqual(verifier.EXPECTED_DISTRIBUTIONS["grpcio"], "1.85.1")

    def test_command_gate_rejects_an_absent_executable(self) -> None:
        verifier = load_verifier()
        environment = {"PATH": "/nonexistent"}
        with patch.object(verifier.shutil, "which", return_value=None):
            result = verifier.command_gate("missing", "missing", environment)
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["reason"], "not found in isolated PATH")


if __name__ == "__main__":
    unittest.main()
