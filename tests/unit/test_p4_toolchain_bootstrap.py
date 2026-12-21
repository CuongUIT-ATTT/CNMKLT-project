from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = ROOT / "tools" / "bootstrap_ubuntu_p4_toolchain.sh"
LOCK = ROOT / "config" / "p4-toolchain.lock.yaml"
REQUIREMENTS = ROOT / "requirements-p4-toolchain.txt"
INVESTIGATOR = ROOT / "tools" / "investigate_ubuntu_apt_dependencies.py"
BMV2_BOOST_COMPAT_PATCH = ROOT / "patches" / "behavioral-model" / "0001-remove-libboost_system-linkage.patch"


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
        # The Ubuntu login-shell setup can rewrite PATH while starting bash.
        # Restore this fixture's requested lookup path in the test shell so fake
        # system commands remain authoritative before the sourced bootstrap runs.
        script = f"export PATH={shlex.quote(environment['PATH'])}\n{script}"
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
            f"main --apt-simulate --dell-mount --report-dir {shlex.quote(str(report))}"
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

    def test_venv_bridge_is_explicit_and_repair_is_narrow(self) -> None:
        source = BOOTSTRAP.read_text(encoding="utf-8")
        self.assertIn('python3 -m venv --system-site-packages "$VENV"', source)
        self.assertIn("--repair-venv-system-site-packages", source)
        self.assertIn("repair-false-to-true", source)
        self.assertIn("already-true", source)
        self.assertIn("must contain exactly one well-formed include-system-site-packages setting", source)
        self.assertIn("venv-system-site-packages.txt", source)
        repair = source[source.index("repair_venv_system_site_packages() {"):source.index("write_provenance() {")]
        self.assertNotIn("rm -rf", repair)
        self.assertNotIn("python3 -m venv", repair)
        self.assertNotIn("pip install", repair)

    def test_venv_bridge_repair_rejects_invalid_configuration_without_modification(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            venv = root / "toolchains" / "p4-2025-jun-01" / "venv"
            manifest = root / "toolchains" / "p4-2025-jun-01" / "manifest"
            (venv / "bin").mkdir(parents=True)
            manifest.mkdir(parents=True)
            self.write_stub(venv / "bin", "python", "printf 'Python 3.14.4\\n'")
            config = venv / "pyvenv.cfg"
            config.write_text("home = /usr/bin\ninclude-system-site-packages = maybe\n", encoding="utf-8")
            result = self.run_shell(
                f"source {shlex.quote(str(BOOTSTRAP))}; ROOT={shlex.quote(str(root))}; "
                f"VENV={shlex.quote(str(venv))}; MANIFEST_DIR={shlex.quote(str(manifest))}; repair_venv_system_site_packages"
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("exactly one well-formed", result.stderr)
            self.assertIn("maybe", config.read_text(encoding="utf-8"))

    def test_venv_bridge_repair_updates_false_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            venv = root / "toolchains" / "p4-2025-jun-01" / "venv"
            manifest = root / "toolchains" / "p4-2025-jun-01" / "manifest"
            (venv / "bin").mkdir(parents=True)
            manifest.mkdir(parents=True)
            self.write_stub(venv / "bin", "python3", "printf 'Python 3.14.4\\n'")
            (venv / "bin" / "python").symlink_to("python3")
            config = venv / "pyvenv.cfg"
            config.write_text("home = /usr/bin\ninclude-system-site-packages = false\nversion = 3.14.4\n", encoding="utf-8")
            command = (
                f"source {shlex.quote(str(BOOTSTRAP))}; ROOT={shlex.quote(str(root))}; "
                f"VENV={shlex.quote(str(venv))}; MANIFEST_DIR={shlex.quote(str(manifest))}; repair_venv_system_site_packages"
            )
            first = self.run_shell(command)
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            self.assertIn("include-system-site-packages = true", config.read_text(encoding="utf-8"))
            self.assertIn("action=repair-false-to-true", (manifest / "venv-system-site-packages.txt").read_text(encoding="utf-8"))
            second = self.run_shell(command)
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            self.assertIn("action=already-true", (manifest / "venv-system-site-packages.txt").read_text(encoding="utf-8"))

    def test_verifier_requires_selected_interpreter_mininet_and_origin_split(self) -> None:
        source = (ROOT / "tools" / "verify_p4_toolchain.py").read_text(encoding="utf-8")
        self.assertIn('"-I"', source)
        self.assertIn("include-system-site-packages", source)
        self.assertIn("venv_module_origins", source)
        self.assertIn("mininet_module_origins", source)
        for module in ("mininet.cli", "mininet.link", "mininet.net", "mininet.node"):
            self.assertIn(module, source)
        for package in ("PyYAML", "requests", "grpcio", "protobuf", "scapy"):
            self.assertIn(package, source)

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

    def test_bmv2_boost_compat_patch_targets_only_pinned_autotools_linkage(self) -> None:
        patch = BMV2_BOOST_COMPAT_PATCH.read_text(encoding="utf-8")
        expected_paths = {
            "src/Makefile.am",
            "targets/l2_switch/Makefile.am",
            "targets/pna_nic/Makefile.am",
            "targets/psa_switch/Makefile.am",
            "targets/simple_router/Makefile.am",
            "targets/simple_switch/Makefile.am",
            "tests/Makefile.am",
            "tests/stress_tests/Makefile.am",
        }
        changed_paths = {
            line.split(" b/", 1)[0].removeprefix("diff --git a/")
            for line in patch.splitlines()
            if line.startswith("diff --git a/")
        }
        self.assertEqual(changed_paths, expected_paths)
        self.assertEqual(patch.count("-lboost_system"), 8)
        self.assertNotIn("CMakeLists.txt", patch)
        self.assertIn("+$(THRIFT_LIB) -lboost_program_options -lboost_filesystem", patch)
        self.assertEqual(
            hashlib.sha256(BMV2_BOOST_COMPAT_PATCH.read_bytes()).hexdigest(),
            "a8cd845ac77189c325261c4f6d1a3a360dd3111bae51f3ff4b454728e5223d74",
        )

    def test_bmv2_patch_checksum_failure_stops_before_autogen(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            fake_bin = temporary_path / "bin"
            fake_bin.mkdir()
            source = temporary_path / "behavioral-model"
            source.mkdir()
            prefix = temporary_path / "prefix"
            (prefix / "include" / "PI" / "target").mkdir(parents=True)
            for header in ("pi.h", "p4info.h"):
                (prefix / "include" / "PI" / header).write_text("/* PI */\n", encoding="utf-8")
            (prefix / "include" / "PI" / "target" / "pi_imp.h").write_text("/* PI */\n", encoding="utf-8")
            (prefix / "lib").mkdir()
            for library in ("pi", "pifeproto", "pigrpcserver", "pip4info"):
                (prefix / "lib" / f"lib{library}.so").write_text("", encoding="utf-8")
            autogen = source / "autogen.sh"
            autogen.write_text("#!/usr/bin/env bash\ntouch " + shlex.quote(str(temporary_path / "autogen-ran")) + "\n", encoding="utf-8")
            autogen.chmod(0o755)
            project = temporary_path / "project"
            patch = project / "patches" / "behavioral-model" / "compat.patch"
            patch.parent.mkdir(parents=True)
            patch.write_text("not a reviewed patch\n", encoding="utf-8")
            self.write_stub(fake_bin, "git", "if [ \"$3\" = rev-parse ]; then printf '%s\\n' c0ff3aba77a78ed08dfcb8634f0875fa172e18ab; fi")
            result = self.run_shell(
                f"source {shlex.quote(str(BOOTSTRAP))}; "
                f"PROJECT_ROOT={shlex.quote(str(project))}; SRC_ROOT={shlex.quote(str(temporary_path))}; "
                f"PREFIX={shlex.quote(str(prefix))}; LOG_ROOT={shlex.quote(str(temporary_path / 'logs'))}; "
                f"MANIFEST_DIR={shlex.quote(str(temporary_path / 'manifest'))}; BMV2_BOOST_COMPAT_PATCH=patches/behavioral-model/compat.patch; "
                "BMV2_BOOST_COMPAT_PATCH_SHA256=deadbeef; mkdir -p \"$LOG_ROOT\" \"$MANIFEST_DIR\"; build_bmv2",
                env={"PATH": f"{fake_bin}:{os.environ['PATH']}"},
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("compatibility patch checksum mismatch", result.stderr)
            self.assertFalse((temporary_path / "autogen-ran").exists())

    def test_bmv2_patch_is_applied_before_autogen_and_configure(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            fake_bin = temporary_path / "bin"
            fake_bin.mkdir()
            order = temporary_path / "order.txt"
            source = temporary_path / "behavioral-model"
            source.mkdir()
            prefix = temporary_path / "prefix"
            (prefix / "include" / "PI" / "target").mkdir(parents=True)
            for header in ("pi.h", "p4info.h"):
                (prefix / "include" / "PI" / header).write_text("/* PI */\n", encoding="utf-8")
            (prefix / "include" / "PI" / "target" / "pi_imp.h").write_text("/* PI */\n", encoding="utf-8")
            (prefix / "lib").mkdir()
            for library in ("pi", "pifeproto", "pigrpcserver", "pip4info"):
                (prefix / "lib" / f"lib{library}.so").write_text("", encoding="utf-8")
            self.write_stub(
                fake_bin,
                "git",
                f"printf 'git:%s:%s\\n' \"$3\" \"${{4:-}}\" >> {shlex.quote(str(order))}\n"
                "if [ \"$3\" = rev-parse ]; then printf '%s\\n' c0ff3aba77a78ed08dfcb8634f0875fa172e18ab; fi",
            )
            (source / "autogen.sh").write_text(
                "#!/usr/bin/env bash\nprintf 'autogen\\n' >> " + shlex.quote(str(order)) + "\n",
                encoding="utf-8",
            )
            (source / "autogen.sh").chmod(0o755)
            (source / "configure").write_text(
                "#!/usr/bin/env bash\nprintf 'configure\\n' >> " + shlex.quote(str(order)) + "\nexit 12\n",
                encoding="utf-8",
            )
            (source / "configure").chmod(0o755)
            result = self.run_shell(
                f"source {shlex.quote(str(BOOTSTRAP))}; "
                f"PROJECT_ROOT={shlex.quote(str(ROOT))}; SRC_ROOT={shlex.quote(str(temporary_path))}; "
                f"PREFIX={shlex.quote(str(prefix))}; LOG_ROOT={shlex.quote(str(temporary_path / 'logs'))}; "
                f"MANIFEST_DIR={shlex.quote(str(temporary_path / 'manifest'))}; mkdir -p \"$LOG_ROOT\" \"$MANIFEST_DIR\"; build_bmv2",
                env={"PATH": f"{fake_bin}:{os.environ['PATH']}"},
            )
            self.assertNotEqual(result.returncode, 0)
            events = order.read_text(encoding="utf-8").splitlines()
            self.assertLess(events.index("git:apply:--check"), events.index("git:apply:" + str(BMV2_BOOST_COMPAT_PATCH)))
            self.assertLess(events.index("git:diff:--name-only"), events.index("autogen"))
            self.assertLess(events.index("autogen"), events.index("configure"))
            self.assertTrue((temporary_path / "logs" / "behavioral-model-boost-compat.log").is_file())
            self.assertTrue((temporary_path / "manifest" / "behavioral-model-boost-compat.txt").is_file())

    def test_bmv2_patch_check_failure_stops_before_autogen(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            fake_bin = temporary_path / "bin"
            fake_bin.mkdir()
            source = temporary_path / "behavioral-model"
            source.mkdir()
            prefix = temporary_path / "prefix"
            (prefix / "include" / "PI" / "target").mkdir(parents=True)
            for header in ("pi.h", "p4info.h"):
                (prefix / "include" / "PI" / header).write_text("/* PI */\n", encoding="utf-8")
            (prefix / "include" / "PI" / "target" / "pi_imp.h").write_text("/* PI */\n", encoding="utf-8")
            (prefix / "lib").mkdir()
            for library in ("pi", "pifeproto", "pigrpcserver", "pip4info"):
                (prefix / "lib" / f"lib{library}.so").write_text("", encoding="utf-8")
            marker = temporary_path / "autogen-ran"
            (source / "autogen.sh").write_text(
                "#!/usr/bin/env bash\ntouch " + shlex.quote(str(marker)) + "\n", encoding="utf-8"
            )
            (source / "autogen.sh").chmod(0o755)
            self.write_stub(
                fake_bin,
                "git",
                "if [ \"$3\" = rev-parse ]; then printf '%s\\n' c0ff3aba77a78ed08dfcb8634f0875fa172e18ab; fi\n"
                "if [ \"$3\" = apply ] && [ \"$4\" = --check ]; then printf '%s\\n' rejected >&2; exit 13; fi",
            )
            result = self.run_shell(
                f"source {shlex.quote(str(BOOTSTRAP))}; "
                f"PROJECT_ROOT={shlex.quote(str(ROOT))}; SRC_ROOT={shlex.quote(str(temporary_path))}; "
                f"PREFIX={shlex.quote(str(prefix))}; LOG_ROOT={shlex.quote(str(temporary_path / 'logs'))}; "
                f"MANIFEST_DIR={shlex.quote(str(temporary_path / 'manifest'))}; mkdir -p \"$LOG_ROOT\" \"$MANIFEST_DIR\"; build_bmv2",
                env={"PATH": f"{fake_bin}:{os.environ['PATH']}"},
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("rejected", (temporary_path / "logs" / "behavioral-model-boost-compat.log").read_text(encoding="utf-8"))
            self.assertFalse(marker.exists())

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

    def test_default_simulation_needs_no_lab_directory_or_sudo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            calls = self.fake_preflight_environment(project)
            for tool in ("sudo", "df", "findmnt"):
                self.write_stub(project, tool, "exit 99")
            result = self.run_shell(
                f"source {shlex.quote(str(BOOTSTRAP))}; require_ubuntu_26() {{ :; }}; "
                f"PROJECT_ROOT={shlex.quote(tmp)}; main --apt-simulate",
                env={"PATH": f"{project}:{os.environ['PATH']}"},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(
                (project / "artifacts/apt-review/apt-simulate-summary.txt").is_file()
            )
            self.assertTrue(calls.read_text().startswith("-s install "))

    def test_directory_checks_on_shared_and_separate_filesystems(self) -> None:
        gib = 1 << 30
        for options, device, system, lab, allowed in (
            ("rw,relatime", 1, 35 * gib, 35 * gib, True),
            ("rw", 1, 35 * gib - 1, 35 * gib - 1, False),
            ("rw", 2, 5 * gib, 30 * gib, True),
            ("rw", 2, 5 * gib - 1, 30 * gib, False),
            ("rw", 2, 5 * gib, 30 * gib - 1, False),
            ("ro", 1, 40 * gib, 40 * gib, False),
            ("rw,noexec", 1, 40 * gib, 40 * gib, False),
        ):
            with (
                self.subTest(options=options, system=system, lab=lab),
                tempfile.TemporaryDirectory() as tmp,
            ):
                directory = Path(tmp)
                self.write_stub(directory, "findmnt", f"echo {options}")
                self.write_stub(
                    directory,
                    "stat",
                    'case "$2" in %u) echo 0;; %a) echo 755;; '
                    f"%d) if [[ $3 == / ]]; then echo 1; else echo {device}; fi;; esac",
                )
                self.write_stub(
                    directory,
                    "df",
                    f"if [[ $3 == / ]]; then echo {system}; else echo {lab}; fi",
                )
                result = self.run_shell(
                    f"source {shlex.quote(str(BOOTSTRAP))}; ROOT={shlex.quote(tmp)}/lab; require_new_storage",
                    env={"PATH": f"{directory}:{os.environ['PATH']}"},
                )
                self.assertEqual(result.returncode == 0, allowed, result.stderr)
                self.assertFalse((directory / "lab").exists())

    def test_directory_install_refuses_existing_directory_and_dangling_link(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            self.write_stub(
                directory, "stat", "if [[ $2 == %u ]]; then echo 0; else echo 755; fi"
            )
            (directory / "old").mkdir()
            (directory / "link").symlink_to(directory / "absent")
            for name in ("old", "link"):
                result = self.run_shell(
                    f"source {shlex.quote(str(BOOTSTRAP))}; ROOT={shlex.quote(tmp)}/{name}; require_new_storage",
                    env={"PATH": f"{directory}:{os.environ['PATH']}"},
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("already exists", result.stderr)

    def test_protected_change_blocks_directory_install_before_sudo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            calls = self.fake_preflight_environment(
                directory, apt_output="Inst openvswitch-switch (3.7)"
            )
            self.write_stub(
                directory, "sudo", f"touch {shlex.quote(tmp)}/sudo-called; exit 91"
            )
            result = self.run_shell(
                f"source {shlex.quote(str(BOOTSTRAP))}; check_host() {{ :; }}; "
                f"main --bootstrap --approve-install --report-dir {shlex.quote(tmp)}/reports",
                env={"PATH": f"{directory}:{os.environ['PATH']}"},
            )
            self.assertIn("protected SSH/network/OVS", result.stderr)
            self.assertTrue(calls.is_file())
            self.assertFalse((directory / "sudo-called").exists())

    def test_simulation_cannot_turn_into_installation(self) -> None:
        result = self.run_shell(
            f"bash {shlex.quote(str(BOOTSTRAP))} --apt-simulate --bootstrap --approve-install"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("select exactly one mode", result.stderr)

    def test_generated_environment_has_no_empty_library_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_shell(
                f"source {shlex.quote(str(BOOTSTRAP))}; TOOLCHAIN_ROOT={shlex.quote(tmp)}; "
                'unset LD_LIBRARY_PATH; write_environment_file; source "$TOOLCHAIN_ROOT/env.sh"; '
                '[[ $LD_LIBRARY_PATH == "$PREFIX/lib:$PREFIX/lib64" ]]'
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_dell_simulation_rejects_unmounted_and_wrong_filesystems_before_apt(self) -> None:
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

    def test_dell_simulation_rejects_low_capacity_before_apt_and_accepts_thresholds(self) -> None:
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
        self,
        fake_bin: Path,
        *,
        apt_output: str = "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.",
        apt_exit: int = 0,
        installed_version: str = "1.0",
        candidate_version: str = "1.1",
    ) -> Path:
        calls = fake_bin / "calls.log"
        self.write_stub(
            fake_bin,
            "apt-get",
            f"printf '%s\\n' \"$*\" >> {shlex.quote(str(calls))}\n"
            "case \"$*\" in\n"
            "  *'install --no-install-recommends libevent-dev') printf '%s\\n' 'Inst libsystemd-dev (1.0)' 'Inst libsystemd0 [1.0] (1.1)' ;;\n"
            f"  *) printf '%s\\n' {shlex.quote(apt_output)} ;;\n"
            "esac\n"
            f"exit {apt_exit}",
        )
        self.write_stub(
            fake_bin,
            "dpkg-query",
            f"printf '%s\\tinstalled\\t{installed_version}\\tamd64\\n' \"${{@: -1}}\"",
        )
        self.write_stub(
            fake_bin,
            "apt-cache",
            "case \"$1\" in\n"
            f"  policy) printf '  Installed: {installed_version}\\n  Candidate: {candidate_version}\\n' ;;\n"
            "  depends) if [ \"$2\" = libevent-dev ]; then printf '  Depends: libsystemd-dev\\n'; elif [ \"$2\" = systemd ]; then printf '  PreDepends: libsystemd0 (>= 1.0)\\n'; else printf '  Depends: libc6\\n'; fi ;;\n"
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
            f"main --apt-investigate-systemd --dell-mount --report-dir {shlex.quote(str(report))} {quoted_arguments}"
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

        invalid_constraint = self.run_shell(
            f"source {shlex.quote(str(BOOTSTRAP))}; "
            "main --apt-investigate-systemd --report-dir /tmp/report "
            "--constraint-profile core-systemd"
        )
        self.assertNotEqual(invalid_constraint.returncode, 0)
        self.assertIn("requires --candidate revised-source-compatible", invalid_constraint.stderr)

        invalid_probe_constraint = self.run_shell(
            f"source {shlex.quote(str(BOOTSTRAP))}; "
            "main --apt-investigate-systemd --report-dir /tmp/report "
            "--candidate revised-source-compatible --probe-package libevent-dev "
            "--constraint-profile core-systemd"
        )
        self.assertNotEqual(invalid_probe_constraint.returncode, 0)
        self.assertIn("mutually exclusive", invalid_probe_constraint.stderr)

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

    def test_revised_source_compatible_candidate_retains_full_g1a_dependency_roles(self) -> None:
        investigator = load_investigator()
        packages, options, classification = investigator.CANDIDATES["revised-source-compatible"]
        self.assertEqual(packages, investigator.BASELINE)
        self.assertIn("libboost-dev", packages)
        self.assertNotIn("libboost-system-dev", packages)
        self.assertNotIn("libboost-system1.90-dev", packages)
        for package in (
            "libboost-filesystem-dev",
            "libboost-iostreams-dev",
            "libboost-program-options-dev",
            "libboost-thread-dev",
            "libpcap-dev",
            "libgrpc++-dev",
            "libprotobuf-dev",
            "libthrift-dev",
            "mininet",
            "tcpdump",
        ):
            self.assertIn(package, packages)
        self.assertEqual(options, ())
        self.assertIn("reviewed-bootstrap-semantics", classification)
        candidate = {
            "simulation": {"returncode": 0},
            "unavailable_packages": [],
            "unresolved_capabilities": [],
            "deltas": investigator.parse_simulation("0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded."),
            "classification": classification,
        }
        verdict, reasons = investigator.candidate_verdict(candidate)
        self.assertEqual(verdict, "NO-GO")
        self.assertIn("source compatibility requires isolated PI/BMv2/P4C build evidence", reasons)

    def test_boost_virtual_capability_resolves_through_libboost_dev(self) -> None:
        investigator = load_investigator()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            metadata = {}
            for package, policy, show, depends in (
                ("libboost-dev", "  Candidate: 1.90.0\n", "Provides: libboost-system-dev\n", "  Depends: libboost1.90-dev\n"),
                ("libboost1.90-dev", "  Candidate: 1.90.0\n", "", ""),
                ("libboost-system-dev", "  Candidate: (none)\n", "", ""),
            ):
                directory = root / package
                directory.mkdir()
                for name, value in (("policy", policy), ("show", show), ("depends", depends)):
                    path = directory / f"{name}.txt"
                    path.write_text(value, encoding="utf-8")
                installed = directory / "installed.txt"
                installed.write_text(f"{package}\tnot-installed\t\tamd64\n", encoding="utf-8")
                metadata[package] = {
                    name: {"output": str(directory / f"{name}.txt")}
                    for name in ("policy", "show", "depends", "installed")
                }
            resolution = investigator.capability_resolution(metadata, "boost-system-development")
        self.assertTrue(resolution["satisfied"])
        self.assertEqual(resolution["state"], "provided-by-concrete-package")
        self.assertEqual(resolution["virtual_package"], "libboost-system-dev")
        self.assertEqual(resolution["provider"], "libboost-dev")
        self.assertEqual(resolution["provider_dependency"], "libboost1.90-dev")

    def test_investigator_probes_versioned_pcap_implementation_read_only(self) -> None:
        investigator = load_investigator()
        self.assertIn("libpcap0.8-dev", investigator.METADATA_ONLY)
        self.assertIn("libpcap0.8-dev", investigator.main.__code__.co_consts)
        source = INVESTIGATOR.read_text(encoding="utf-8")
        self.assertIn('"libpcap0.8-dev"', source)
        self.assertIn('"libpcap-dev"', source)

    def test_canonical_apt_package_sets_match(self) -> None:
        investigator = load_investigator()
        shell = BOOTSTRAP.read_text(encoding="utf-8")
        lock = LOCK.read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        setup = readme.split("## 1. Chuẩn bị môi trường", 1)[1].split("## 2. ", 1)[0]
        packages = tuple(shell.split("APT_PACKAGES=(", 1)[1].split(")", 1)[0].split())
        self.assertEqual(packages, investigator.BASELINE)
        self.assertNotIn("apt-get install", setup)
        self.assertNotIn("libboost-dev", setup)
        for pin in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
            if "==" in pin and not pin.startswith("#"):
                self.assertIn(f"`{pin}`", setup)
        for package in investigator.BASELINE:
            self.assertRegex(shell, rf"(?:^|\s){package}(?:\s|$)")
            self.assertIn(f"    - {package}", lock)
        self.assertNotIn("libboost-system-dev", investigator.BASELINE)
        self.assertNotIn("libboost-system-dev", shell)
        self.assertNotIn("    - libboost-system-dev", lock)

    def test_version_transitions_preserve_observed_actions(self) -> None:
        investigator = load_investigator()
        transitions = investigator.parse_simulation(
            "\n".join(
                (
                    "Inst installed-package [1.0] (1.1 Ubuntu:26.04/resolute [amd64])",
                    "Inst new-package (2.0 Ubuntu:26.04/resolute [amd64])",
                    "Remv removed-package [3.0]",
                )
            )
        )["version_transitions"]
        self.assertEqual(
            transitions,
            [
                {"package": "new-package", "from": None, "to": "2.0", "action": "install"},
                {"package": "installed-package", "from": "1.0", "to": "1.1", "action": "upgrade"},
                {"package": "removed-package", "from": "3.0", "to": None, "action": "remove"},
            ],
        )

    def test_declared_dependency_edges_keep_versioned_metadata_separate(self) -> None:
        investigator = load_investigator()
        with tempfile.TemporaryDirectory() as temporary:
            depends = Path(temporary) / "depends.txt"
            depends.write_text(
                "  PreDepends: libsystemd0 (>= 257.1)\n  Depends: libudev1 (= 257.1)\n",
                encoding="utf-8",
            )
            metadata = {"systemd": {"depends": {"output": str(depends)}}}
            edges = investigator.declared_dependency_edges(metadata, "systemd")
        self.assertEqual(
            edges,
            [
                {"from": "systemd", "relation": "PreDepends", "to": "libsystemd0", "constraint": ">= 257.1"},
                {"from": "systemd", "relation": "Depends", "to": "libudev1", "constraint": "= 257.1"},
            ],
        )
        self.assertIn("not solver causality", investigator.declared_dependency_edges.__doc__.lower())

    def test_protected_constraints_use_exact_installed_versions(self) -> None:
        investigator = load_investigator()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            metadata = {}
            for package, status, installed in (("systemd", "installed", "257.1"), ("systemd-sysv", "installed", "257.1"), ("systemd-networkd", "not-installed", "")):
                directory = root / package
                directory.mkdir()
                (directory / "installed.txt").write_text(
                    "\t".join((package, status, installed, "amd64")) + "\n", encoding="utf-8"
                )
                (directory / "policy.txt").write_text("  Candidate: 257.2\\n", encoding="utf-8")
                metadata[package] = {
                    "installed": {"output": str(directory / "installed.txt")},
                    "policy": {"output": str(directory / "policy.txt")},
                }
            constraints = investigator.protected_constraints(metadata, investigator.CORE_SYSTEMD_CONSTRAINTS)
        self.assertEqual(
            [constraint["requested"] for constraint in constraints],
            ["systemd=257.1", "systemd-sysv=257.1", None],
        )
        self.assertEqual(constraints[-1]["available"], False)
        self.assertEqual(investigator.CONSTRAINT_PROFILES["all-protected"], tuple(sorted(investigator.PROTECTED)))

    def test_constrained_diagnostic_preserves_evidence_and_checksums(self) -> None:
        apt_output = "\n".join(
            (
                "Inst systemd [1.0] (1.1 Ubuntu:26.04/resolute [amd64])",
                "1 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.",
            )
        )
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            fake_bin = temporary_path / "bin"
            fake_bin.mkdir()
            self.fake_preflight_environment(fake_bin)
            calls = self.fake_investigation_environment(fake_bin, apt_output=apt_output)
            report = temporary_path / "report"
            result = self.run_shell(
                self.investigation_shell(
                    report,
                    "--candidate",
                    "revised-source-compatible",
                    "--constraint-profile",
                    "core-systemd",
                ),
                env={"PATH": f"{fake_bin}:{os.environ['PATH']}"},
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            document = json.loads((report / "investigation.json").read_text(encoding="utf-8"))
            self.assertEqual(document["schema_version"], 4)
            self.assertIn("declared_dependency_edges", document)
            self.assertEqual(document["isolated_libpcap_design"]["status"], "design-only-not-built")
            diagnostic = document["constraint_diagnostics"][0]
            self.assertEqual(diagnostic["finding"], "protected-change-persists-under-constraint")
            self.assertEqual(
                [constraint["requested"] for constraint in diagnostic["constraints"]],
                ["systemd=1.0", "systemd-sysv=1.0", "systemd-networkd=1.0"],
            )
            self.assertIn("systemd=1.0", calls.read_text(encoding="utf-8"))
            self.assertTrue((report / "constraints" / "core-systemd" / "apt-simulate.raw.txt").is_file())
            checksums = (report / "checksums.sha256").read_text(encoding="utf-8").splitlines()
            recorded = {line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in checksums}
            self.assertIn("investigation.json", recorded)
            for relative, digest in recorded.items():
                self.assertEqual(digest, hashlib.sha256((report / relative).read_bytes()).hexdigest())

    def test_constraint_failures_are_no_go_incompatibility_evidence(self) -> None:
        investigator = load_investigator()
        candidate = {
            "simulation": {"returncode": 100},
            "unavailable_packages": [],
            "unresolved_capabilities": [],
            "unavailable_installed_constraints": [],
            "deltas": investigator.parse_simulation("E: Broken packages"),
            "classification": "diagnostic-only-protected-version-constraint",
        }
        self.assertEqual(investigator.diagnostic_classification(candidate), "protected-version-incompatibility")
        verdict, reasons = investigator.candidate_verdict(candidate)
        self.assertEqual(verdict, "NO-GO")
        self.assertIn("APT simulation failed", reasons)

    def test_unavailable_installed_constraint_is_no_go_without_solver_request(self) -> None:
        investigator = load_investigator()
        candidate = {
            "simulation": {"returncode": 0},
            "unavailable_packages": [],
            "unresolved_capabilities": [],
            "unavailable_installed_constraints": ["systemd-networkd"],
            "deltas": investigator.parse_simulation("0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded."),
            "classification": "diagnostic-only-protected-version-constraint",
        }
        self.assertEqual(investigator.diagnostic_classification(candidate), "installed-version-unavailable")
        verdict, reasons = investigator.candidate_verdict(candidate)
        self.assertEqual(verdict, "NO-GO")
        self.assertIn("installed protected version unavailable to solver", reasons)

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

    def test_bmv2_configure_receives_isolated_pi_prefix_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            log_root = temporary_path / "logs"
            bmv2 = temporary_path / "behavioral-model"
            prefix = temporary_path / "prefix"
            environment = temporary_path / "venv"
            recorded = temporary_path / "configure-environment.txt"
            (prefix / "include" / "PI" / "target").mkdir(parents=True)
            for header in ("pi.h", "p4info.h"):
                (prefix / "include" / "PI" / header).write_text("/* PI */\n", encoding="utf-8")
            (prefix / "include" / "PI" / "target" / "pi_imp.h").write_text("/* PI */\n", encoding="utf-8")
            (prefix / "lib64").mkdir()
            for library in ("pi", "pifeproto", "pigrpcserver", "pip4info"):
                (prefix / "lib64" / f"lib{library}.a").write_text("", encoding="utf-8")
            bmv2.mkdir()
            (bmv2 / "autogen.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            (bmv2 / "autogen.sh").chmod(0o755)
            (bmv2 / "configure").write_text(
                "#!/usr/bin/env bash\n"
                f"printf 'CPPFLAGS=%s\\nLDFLAGS=%s\\nPKG_CONFIG_PATH=%s\\nARGS=%s\\n' \"$CPPFLAGS\" \"$LDFLAGS\" \"$PKG_CONFIG_PATH\" \"$*\" > {shlex.quote(str(recorded))}\n"
                "exit 12\n",
                encoding="utf-8",
            )
            (bmv2 / "configure").chmod(0o755)
            result = self.run_shell(
                f"source {shlex.quote(str(BOOTSTRAP))}; "
                f"SRC_ROOT={shlex.quote(str(temporary_path))}; LOG_ROOT={shlex.quote(str(log_root))}; "
                f"PREFIX={shlex.quote(str(prefix))}; VENV={shlex.quote(str(environment))}; "
                "mkdir -p \"$LOG_ROOT\"; apply_bmv2_boost_compat_patch() { :; }; build_bmv2"
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue((log_root / "behavioral-model-build.log").is_file())
            observed = recorded.read_text(encoding="utf-8")
            self.assertIn(f"CPPFLAGS=-I{prefix}/include", observed)
            self.assertIn(f"LDFLAGS= -L{prefix}/lib64", observed)
            self.assertIn(f"{prefix}/lib/pkgconfig:{prefix}/lib64/pkgconfig", observed)
            self.assertIn(f"--prefix={prefix}", observed)
            self.assertIn("--with-pi", observed)
            self.assertIn("--with-thrift", observed)
            self.assertIn("--without-nanomsg", observed)
            self.assertIn(f"--with-python_prefix={environment}", observed)

    def test_bmv2_rejects_missing_isolated_pi_before_configure(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            log_root = temporary_path / "logs"
            bmv2 = temporary_path / "behavioral-model"
            bmv2.mkdir()
            configured = temporary_path / "configure-ran"
            (bmv2 / "autogen.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            (bmv2 / "autogen.sh").chmod(0o755)
            (bmv2 / "configure").write_text(
                f"#!/usr/bin/env bash\ntouch {shlex.quote(str(configured))}\n", encoding="utf-8"
            )
            (bmv2 / "configure").chmod(0o755)
            result = self.run_shell(
                f"source {shlex.quote(str(BOOTSTRAP))}; "
                f"SRC_ROOT={shlex.quote(str(temporary_path))}; LOG_ROOT={shlex.quote(str(log_root))}; "
                f"PREFIX={shlex.quote(str(temporary_path / 'prefix'))}; mkdir -p \"$LOG_ROOT\"; apply_bmv2_boost_compat_patch() {{ :; }}; build_bmv2"
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("PI header is absent from isolated prefix", result.stderr)
            self.assertFalse(configured.exists())

    def test_bmv2_and_p4c_failures_retain_stage_logs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            log_root = temporary_path / "logs"
            bmv2 = temporary_path / "behavioral-model"
            prefix = temporary_path / "prefix"
            (prefix / "include" / "PI" / "target").mkdir(parents=True)
            for header in ("pi.h", "p4info.h"):
                (prefix / "include" / "PI" / header).write_text("/* PI */\n", encoding="utf-8")
            (prefix / "include" / "PI" / "target" / "pi_imp.h").write_text("/* PI */\n", encoding="utf-8")
            (prefix / "lib").mkdir()
            for library in ("pi", "pifeproto", "pigrpcserver", "pip4info"):
                (prefix / "lib" / f"lib{library}.so").write_text("", encoding="utf-8")
            bmv2.mkdir()
            (bmv2 / "autogen.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            (bmv2 / "autogen.sh").chmod(0o755)
            (bmv2 / "configure").write_text("#!/usr/bin/env bash\nexit 12\n", encoding="utf-8")
            (bmv2 / "configure").chmod(0o755)
            result = self.run_shell(
                f"source {shlex.quote(str(BOOTSTRAP))}; "
                f"SRC_ROOT={shlex.quote(str(temporary_path))}; LOG_ROOT={shlex.quote(str(log_root))}; "
                f"PREFIX={shlex.quote(str(prefix))}; mkdir -p \"$LOG_ROOT\"; apply_bmv2_boost_compat_patch() {{ :; }}; build_bmv2"
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue((log_root / "behavioral-model-build.log").is_file())
            self.assertFalse((prefix / "bin" / "simple_switch_grpc").exists())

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
