#!/usr/bin/env bash
# Approval-gated, isolated P4 toolchain bootstrap. Do not use unreviewed
# upstream installer scripts: this script executes only the explicit commands
# below and installs every built component below /opt/p4-lab.
set -Eeuo pipefail
IFS=$'\n\t'

PROFILE=p4-2025-jun-01
ROOT=/opt/p4-lab
SRC_ROOT="$ROOT/src/$PROFILE"
BUILD_ROOT="$ROOT/build/$PROFILE"
TOOLCHAIN_ROOT="$ROOT/toolchains/$PROFILE"
PREFIX="$TOOLCHAIN_ROOT/prefix"
VENV="$TOOLCHAIN_ROOT/venv"
MANIFEST_DIR="$TOOLCHAIN_ROOT/manifest"
LOG_ROOT="$ROOT/logs/$PROFILE"
ARTIFACT_ROOT="$ROOT/artifacts"
TMP_ROOT="$ROOT/tmp/$PROFILE"
JOBS=1

TUTORIALS_URL=https://github.com/p4lang/tutorials.git
TUTORIALS_COMMIT=3387e5dc8d74595c04a050bf36b52a54de13b698
PI_URL=https://github.com/p4lang/PI.git
PI_COMMIT=d28b31e4fa05b51f93b9810f5a3ef4a57fbfb8a8
BMV2_URL=https://github.com/p4lang/behavioral-model.git
BMV2_COMMIT=c0ff3aba77a78ed08dfcb8634f0875fa172e18ab
P4C_URL=https://github.com/p4lang/p4c.git
P4C_COMMIT=45bbb002e86e5dafcbbb61499d122bb9982698c6
BMV2_BOOST_COMPAT_PATCH=patches/behavioral-model/0001-remove-libboost_system-linkage.patch
BMV2_BOOST_COMPAT_PATCH_SHA256=a8cd845ac77189c325261c4f6d1a3a360dd3111bae51f3ff4b454728e5223d74
BMV2_BOOST_COMPAT_BASE_COMMIT=c0ff3aba77a78ed08dfcb8634f0875fa172e18ab
PROJECT_ROOT=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)

APT_PACKAGES=(
  autoconf automake bison build-essential cmake flex git
  libboost-dev libboost-filesystem-dev libboost-graph-dev libboost-iostreams-dev
  libboost-program-options-dev libboost-regex-dev libboost-test-dev
  libboost-thread-dev libevent-dev libffi-dev libfl-dev
  libgc-dev libgmp-dev libgrpc++-dev libgrpc-dev libgtest-dev libpcap-dev
  libprotobuf-dev libreadline-dev libssl-dev libthrift-dev libtool libtool-bin
  mininet ninja-build pkg-config protobuf-compiler protobuf-compiler-grpc
  python3-dev python3-pip python3-venv tcpdump thrift-compiler valgrind
)
PROTECTED_PACKAGES=(
  openssh-server openssh-client network-manager netplan.io iproute2
  openvswitch-switch openvswitch-common ufw nftables iptables wpasupplicant
  systemd systemd-sysv systemd-networkd
)

usage() {
  cat <<'EOF'
Usage:
  tools/bootstrap_ubuntu_p4_toolchain.sh --apt-simulate [--report-dir DIR] [--dell-mount]
  tools/bootstrap_ubuntu_p4_toolchain.sh --check-host [--dell-mount]
  tools/bootstrap_ubuntu_p4_toolchain.sh --apt-investigate-systemd [--dell-mount] [--candidate NAME | --probe-package NAME] [--constraint-profile core-systemd|all-protected] --report-dir DIR
  tools/bootstrap_ubuntu_p4_toolchain.sh --repair-venv-system-site-packages
  tools/bootstrap_ubuntu_p4_toolchain.sh --bootstrap --approve-install [--report-dir DIR] [--dell-mount]

Default installation creates a new directory at /opt/p4-lab on the existing
filesystem. --check-host checks prerequisites without installing anything.
--dell-mount explicitly selects the original dedicated ext4 /dev/sda3 checks.
--apt-simulate writes reports in the checkout by default and needs no mount: it records apt-get -s output and rejects removals
or transactions that install/upgrade protected SSH/network/OVS packages.
--apt-investigate-systemd is read-only: it records installed/candidate package
metadata and runs only apt-get -s candidate/probe simulations. It never changes
APT sources, pins, package state, caches, or protected-package policy.
--repair-venv-system-site-packages changes only the selected venv's single
include-system-site-packages value from false to true. It never recreates the
venv, invokes pip, installs packages, or runs a build. A validated backup and
manifest record provide rollback instructions.
--bootstrap is intentionally refused unless --approve-install is present. It
runs the reviewed APT transaction and builds into /opt/p4-lab only.
EOF
}

MODE=
REPORT_DIR=
APPROVED=0
INVESTIGATION_CANDIDATE=
INVESTIGATION_PROBE=
INVESTIGATION_CONSTRAINT_PROFILE=

utc_now() { date -u +%Y%m%dT%H%M%SZ; }
log() { printf '[%s] %s\n' "$(utc_now)" "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

require_ubuntu_26() {
  [[ -r /etc/os-release ]] || die 'missing /etc/os-release'
  # shellcheck disable=SC1091
  . /etc/os-release
  [[ ${ID:-} == ubuntu && ${VERSION_ID:-} == 26.04 ]] || \
    die "requires experimental Ubuntu 26.04 target; found ${ID:-unknown} ${VERSION_ID:-unknown}"
}

require_p4_mount() {
  local target source fstype options
  target=$(findmnt -no TARGET /opt/p4-lab) || die '/opt/p4-lab is not a mount point'
  source=$(findmnt -no SOURCE /opt/p4-lab) || die 'cannot determine /opt/p4-lab backing device'
  fstype=$(findmnt -no FSTYPE /opt/p4-lab) || die 'cannot determine /opt/p4-lab filesystem type'
  options=$(findmnt -no OPTIONS /opt/p4-lab) || die 'cannot determine /opt/p4-lab mount options'
  [[ $target == /opt/p4-lab ]] || die "unexpected mount target: $target"
  [[ $source == /dev/sda3 ]] || die "expected /opt/p4-lab on /dev/sda3, found $source"
  [[ $fstype == ext4 ]] || die "expected ext4 /opt/p4-lab, found $fstype"
  [[ ,$options, == *,rw,* && ,$options, != *,noexec,* ]] || die '/opt/p4-lab is not mounted read-write'
}

require_python_314() {
  local version
  version=$(python3 -I -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
  [[ $version == 3.14 ]] || die "requires Python 3.14 for the pinned virtual-environment dependencies; found $version"
}

ROOT_AVAILABLE_GIB=
LAB_AVAILABLE_GIB=

require_capacity() {
  ROOT_AVAILABLE_GIB=$(df --output=avail -BG / | tail -n 1 | tr -dc '0-9')
  LAB_AVAILABLE_GIB=$(df --output=avail -BG /opt/p4-lab | tail -n 1 | tr -dc '0-9')
  [[ ${ROOT_AVAILABLE_GIB:-0} -ge 5 ]] || die "requires at least 5 GiB free on / for the reversible APT transaction; found ${ROOT_AVAILABLE_GIB:-0} GiB"
  [[ ${LAB_AVAILABLE_GIB:-0} -ge 30 ]] || die "requires at least 30 GiB free on /opt/p4-lab for sources, builds, prefix, venv, and logs; found ${LAB_AVAILABLE_GIB:-0} GiB"
}

# No path from the environment or command line is passed to privileged mkdir.
# Check the parent before APT and again before claiming a brand-new directory.
require_new_storage() {
  local stage=${1:-before} parent=${ROOT%/*} options root_device lab_device root_bytes lab_bytes gib=1073741824
  [[ -d $parent && ! -L $parent ]] || die "expected a real directory: $parent"
  [[ $(stat -c %u "$parent") == 0 ]] || die "expected root-owned parent: $parent"
  local permissions
  permissions=$(stat -c %a "$parent")
  (( (8#$permissions & 0022) == 0 )) || die "unsafe group or world writable parent: $parent"
  [[ ! -e $ROOT && ! -L $ROOT ]] || die "$ROOT already exists; use the existing verified profile or review the previous install"
  options=$(findmnt -no OPTIONS -T "$parent") || die "cannot inspect $parent"
  [[ ,$options, == *,rw,* && ,$options, != *,noexec,* ]] || die "$parent must be writable and allow execution"
  root_device=$(stat -c %d /)
  lab_device=$(stat -c %d "$parent")
  root_bytes=$(df --output=avail -B1 / | tail -n 1)
  lab_bytes=$(df --output=avail -B1 "$parent" | tail -n 1)
  [[ $root_bytes =~ ^[[:space:]]*[0-9]+$ && $lab_bytes =~ ^[[:space:]]*[0-9]+$ ]] || die 'cannot measure free bytes'
  ROOT_AVAILABLE_GIB=$((root_bytes / gib))
  LAB_AVAILABLE_GIB=$((lab_bytes / gib))
  if [[ $stage == after ]]; then
    (( LAB_AVAILABLE_GIB >= 30 )) || die "requires 30 GiB on $parent after APT"
  elif [[ $root_device == "$lab_device" ]]; then
    (( LAB_AVAILABLE_GIB >= 35 )) || die "requires 35 GiB free when / and $parent share a filesystem"
  else
    (( ROOT_AVAILABLE_GIB >= 5 && LAB_AVAILABLE_GIB >= 30 )) || die "requires 5 GiB on / and 30 GiB on $parent"
  fi
}

check_storage() {
  if (( DELL_MOUNT )); then
    require_p4_mount
    require_capacity
  else
    require_new_storage
  fi
}

check_host() {
  [[ $(id -u) != 0 ]] || die 'run as the designated non-root lab user; the script invokes sudo only for apt and owned directory creation'
  require_ubuntu_26
  check_storage
  local tool
  for tool in sudo git python3 ip ss curl ethtool ovs-vsctl ps ping; do
    command -v "$tool" >/dev/null || die "missing $tool; make it available on the lab host and rerun --check-host"
  done
  [[ $(command -v python3) == /usr/bin/python3 ]] || die 'start a fresh shell with /usr/bin/python3 first in PATH for Ubuntu Mininet'
  require_python_314
  [[ ! -e $TOOLCHAIN_ROOT && ! -L $TOOLCHAIN_ROOT ]] || die "toolchain already exists: $TOOLCHAIN_ROOT"
  log "Host checks PASS: root=$ROOT_AVAILABLE_GIB GiB, lab=$LAB_AVAILABLE_GIB GiB free"
}

write_environment_file() {
  cat > "$TOOLCHAIN_ROOT/env.sh" <<EOF
# Generated by bootstrap_ubuntu_p4_toolchain.sh. Source explicitly per shell.
export P4LAB_ROOT=$ROOT
export P4LAB_PREFIX=$PREFIX
export P4LAB_VENV=$VENV
export PYTHON=$VENV/bin/python
export P4C=$PREFIX/bin/p4c-bm2-ss
export PATH=$PREFIX/bin:$VENV/bin:"\${PATH}"
export PKG_CONFIG_PATH=$PREFIX/lib/pkgconfig:$PREFIX/lib64/pkgconfig"\${PKG_CONFIG_PATH:+:\$PKG_CONFIG_PATH}"
export LD_LIBRARY_PATH=$PREFIX/lib:$PREFIX/lib64"\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH}"
export CMAKE_PREFIX_PATH=$PREFIX"\${CMAKE_PREFIX_PATH:+:\$CMAKE_PREFIX_PATH}"
# Deliberately unset: Python -I ignores PYTHONPATH. Pinned Python/P4Runtime
# modules remain venv-owned; Ubuntu's Mininet is visible only through the
# documented include-system-site-packages compatibility exception.
unset PYTHONPATH
EOF
  chmod 0640 "$TOOLCHAIN_ROOT/env.sh"
}

repair_venv_system_site_packages() {
  local requested_action=${1:-}
  local expected_venv cfg value count key_count backup temporary action
  expected_venv="$ROOT/toolchains/$PROFILE/venv"
  [[ $VENV == "$expected_venv" ]] || die "refusing to repair an unselected venv: $VENV"
  cfg="$VENV/pyvenv.cfg"
  [[ -f $cfg && ! -L $cfg ]] || die "selected venv configuration is missing or unsafe: $cfg"
  # Python venvs conventionally make bin/python a symlink to bin/python3; only
  # require that the selected venv entrypoint is executable.  The exact VENV
  # path and non-symlinked configuration file above remain authoritative.
  [[ -x $VENV/bin/python ]] || die "selected venv interpreter is missing or unsafe: $VENV/bin/python"
  key_count=$(grep -Ec '^[[:space:]]*include-system-site-packages[[:space:]]*=' "$cfg" || true)
  count=$(grep -Ec '^[[:space:]]*include-system-site-packages[[:space:]]*=[[:space:]]*(true|false)[[:space:]]*$' "$cfg" || true)
  [[ $key_count == 1 && $count == 1 ]] || die "selected venv configuration must contain exactly one well-formed include-system-site-packages setting"
  value=$(grep -E '^[[:space:]]*include-system-site-packages[[:space:]]*=[[:space:]]*(true|false)[[:space:]]*$' "$cfg" | sed -E 's/^[[:space:]]*include-system-site-packages[[:space:]]*=[[:space:]]*(true|false)[[:space:]]*$/\1/')
  case "$value" in
    true) action=${requested_action:-already-true} ;;
    false)
      backup="$cfg.before-system-site-packages-$(utc_now)"
      cp --preserve=mode "$cfg" "$backup"
      temporary=$(mktemp "$VENV/.pyvenv.cfg.XXXXXX")
      awk '{ if ($0 ~ /^[[:space:]]*include-system-site-packages[[:space:]]*=[[:space:]]*false[[:space:]]*$/) print "include-system-site-packages = true"; else print }' "$cfg" > "$temporary"
      chmod --reference="$cfg" "$temporary"
      mv -f "$temporary" "$cfg"
      action=repair-false-to-true
      ;;
    *) die "selected venv configuration has an unsupported include-system-site-packages value" ;;
  esac
  mkdir -p "$MANIFEST_DIR"
  {
    printf 'venv=%s\n' "$VENV"
    printf 'action=%s\n' "$action"
    printf 'previous_value=%s\n' "$value"
    printf 'current_value=true\n'
    printf 'python_isolated_version=%s\n' "$("$VENV/bin/python" -I --version 2>&1)"
    printf 'recorded_at=%s\n' "$(utc_now)"
    printf 'rollback=restore the validated backup %s only if compatibility verification fails\n' "${backup:-not-created-already-true}"
  } > "$MANIFEST_DIR/venv-system-site-packages.txt"
  log "venv system-site-packages compatibility exception recorded: $action"
}

write_provenance() {
  local output="$MANIFEST_DIR/provenance.json"
  python3 - "$output" <<'PY'
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

out = Path(sys.argv[1])
commands = {
    "python3": ["python3", "--version"],
    "gcc": ["gcc", "--version"],
    "g++": ["g++", "--version"],
    "cmake": ["cmake", "--version"],
    "protoc": ["protoc", "--version"],
    "grpc_cpp_plugin": ["grpc_cpp_plugin", "--version"],
}
versions = {}
for name, command in commands.items():
    proc = subprocess.run(command, capture_output=True, text=True, check=False)
    versions[name] = {
        "returncode": proc.returncode,
        "output": (proc.stdout or proc.stderr).splitlines()[:1],
    }
out.write_text(json.dumps({
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "platform": platform.platform(),
    "python": sys.version,
    "commands": versions,
}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
PY
}

clone_pinned() {
  local name=$1 url=$2 commit=$3 submodules=${4:-0}
  local destination="$SRC_ROOT/$name"
  [[ ! -e $destination ]] || die "refusing to reuse existing source directory: $destination"
  log "Cloning $name at immutable commit $commit"
  git clone --no-checkout "$url" "$destination" 2>&1 | tee "$LOG_ROOT/${name}-clone.log"
  git -C "$destination" fetch --depth=1 origin "$commit" 2>&1 | tee -a "$LOG_ROOT/${name}-clone.log"
  git -C "$destination" checkout --detach "$commit" 2>&1 | tee -a "$LOG_ROOT/${name}-clone.log"
  [[ $(git -C "$destination" rev-parse HEAD) == "$commit" ]] || die "$name commit verification failed"
  if [[ $submodules == 1 ]]; then
    git -C "$destination" submodule update --init --recursive 2>&1 | tee "$LOG_ROOT/${name}-submodules.log"
  fi
  git -C "$destination" status --short > "$MANIFEST_DIR/${name}-status.txt"
  [[ ! -s $MANIFEST_DIR/${name}-status.txt ]] || die "$name checkout is not clean"
  git -C "$destination" submodule status --recursive > "$MANIFEST_DIR/${name}-submodules.txt"
  printf '%s\n' "$commit" > "$MANIFEST_DIR/${name}-commit.txt"
}

install_p4runtime_lib() {
  local source="$SRC_ROOT/tutorials/utils/p4runtime_lib"
  [[ -d $source ]] || die "p4runtime_lib absent from pinned tutorials checkout: $source"
  local site_packages
  site_packages=$("$VENV/bin/python" -I -c 'import site; print(site.getsitepackages()[0])')
  install -d -m 0750 "$site_packages/p4runtime_lib"
  cp -a "$source/." "$site_packages/p4runtime_lib/"
  printf '%s\n' "$TUTORIALS_COMMIT" > "$site_packages/p4runtime_lib/.p4-lab-source-commit"
}

pip_install_pinned() {
  "$VENV/bin/python" -m pip install --upgrade pip setuptools wheel 2>&1 | tee "$LOG_ROOT/pip-bootstrap.log"
  "$VENV/bin/python" -m pip install --require-virtualenv --no-input --ignore-installed \
    -r "$PROJECT_ROOT/requirements-p4-toolchain.txt" 2>&1 | tee "$LOG_ROOT/pip-install.log"
  "$VENV/bin/python" -m pip freeze --all | sort > "$MANIFEST_DIR/pip-freeze.txt"
}

build_pi() {
  local source="$SRC_ROOT/PI"
  log 'Building PI with P4Runtime protobuf generation'
  (
    cd "$source"
    ./autogen.sh
    ./configure --prefix="$PREFIX" --with-proto --without-internal-rpc \
      --without-cli --without-bmv2 --with-python_prefix="$VENV"
    make -j"$JOBS"
    make install
  ) 2>&1 | tee "$LOG_ROOT/PI-build.log"
}

isolated_prefix_flags() {
  printf '%s\n' "-I$PREFIX/include"
}

isolated_prefix_library_flags() {
  local directory
  for directory in "$PREFIX/lib" "$PREFIX/lib64"; do
    [[ -d $directory ]] && printf ' -L%s' "$directory"
  done
}

has_isolated_pi_library() {
  local name=$1 directory
  for directory in "$PREFIX/lib" "$PREFIX/lib64"; do
    [[ -e $directory/lib${name}.so || -e $directory/lib${name}.a ]] && return 0
  done
  return 1
}

require_isolated_pi_installation() {
  local header library
  for header in PI/pi.h PI/target/pi_imp.h PI/p4info.h; do
    [[ -r $PREFIX/include/$header ]] || \
      die "PI header is absent from isolated prefix: $PREFIX/include/$header"
  done
  for library in pi pifeproto pigrpcserver pip4info; do
    has_isolated_pi_library "$library" || \
      die "PI library is absent from isolated prefix: lib${library}.so or lib${library}.a"
  done
}

apply_bmv2_boost_compat_patch() {
  local source=$1 patch="$PROJECT_ROOT/$BMV2_BOOST_COMPAT_PATCH"
  local patch_log="$LOG_ROOT/behavioral-model-boost-compat.log"
  local patch_manifest="$MANIFEST_DIR/behavioral-model-boost-compat.txt"
  [[ $BMV2_BOOST_COMPAT_BASE_COMMIT == "$BMV2_COMMIT" ]] || \
    die "BMv2 compatibility patch metadata must target pinned commit $BMV2_COMMIT"
  [[ $(git -C "$source" rev-parse HEAD) == "$BMV2_BOOST_COMPAT_BASE_COMMIT" ]] || \
    die "BMv2 compatibility patch requires pinned commit $BMV2_BOOST_COMPAT_BASE_COMMIT"
  [[ -f $patch ]] || die "BMv2 compatibility patch is absent: $patch"
  [[ $(sha256sum "$patch" | cut -d' ' -f1) == "$BMV2_BOOST_COMPAT_PATCH_SHA256" ]] || \
    die "BMv2 compatibility patch checksum mismatch: $patch"
  mkdir -p "$MANIFEST_DIR"
  {
    printf 'base_commit=%s\n' "$BMV2_BOOST_COMPAT_BASE_COMMIT"
    printf 'patch=%s\n' "$BMV2_BOOST_COMPAT_PATCH"
    printf 'scope=eight Autotools libboost_system linker declarations\n'
    printf 'sha256=%s\n' "$BMV2_BOOST_COMPAT_PATCH_SHA256"
    git -C "$source" apply --check "$patch"
    git -C "$source" apply "$patch"
    git -C "$source" diff --check
    git -C "$source" diff --stat
    git -C "$source" diff --name-only
  } 2>&1 | tee "$patch_log" | tee "$patch_manifest"
}

build_bmv2() {
  local source="$SRC_ROOT/behavioral-model"
  require_isolated_pi_installation
  apply_bmv2_boost_compat_patch "$source"
  log 'Building BMv2 and simple_switch_grpc against isolated PI'
  (
    cd "$source"
    ./autogen.sh
    CPPFLAGS="$(isolated_prefix_flags)${CPPFLAGS:+ $CPPFLAGS}" \
    LDFLAGS="$(isolated_prefix_library_flags)${LDFLAGS:+ $LDFLAGS}" \
    PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig:$PREFIX/lib64/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}" \
      ./configure --prefix="$PREFIX" --with-pi --with-thrift --without-nanomsg \
        --with-python_prefix="$VENV"
    make -j"$JOBS"
    make install
  ) 2>&1 | tee "$LOG_ROOT/behavioral-model-build.log"
  [[ -x $PREFIX/bin/simple_switch_grpc ]] || die 'BMv2 completed without simple_switch_grpc in isolated prefix'
}

build_p4c() {
  local source="$SRC_ROOT/p4c" build="$BUILD_ROOT/p4c"
  log 'Building P4C with the BMv2 backend only'
  cmake -S "$source" -B "$build" -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX" \
    -DENABLE_BMV2=ON -DENABLE_EBPF=OFF -DENABLE_DPDK=OFF \
    -DENABLE_GTESTS=OFF -DENABLE_TEST_TOOLS=OFF \
    2>&1 | tee "$LOG_ROOT/p4c-configure.log"
  cmake --build "$build" --parallel "$JOBS" 2>&1 | tee "$LOG_ROOT/p4c-build.log"
  cmake --install "$build" 2>&1 | tee "$LOG_ROOT/p4c-install.log"
  [[ -x $PREFIX/bin/p4c-bm2-ss ]] || die 'P4C completed without p4c-bm2-ss in isolated prefix'
}

component_gate() {
  local name=$1 command=$2
  if bash -c "$command"; then
    printf 'PASS %s\n' "$name" | tee -a "$MANIFEST_DIR/component-gates.txt"
  else
    printf 'FAIL %s\n' "$name" | tee -a "$MANIFEST_DIR/component-gates.txt" >&2
    exit 1
  fi
}

verify_components() {
  : > "$MANIFEST_DIR/component-gates.txt"
  component_gate PI-bindings "env -u PYTHONPATH LD_LIBRARY_PATH=$PREFIX/lib:$PREFIX/lib64 $VENV/bin/python -I -c 'from p4.config.v1 import p4info_pb2; print(p4info_pb2.__file__)'"
  component_gate p4runtime-lib "env -u PYTHONPATH LD_LIBRARY_PATH=$PREFIX/lib:$PREFIX/lib64 $VENV/bin/python -I -c 'import p4runtime_lib; from pathlib import Path; origin=Path(p4runtime_lib.__file__).resolve(); assert str(origin).startswith(str(Path(\"$VENV\").resolve())); print(origin)'"
  component_gate python-packages "env -u PYTHONPATH LD_LIBRARY_PATH=$PREFIX/lib:$PREFIX/lib64 $VENV/bin/python -I -c 'import grpc, google.protobuf, scapy, yaml; print(grpc.__version__, google.protobuf.__version__, scapy.VERSION, yaml.__version__)'"
  component_gate simple-switch-grpc "$PREFIX/bin/simple_switch_grpc --help"
  component_gate p4c-bm2-ss "$PREFIX/bin/p4c-bm2-ss --version"
}

write_apt_summary() {
  local raw=$1 summary=$2 apt_status=$3 additions=$4 upgrades=$5 removals=$6 protected=$7
  {
    printf 'schema_version=1\n'
    printf 'generated_at=%s\n' "$(date -u --iso-8601=seconds)"
    printf 'simulation_command_status=%s\n' "$apt_status"
    printf 'root_available_before_gib=%s\n' "${ROOT_AVAILABLE_GIB:-unknown}"
    printf 'p4_lab_available_before_gib=%s\n' "${LAB_AVAILABLE_GIB:-unknown}"
    printf 'command=apt-get -s install'
    printf ' %q' "${APT_PACKAGES[@]}"
    printf '\n\nadditions:\n'
    [[ -s $additions ]] && cat "$additions" || printf '(none)\n'
    printf '\nupgrades:\n'
    [[ -s $upgrades ]] && cat "$upgrades" || printf '(none)\n'
    printf '\nremovals:\n'
    [[ -s $removals ]] && cat "$removals" || printf '(none)\n'
    printf '\nprotected_package_changes:\n'
    [[ -s $protected ]] && cat "$protected" || printf '(none)\n'
    printf '\nprotected_transaction=%s\n' "$([[ -s $protected ]] && printf rejected || printf pass)"
    printf 'removal_transaction=%s\n' "$([[ -s $removals ]] && printf rejected || printf pass)"
    printf '\napt_totals:\n'
    grep -Ei '(upgraded,|newly installed|to remove|Need to get|After this operation)' "$raw" || printf '(not reported by apt)\n'
    printf '\napt_estimated_root_filesystem_package_delta:\n'
    grep -Ei 'After this operation' "$raw" || printf '(not reported by apt; this is an APT installed-size estimate, not a measured root-only allocation)\n'
  } > "$summary"
}

simulate_apt() {
  local report=$1
  local raw="$report/apt-simulate.raw.txt" summary="$report/apt-simulate-summary.txt"
  local additions="$report/apt-simulate.additions.txt" upgrades="$report/apt-simulate.upgrades.txt"
  local removals="$report/apt-simulate.removals.txt" protected="$report/apt-simulate.protected.txt"
  mkdir -p "$report"
  : > "$additions"
  : > "$upgrades"
  : > "$removals"
  : > "$protected"
  if ! LC_ALL=C apt-get -s install "${APT_PACKAGES[@]}" > "$raw" 2>&1; then
    write_apt_summary "$raw" "$summary" fail "$additions" "$upgrades" "$removals" "$protected"
    cat "$raw" >&2
    die "apt simulation itself failed; see $raw and $summary"
  fi
  grep -E '^Inst [^ ]+ \[[^]]+\]' "$raw" > "$upgrades" || true
  grep -E '^Inst ' "$raw" | grep -Ev '^Inst [^ ]+ \[[^]]+\]' > "$additions" || true
  grep -E '^Remv ' "$raw" > "$removals" || true
  local package
  for package in "${PROTECTED_PACKAGES[@]}"; do
    grep -E "^(Inst|Remv) ${package}([ :]|$)" "$raw" >> "$protected" || true
  done
  write_apt_summary "$raw" "$summary" pass "$additions" "$upgrades" "$removals" "$protected"
  if [[ -s $removals ]]; then
    die "APT simulation rejects package removals; see $raw and $summary"
  fi
  if [[ -s $protected ]]; then
    die "APT simulation touches protected SSH/network/OVS package(s); see $raw and $summary"
  fi
  log "APT simulation PASS: no removals or protected package changes. Report: $summary"
}

main() {
  MODE=
  local DELL_MOUNT=0 mode_count=0
  REPORT_DIR=
  APPROVED=0
  INVESTIGATION_CANDIDATE=
  INVESTIGATION_PROBE=
  INVESTIGATION_CONSTRAINT_PROFILE=
  while (($#)); do
    case "$1" in
      --check-host|--apt-simulate|--apt-investigate-systemd|--repair-venv-system-site-packages|--bootstrap)
        (( ++mode_count == 1 )) || die 'select exactly one mode' ;;
    esac
    case "$1" in
      --dell-mount) DELL_MOUNT=1 ;;
      --check-host) MODE=check ;;
      --apt-simulate) MODE=simulate ;;
      --apt-investigate-systemd) MODE=investigate ;;
      --repair-venv-system-site-packages) MODE=repair-venv ;;
      --bootstrap) MODE=bootstrap ;;
      --approve-install) APPROVED=1 ;;
      --candidate) INVESTIGATION_CANDIDATE=${2:?missing candidate name}; shift ;;
      --probe-package) INVESTIGATION_PROBE=${2:?missing probe package}; shift ;;
      --constraint-profile) INVESTIGATION_CONSTRAINT_PROFILE=${2:?missing constraint profile}; shift ;;
      --report-dir) REPORT_DIR=${2:?missing report directory}; shift ;;
      -h|--help) usage; return 0 ;;
      *) printf 'Unknown argument: %s\n' "$1" >&2; usage >&2; return 64 ;;
    esac
    shift
  done
  [[ -n ${MODE:-} ]] || { usage >&2; return 64; }
  if [[ $MODE != investigate && ( -n ${INVESTIGATION_CANDIDATE:-} || -n ${INVESTIGATION_PROBE:-} || -n ${INVESTIGATION_CONSTRAINT_PROFILE:-} ) ]]; then
    die '--candidate, --probe-package, and --constraint-profile are valid only with --apt-investigate-systemd'
  fi

  case "$MODE" in
    check)
      [[ $APPROVED == 0 ]] || die '--approve-install is not valid with --check-host'
      check_host
      ;;
    simulate)
      [[ $APPROVED == 0 ]] || die '--approve-install is not valid with --apt-simulate'
      require_ubuntu_26
      if (( DELL_MOUNT )); then check_storage; fi
      REPORT_DIR=${REPORT_DIR:-"$PROJECT_ROOT/artifacts/apt-review"}
      simulate_apt "$REPORT_DIR"
      ;;
    repair-venv)
      [[ $APPROVED == 0 ]] || die '--approve-install is not valid with --repair-venv-system-site-packages'
      repair_venv_system_site_packages
      ;;
    investigate)
      [[ $APPROVED == 0 ]] || die '--approve-install is not valid with --apt-investigate-systemd'
      [[ -n ${REPORT_DIR:-} ]] || die '--apt-investigate-systemd requires --report-dir DIR'
      [[ -z ${INVESTIGATION_CANDIDATE:-} || -z ${INVESTIGATION_PROBE:-} ]] || die '--candidate and --probe-package are mutually exclusive'
      [[ -z ${INVESTIGATION_CONSTRAINT_PROFILE:-} || -z ${INVESTIGATION_PROBE:-} ]] || die '--constraint-profile and --probe-package are mutually exclusive'
      if [[ -n ${INVESTIGATION_CONSTRAINT_PROFILE:-} && ${INVESTIGATION_CANDIDATE:-} != revised-source-compatible ]]; then
        die '--constraint-profile requires --candidate revised-source-compatible'
      fi
      require_ubuntu_26
      check_storage
      local investigation=(python3 -I "$PROJECT_ROOT/tools/investigate_ubuntu_apt_dependencies.py" --report-dir "$REPORT_DIR" --root-available-gib "$ROOT_AVAILABLE_GIB" --p4-lab-available-gib "$LAB_AVAILABLE_GIB")
      [[ -z ${INVESTIGATION_CANDIDATE:-} ]] || investigation+=(--candidate "$INVESTIGATION_CANDIDATE")
      [[ -z ${INVESTIGATION_PROBE:-} ]] || investigation+=(--probe-package "$INVESTIGATION_PROBE")
      [[ -z ${INVESTIGATION_CONSTRAINT_PROFILE:-} ]] || investigation+=(--constraint-profile "$INVESTIGATION_CONSTRAINT_PROFILE")
      "${investigation[@]}"
      ;;
    bootstrap)
      [[ $APPROVED == 1 ]] || die 'refusing installation without --approve-install'
      check_host
      REPORT_DIR=${REPORT_DIR:-"$PROJECT_ROOT/artifacts/bootstrap-$(utc_now)"}
      simulate_apt "$REPORT_DIR"
      # Never refresh indexes between the protected-package check and install.
      sudo -v
      log 'Running approved APT installation after passed simulation'
      sudo apt-get --no-remove install -y "${APT_PACKAGES[@]}" 2>&1 | tee "$REPORT_DIR/apt-install.log"
      if (( DELL_MOUNT )); then
        require_p4_mount
      else
        # Avoid writing to a changed or unexpectedly occupied location.
        require_new_storage after
        # mkdir without -p fails closed if another process claimed this path.
        sudo mkdir -m 0755 "$ROOT"
      fi
      sudo install -d -o "$(id -un)" -g "$(id -gn)" -m 0750 \
        "$SRC_ROOT" "$BUILD_ROOT" "$TOOLCHAIN_ROOT" "$MANIFEST_DIR" "$LOG_ROOT" "$ARTIFACT_ROOT" "$TMP_ROOT"
      export TMPDIR="$TMP_ROOT"
      export TMP="$TMP_ROOT"
      export TEMP="$TMP_ROOT"
      export PATH="$PREFIX/bin:$VENV/bin:$PATH"
      export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig:$PREFIX/lib64/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
      export LD_LIBRARY_PATH="$PREFIX/lib:$PREFIX/lib64${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
      export CMAKE_PREFIX_PATH="$PREFIX${CMAKE_PREFIX_PATH:+:$CMAKE_PREFIX_PATH}"
      unset PYTHONPATH
      write_provenance
      python3 -m venv --system-site-packages "$VENV"
      repair_venv_system_site_packages created-configured
      pip_install_pinned
      clone_pinned tutorials "$TUTORIALS_URL" "$TUTORIALS_COMMIT" 0
      clone_pinned PI "$PI_URL" "$PI_COMMIT" 1
      clone_pinned behavioral-model "$BMV2_URL" "$BMV2_COMMIT" 1
      clone_pinned p4c "$P4C_URL" "$P4C_COMMIT" 1
      install_p4runtime_lib
      # Build order is mandatory. Each function exits immediately on incompatibility.
      build_pi
      build_bmv2
      build_p4c
      verify_components
      "$VENV/bin/python" -I "$PROJECT_ROOT/tools/verify_p4_toolchain.py" \
        --root "$ROOT" --output "$MANIFEST_DIR/verification.json"
      write_environment_file
      log "Toolchain installation PASS. Next: source $TOOLCHAIN_ROOT/env.sh"
      ;;
  esac
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  main "$@"
fi
