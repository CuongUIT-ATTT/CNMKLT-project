> **Historical Dell runbook.** For a new machine use the [current installation guide](../README.md#11-máy-mới).
> The dedicated mount commands below refer only to the original Dell configuration.
> The regular installer creates /opt/p4-lab as a new directory and refuses existing paths.
> Without --dell-mount, APT simulation writes to the checkout and needs no dedicated mount.

# Experimental Ubuntu 26.04 P4 toolchain and G1a runbook

> **Approval boundary:** the bootstrap procedure is deliberately separate from
> G0 compilation and G1a runtime acceptance. Running the bootstrap requires a
> separate explicit approval for the APT transaction and `/opt/p4-lab` build.
> It does not create Mininet state, launch BMv2, write P4Runtime entries, or
> execute any G1a runner.

## Scope and compatibility

The isolated profile is defined in
[`config/p4-toolchain.lock.yaml`](../config/p4-toolchain.lock.yaml). It uses the
P4 Tutorials `2025-Jun-01` component commits that were a coherent **Ubuntu
24.04** reference stack:

| Component | Immutable commit |
| --- | --- |
| Tutorials profile / `p4runtime_lib` source | `3387e5dc8d74595c04a050bf36b52a54de13b698` |
| PI | `d28b31e4fa05b51f93b9810f5a3ef4a57fbfb8a8` |
| BMv2 behavioral-model | `c0ff3aba77a78ed08dfcb8634f0875fa172e18ab` |
| P4C | `45bbb002e86e5dafcbbb61499d122bb9982698c6` |
| PTF reference | `e29ef7ec0bd34d4ceef88016383e53238ab5383c` |

Ubuntu 26.04 is experimental and unsupported by the referenced upstream
profile. The bootstrap stops on the first clone, build, installation, or
component-gate failure; it retains its logs and never substitutes newer commits.
A toolchain incompatibility is not evidence of an MVP P4 failure.

## Isolation and host-protection policy

All source, build, virtual-environment, installed, log, manifest, and generated
runtime files are under mounted `/opt/p4-lab` (`/dev/sda3`, `ext4`):

```text
/opt/p4-lab/
  src/p4-2025-jun-01/
  build/p4-2025-jun-01/
  toolchains/p4-2025-jun-01/{prefix,venv,manifest,env.sh}
  logs/p4-2025-jun-01/
  artifacts/
```

In Dell mode the bootstrap rejects a target unless `/opt/p4-lab` is mounted read/write from
`/dev/sda3` as `ext4` and has at least 30 GiB free; it also requires 5 GiB free
on `/` for the reversible APT transaction. It sets `TMPDIR`, `TMP`, and `TEMP`
to `/opt/p4-lab/tmp/p4-2025-jun-01` before source builds. It uses a dedicated
prefix; it does **not** write to `/usr/local`, change `ldconfig`, or create
`/etc/ld.so.conf.d` entries. The activation file sets `PYTHON`, `P4C`, `PATH`,
`PKG_CONFIG_PATH`, `LD_LIBRARY_PATH`, and `CMAKE_PREFIX_PATH` to the isolated
prefix. `PYTHONPATH` is explicitly unset, so Make targets using
`PYTHON ?= python3` select the venv.

It does not modify SSH, Wi-Fi, NetworkManager, `systemd-networkd`, firewall
rules, default routes, OVS bridges `s1`–`s4`, or existing Mininet state. It does
not run `mn -c`, `pkill`, `ovs-vsctl`, `simple_switch_grpc`, or an upstream
installer script. Existing `mininet` and `tcpdump` packages are requested only
through the reviewed APT transaction so their presence/version is recorded.

### Upstream-script review

The referenced `tutorials` `install.sh` calls `user-bootstrap.sh` and
`install-p4dev-v8.sh`, copies a setup file into the home directory, and appends
to `.bashrc`. The latter performs its own APT installs, calls BMv2
`install_deps.sh`, uses installation defaults that can target `/usr/local`, and
runs linker-cache refreshes. None of these scripts are executed or sourced by
this project. Their pinned source revisions are used only as a documentation
reference and as the source for the `p4runtime_lib` package copied into the
isolated venv.

## Read-only APT safety preflight

Run the preflight **inside an existing interactive SSH session as `cuong`**.
Do not alter SSH configuration, add keys, supply a password on a command line,
or use `sudo`. The only reviewed target checkout is
`/opt/p4-lab/worktrees/p4-sdn-load-balancer`; do not substitute the obsolete
`/home/cuong/p4-sdn-load-balancer` path. From that worktree, run the following
exact, read-only sequence:

```bash
cd /opt/p4-lab/worktrees/p4-sdn-load-balancer
```

```bash
umask 077
```

```bash
REPORT_DIR="$HOME/p4-lab-apt-simulation-$(date -u +%Y%m%dT%H%M%SZ)"
```

```bash
bash tools/bootstrap_ubuntu_p4_toolchain.sh --dell-mount --apt-simulate --report-dir "$REPORT_DIR"
```

```bash
sha256sum "$REPORT_DIR/apt-simulate.raw.txt" "$REPORT_DIR/apt-simulate-summary.txt"
```

```bash
cat "$REPORT_DIR/apt-simulate-summary.txt"
```

The report directory is user-owned and contains no credential material. To
return the evidence safely, copy only the displayed summary plus the two
SHA-256 lines into the review channel. If raw APT diagnostics are needed, attach
only `apt-simulate.raw.txt` and `apt-simulate-summary.txt` from that directory;
do not attach SSH configuration, shell history, private keys, or password data.

The command invokes only `apt-get -s install` for the explicit package list in
the lock file. It records these review fields in `apt-simulate-summary.txt`:

- `additions`, `upgrades`, and `removals`, preserving APT `Inst`/`Remv` lines;
- `protected_package_changes` and a `protected_transaction=pass|rejected`
  verdict for SSH, network, OVS, firewall, Wi-Fi, and `systemd` packages;
- `removal_transaction=pass|rejected`;
- measured free capacity before simulation for `/` and `/opt/p4-lab`;
- APT totals and `apt_estimated_root_filesystem_package_delta`.

The final field copies APT's `After this operation` text when available. It is
an APT package installed-size estimate, **not** a measured allocation exclusive
to the root filesystem; the preflight's `root_available_before_gib` is the
separate observed capacity figure. The script fails rather than allowing any
removal, a protected package change, or an APT simulation error. The bootstrap
preserves a 1-job build policy for the 7.1 GiB target and all sizeable
source/build objects remain on `/opt/p4-lab`.

The guard tests exercise missing approval, invalid mount/device/filesystem/
read-write state, capacity thresholds, APT transaction rejection, immutable
commit mismatch, and fail-fast partial PI, BMv2, and P4C build stages. They
prove offline control flow only; they are not evidence that Ubuntu packages or
sources build successfully on the target.

### Protected systemd dependency investigation

When the ordinary simulation rejects a protected package change, do **not** run
the bootstrap or weaken the policy. Run this separate, read-only investigation
inside the same interactive SSH session instead:

```bash
REPORT_DIR="$HOME/p4-lab-apt-investigation-$(date -u +%Y%m%dT%H%M%SZ)"
```

```bash
bash tools/bootstrap_ubuntu_p4_toolchain.sh --dell-mount --apt-investigate-systemd --report-dir "$REPORT_DIR"
```

```bash
cat "$REPORT_DIR/decision.txt"
```

```bash
sha256sum "$REPORT_DIR"/checksums.sha256
```

It first records installed status, installed/candidate versions, dependency
metadata, and installed reverse dependencies for `libsystemd-dev`,
`libsystemd0`, and the protected systemd family. It then performs `apt-get -s`
for every declared candidate package set and an isolated `--no-install-recommends`
probe for every original top-level package. This evidence distinguishes a direct
single-package cause from a solver interaction; it never infers uniqueness from
static dependency metadata alone.

Each candidate directory preserves raw APT output, additions, upgrades,
removals, protected changes, watched systemd-chain changes, availability
metadata, APT disk-estimate text, a JSON summary, and checksums. A `GO` is only
an APT-safety result for that exact candidate. Candidates omitting Mininet or
tcpdump are marked source-build-only and can never approve a full G0/G1a
bootstrap. `--no-install-recommends` candidates are diagnostic only because
they differ from the reviewed bootstrap's install semantics.

Return `decision.txt`, `causal-analysis.json`, `investigation.json`,
`checksums.sha256`, and the `summary.json` / `apt-simulate.raw.txt` files for
any candidate that reports a protected change or simulation failure. Do not
return credentials, SSH configuration, shell history, private keys, or password
data. No installation is considered until the exact intended transaction passes
the unchanged protected-package guard.

#### Boost/libpcap remediation candidate

`revised-source-compatible` is the exact full G0/G1a top-level transaction,
with ordinary APT install semantics (no `--no-install-recommends`). It retains
all enabled PI, BMv2, P4C, Mininet, and capture dependencies, including
`mininet`, `tcpdump`, and `libpcap-dev`. The pinned BMv2 `configure.ac` checks
`pcap_create`, so omitting the development headers/libraries is not
source-compatible even though `tcpdump` remains available.

The canonical Boost request is `libboost-dev`, not the virtual
`libboost-system-dev` capability nor a speculative explicit
`libboost-system1.90-dev` package. On the reviewed Ubuntu metadata,
`libboost-dev` provides `libboost-system-dev` and depends on
`libboost1.90-dev`; this supplies the Boost.System role PI requires at
configure/link time. The report preserves raw provider and dependency evidence
and treats a virtual package without its own `Candidate:` version as a resolved
capability only when its concrete provider evidence is present.

`libpcap0.8-dev` is metadata- and probe-only. It is inspected to establish the
target's versioned implementation semantics; it does not replace the canonical
`libpcap-dev` request unless later target metadata and a separately reviewed
transaction justify that change.

The exact `revised-source-compatible` top-level set is:

```text
autoconf automake bison build-essential cmake flex git
libboost-dev libboost-filesystem-dev libboost-graph-dev
libboost-iostreams-dev libboost-program-options-dev libboost-regex-dev
libboost-test-dev libboost-thread-dev libevent-dev libffi-dev libfl-dev
libgc-dev libgmp-dev libgrpc++-dev libgrpc-dev libgtest-dev libpcap-dev
libprotobuf-dev libreadline-dev libssl-dev libthrift-dev libtool libtool-bin
mininet ninja-build pkg-config protobuf-compiler protobuf-compiler-grpc
python3-dev python3-pip python3-venv tcpdump thrift-compiler valgrind
```

It retains PI's Boost.Thread/Boost.System, protobuf, gRPC, and compiler plugin
requirements; BMv2's pcap, PI, Thrift, protobuf, gRPC, Boost, GC, and GMP
requirements; P4C's Boost.Iostreams, GC, and BMv2 requirements; and G1a's
Mininet and `tcpdump` evidence tools. The report's source-constraint and
capability-resolution records preserve those assertions alongside the raw APT
metadata.

First collect the implementation-specific pcap probe, then simulate the exact
full transaction:

```bash
REPORT_DIR="$HOME/p4-lab-apt-remediation-$(date -u +%Y%m%dT%H%M%SZ)"
```

```bash
bash tools/bootstrap_ubuntu_p4_toolchain.sh --dell-mount --apt-investigate-systemd --probe-package libpcap0.8-dev --report-dir "$REPORT_DIR-pcap"
```

```bash
bash tools/bootstrap_ubuntu_p4_toolchain.sh --dell-mount --apt-investigate-systemd --candidate revised-source-compatible --report-dir "$REPORT_DIR"
```

A transaction-specific APT `GO` requires a successful exact simulation, every
concrete package and declared capability resolved, zero removals, and zero
protected-package changes. A clean simulation still does not authorize
installation or prove that the pinned PI, BMv2, and P4C commits build on Ubuntu
26.04. The candidate remains `NO-GO` for installation until a separately
approved isolated source-build verification succeeds. Any `libpcap-dev`
simulation that changes protected systemd packages is an immediate APT-policy
`NO-GO`.

#### Diagnostic-only protected-version constraints

The ordinary `revised-source-compatible` simulation above remains the unchanged
control: it uses the full reviewed top-level package set and ordinary APT
semantics. The following two commands add exact installed-version requests only
to that same control transaction. They are diagnostic evidence, never an
alternative install request and never an authorization to change package state.

```bash
bash tools/bootstrap_ubuntu_p4_toolchain.sh --dell-mount --apt-investigate-systemd --candidate revised-source-compatible --constraint-profile core-systemd --report-dir "$REPORT_DIR-core-systemd"
```

```bash
bash tools/bootstrap_ubuntu_p4_toolchain.sh --dell-mount --apt-investigate-systemd --candidate revised-source-compatible --constraint-profile all-protected --report-dir "$REPORT_DIR-all-protected"
```

`core-systemd` constrains the exact currently installed versions of `systemd`,
`systemd-sysv`, and `systemd-networkd`. `all-protected` constrains every
currently installed package in the protected-package policy (SSH, networking,
OVS, firewall, Wi-Fi, and the systemd family); this is deliberately broader
than the watched dependency chain used for evidence tracing. A protected policy
package without an observed installed version is recorded as unavailable and is
not silently converted into an invalid `package=None` APT request.

Each constrained report preserves the raw solver stdout/stderr and exit status,
command, requested exact constraints, installed/candidate versions, all action
lines, solver-observed version transitions, and proposed protected changes.
`Depends` and `Pre-Depends` relations with their version expressions are
recorded separately as declared metadata; they are not presented as proof that
the solver selected a causal edge. A solver failure means only that the retained
installed versions are incompatible with that simulated transaction. It never
permits changing holds, pins, sources, or installed packages.

The report documents a future isolated-libpcap design only; no source build
occurs during this investigation. An approved future experiment must keep the
source identity, checksum, licence, build/install paths, logs, and manifests
entirely below `/opt/p4-lab`, then demonstrate all of the following:

1. the pinned BMv2 `configure` output/cache selects the intended isolated pcap
   headers and library through process-scoped `PKG_CONFIG_PATH` and
   `CMAKE_PREFIX_PATH`;
2. the BMv2 link command or binary dependency inspection proves the intended
   isolated library was linked; and
3. a process-local loader-path check proves runtime resolution without
   `/usr/local`, `ldconfig`, `/etc/ld.so.conf.d`, or replacement of a system
   library.

These future configure, link, and runtime checks require a separate approval and
must retain the existing pinned BMv2 flags and component gates.

#### Reviewed synchronization without push

The Ubuntu worktree was verified at
`124e5b38c3949afbb1fa9729bad1bb36f3a8dd44`, while the remediation changes are
uncommitted locally. Do **not** run `git pull`, `git reset`, `git checkout`,
`git stash`, `git commit`, or `git push` to synchronize them. Instead, create a
reviewable binary patch and checksum manifest outside the local worktree,
transfer them through the approved channel, and have the operator verify the
receiver's base revision and clean status before inspecting and applying the
patch. Patch application is not authorized by this runbook; it requires a
separate review/approval.

Local preparation after local validation:

```bash
git diff --binary -- config/p4-toolchain.lock.yaml tools/bootstrap_ubuntu_p4_toolchain.sh tools/investigate_ubuntu_apt_dependencies.py tests/unit/test_p4_toolchain_bootstrap.py docs/ubuntu-p4-vm-runbook.md > /tmp/p4-sdn-readonly-remediation.patch
```

```bash
sha256sum /tmp/p4-sdn-readonly-remediation.patch
```

Ubuntu verification before any approved patch application:

```bash
cd /opt/p4-lab/worktrees/p4-sdn-load-balancer && git rev-parse HEAD && git status --short
```

The returned revision must equal the verified commit and `git status --short`
must be empty. Return only the patch checksum, base revision, status result,
and later read-only report artifacts; never return SSH credentials, shell
history, keys, or passwords.

## Approved bootstrap (do not run before approval)

Only after the simulated transaction is accepted, execute the reviewed script
with its explicit guard:

```bash
bash tools/bootstrap_ubuntu_p4_toolchain.sh --dell-mount --bootstrap --approve-install
```

The script checks Ubuntu 26.04, Python 3.14, the `/opt/p4-lab` mount, and the
same APT simulation first. It then:

1. Runs the approved APT transaction.
2. Creates the dedicated Python 3.14 virtual environment and installs exact
   pins from [`requirements-p4-toolchain.txt`](../requirements-p4-toolchain.txt).
3. Clones exact Git URLs from the lock manifest, fetches and checks out detached
   immutable commits, initializes required submodules, and records clean status.
4. Installs the pinned tutorials `utils/p4runtime_lib` package into the chosen
   venv's `site-packages`; it is **not** supplied through `PYTHONPATH`.
5. Builds and installs PI, BMv2 including `simple_switch_grpc`, then P4C into
   `/opt/p4-lab/toolchains/p4-2025-jun-01/prefix`, all at `-j1`.
6. Runs individual component gates and stores build logs, source commits,
   submodule status, pip freeze, and a JSON verification report under the
   toolchain manifest directory.

`PI` is configured with `--with-proto --without-internal-rpc --without-cli
--without-bmv2`; BMv2 with `--with-pi --with-thrift --without-nanomsg`; P4C is
configured for the BMv2 backend. Every `configure`, CMake, build, install, and
verification command is explicit in
[`tools/bootstrap_ubuntu_p4_toolchain.sh`](../tools/bootstrap_ubuntu_p4_toolchain.sh).

### BMv2 continuation after an isolated PI install

If PI completed successfully but BMv2 stops at `checking for PI/pi.h... no`, do
**not** rerun APT, reclone sources, delete source directories, or restart any
network service. The pinned BMv2 revision treats `--with-pi` as a boolean and
uses Autoconf header discovery for `PI/pi.h`, `PI/target/pi_imp.h`, and
`PI/p4info.h`; it does not accept a PI-prefix argument. Its `simple_switch_grpc`
sub-build links `-lpifeproto -lpigrpcserver -lpi -lpip4info`, so the isolated
prefix must be supplied through compiler and linker search paths.

First collect read-only evidence that PI installed both required headers and
libraries under the isolated prefix:

```bash
PREFIX=/opt/p4-lab/toolchains/p4-2025-jun-01/prefix
```

```bash
find "$PREFIX/include/PI" -type f \( -name pi.h -o -name pi_imp.h -o -name p4info.h \) -print
```

```bash
find "$PREFIX/lib" "$PREFIX/lib64" -maxdepth 1 -type f \( -name 'libpi.*' -o -name 'libpifeproto.*' -o -name 'libpigrpcserver.*' -o -name 'libpip4info.*' \) -print 2>/dev/null
```

The expected files include `PI/pi.h`, `PI/target/pi_imp.h`, `PI/p4info.h`, and
the `pi`, `pifeproto`, `pigrpcserver`, and `pip4info` libraries in either
`lib` or `lib64`. Absence of any of these files is a PI-installation failure;
do not substitute `/usr/local` or a system PI installation.

For a component-level retry using the existing pinned checkout and installed
PI, use process-scoped paths only. These commands do not touch APT, OVS,
Mininet, SSH, Wi-Fi, or NetworkManager:

```bash
PREFIX=/opt/p4-lab/toolchains/p4-2025-jun-01/prefix
VENV=/opt/p4-lab/toolchains/p4-2025-jun-01/venv
BMV2_SRC=/opt/p4-lab/src/p4-2025-jun-01/behavioral-model
```

```bash
export PATH="$PREFIX/bin:$VENV/bin:$PATH"
```

```bash
export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig:$PREFIX/lib64/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
```

```bash
export LD_LIBRARY_PATH="$PREFIX/lib:$PREFIX/lib64${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
```

```bash
export CPPFLAGS="-I$PREFIX/include${CPPFLAGS:+ $CPPFLAGS}"
```

```bash
export LDFLAGS="-L$PREFIX/lib -L$PREFIX/lib64${LDFLAGS:+ $LDFLAGS}"
```

```bash
cd "$BMV2_SRC" && ./autogen.sh
```

```bash
cd "$BMV2_SRC" && ./configure --prefix="$PREFIX" --with-pi --with-thrift --without-nanomsg --with-python_prefix="$VENV"
```

```bash
cd "$BMV2_SRC" && make -j1 && make install
```

```bash
"$PREFIX/bin/simple_switch_grpc" --help
```

```bash
ldd "$PREFIX/bin/simple_switch_grpc" | grep "$PREFIX"
```

The final `ldd` command is evidence only. Runtime loading remains process-local
through the generated `env.sh` and `LD_LIBRARY_PATH`; this procedure never uses
`ldconfig`, `/etc/ld.so.conf.d`, or global linker paths. Future clean bootstrap
runs pass the same `CPPFLAGS`, `LDFLAGS`, and `PKG_CONFIG_PATH` only to the
pinned BMv2 configure step.

### BMv2 Boost 1.90 compatibility overlay

The pinned BMv2 revision has literal `-lboost_system` entries in its Automake
files. Boost.System has been header-only since Boost 1.69, and Boost 1.89
removed the legacy link artifact; Ubuntu 26.04's Boost 1.90 therefore fails at
link time despite the headers being available. This is a pinned-source build
compatibility issue, not a missing PI artifact or a reason to install an older
Boost package.

The project retains BMv2 at `c0ff3aba77a78ed08dfcb8634f0875fa172e18ab` and
applies a reviewable post-checkout, pre-Autotools overlay:
[`patches/behavioral-model/0001-remove-libboost_system-linkage.patch`](../patches/behavioral-model/0001-remove-libboost_system-linkage.patch).
It is a pinned-tree backport for this exact source revision. It changes only
the eight `Makefile.am` declarations that explicitly link `-lboost_system` and
retains Boost.Filesystem and Boost.Program_options. The later upstream
18-file change is intentionally not applied because its CMake paths do not
exist in this pinned checkout.

For component-only recovery after the recorded link failure, preserve existing
logs and apply the reviewed patch to the existing detached checkout before
rerunning Autotools; do not rerun APT, change a source pin, create a
`libboost_system` symlink/stub, or alter global linker settings:

Place the vendored patch on the target only through an approved transfer
channel, then set `PATCH` to its verified target path. Do not assume a project
worktree path exists on the target.

```bash
PATCH=/approved/path/0001-remove-libboost_system-linkage.patch
PREFIX=/opt/p4-lab/toolchains/p4-2025-jun-01/prefix
VENV=/opt/p4-lab/toolchains/p4-2025-jun-01/venv
BMV2_SRC=/opt/p4-lab/src/p4-2025-jun-01/behavioral-model
LOG=/opt/p4-lab/logs/p4-2025-jun-01
MANIFEST=/opt/p4-lab/toolchains/p4-2025-jun-01/manifest
```

```bash
sha256sum "$PATCH"
```

The digest must equal
`a8cd845ac77189c325261c4f6d1a3a360dd3111bae51f3ff4b454728e5223d74`.

```bash
git -C "$BMV2_SRC" rev-parse HEAD && git -C "$BMV2_SRC" status --short
```

The revision must equal `c0ff3aba77a78ed08dfcb8634f0875fa172e18ab` and the
status must contain only expected generated build artifacts. Inspect and retain
that status before applying the overlay.

```bash
git -C "$BMV2_SRC" apply --check "$PATCH"
```

```bash
git -C "$BMV2_SRC" apply "$PATCH"
```

```bash
git -C "$BMV2_SRC" diff --check && git -C "$BMV2_SRC" diff --stat
```

Then reuse the environment and component-only `autogen.sh`, `configure`,
`make -j1`, and `make install` sequence above, capturing each stage under
`$LOG`. The bootstrap records the patch checksum, pinned base revision,
eight-declaration scope, and resulting diff in
`$PREFIX/../manifest/behavioral-model-boost-compat.txt`. Treat any checksum,
base-commit, patch-applicability, configure, build, install, executable, or
`ldd` failure as a stop condition before P4C or G0.

## Python compatibility gates

The selected Ubuntu 26.04 interpreter must be Python 3.14. The isolated venv
uses exact `PyYAML 6.0.3`, `requests 2.32.5`, `grpcio 1.85.1`, `protobuf
6.33.6`, and `scapy 2.8.0`. Python 3.14 support must be established by actual
installation and the following isolated import probe—not inferred from a
`PYTHONPATH` development checkout:

```bash
/opt/p4-lab/toolchains/p4-2025-jun-01/venv/bin/python -I -c 'from p4.config.v1 import p4info_pb2; import grpc, google.protobuf, p4runtime_lib, scapy, yaml; print("imports OK")'
```

The selected venv deliberately sets `include-system-site-packages = true` as a
controlled compatibility exception for Ubuntu's APT-owned Mininet modules. This
exposes system site-packages generally; it does **not** restrict Python to
Mininet. The verifier therefore enforces the origin split instead of assuming
ambient packages are safe: the exact pins, `p4runtime_lib`, and generated
P4Runtime bindings must resolve from selected venv `site-packages`, while the
full topology import contract—`mininet.cli`, `mininet.link`, `mininet.net`, and
`mininet.node`—must resolve from Ubuntu `dist-packages` under the same selected
`python -I`. These imports exercise their ordinary transitive module loading but
never create a topology or manipulate host networking.

This makes `python -I` correctness a component gate rather than relying on
environment activation behavior.

### Compatibility assessment as of 2026-11-06

Ubuntu 26.04 publishes Python 3.14 packages, so the operating-system
interpreter requirement is available in principle. Package metadata also admits
Python 3.14 for the selected direct pins: `grpcio 1.85.1` requires Python
3.10+, `protobuf 6.33.6` requires Python 3.9+, `PyYAML 6.0.3` requires Python
3.8+, and `scapy 2.8.0` supports Python 3.7 through 3.x. This is metadata
compatibility, not a target-host installation result or a guarantee of a binary
wheel for its exact architecture.

The material remaining risk is the pinned PI/tutorials-generated P4Runtime
Python bindings: historical PI/P4Runtime compatibility reports document that
older generated protobuf descriptors can fail against newer protobuf runtimes.
No pin is changed preemptively. The isolated post-build import gate is therefore
mandatory: it must load `p4info_pb2` and `p4runtime_lib` with the pinned
`grpcio`/`protobuf` versions under `python -I`; any descriptor, ABI, generator,
or source-build failure blocks the toolchain before G0/G1a.

Sources: [Ubuntu Python package availability](https://packages.ubuntu.com/python3.14),
[grpcio 1.85.1 metadata](https://pypi.org/project/grpcio/1.85.1/),
[protobuf 6.33.6 metadata](https://pypi.org/project/protobuf/6.33.6/),
[PyYAML 6.0.3 metadata](https://pypi.org/project/PyYAML/6.0.3/),
[Scapy 2.8.0 metadata](https://pypi.org/project/scapy/2.8.0/), and
[PI protobuf compatibility discussion](https://github.com/p4lang/PI/issues/586).

## Toolchain verification

After a successful bootstrap, run only the read-only verifier:

```bash
make toolchain-verify
```

or:

```bash
/opt/p4-lab/toolchains/p4-2025-jun-01/venv/bin/python -I tools/verify_p4_toolchain.py --root /opt/p4-lab --output /opt/p4-lab/toolchains/p4-2025-jun-01/manifest/verification.json
```

It records exit status for each command individually (`p4c-bm2-ss`,
`simple_switch_grpc`, `mn`, and `tcpdump`) and validates the bridge setting,
full Mininet topology import contract, PI bindings, `p4runtime_lib`, and pinned
Python dependencies in isolated mode, including their resolved origins. It does
not start any process or topology.

### Existing-venv Mininet compatibility repair

Do **not** rerun bootstrap for an existing Ubuntu installation. The only
permitted repair is an explicit, idempotent `false → true` change to the selected
venv's `pyvenv.cfg` setting; it never recreates the venv, installs packages,
changes pins, or runs a build:

```bash
bash tools/bootstrap_ubuntu_p4_toolchain.sh --repair-venv-system-site-packages
```

The command accepts exactly one well-formed setting, is a no-op if it is already
`true`, rejects every other configuration, and records its action plus isolated
interpreter version at
`/opt/p4-lab/toolchains/p4-2025-jun-01/manifest/venv-system-site-packages.txt`.
For a failed compatibility check, its record names the validated timestamped
`pyvenv.cfg` backup to restore; do not edit package state or weaken version/origin
checks as a workaround.

## Rollback

The bootstrap records all non-`/opt/p4-lab` changes: only the approved APT
transaction's package database/cache and installed packages. It does not make
network, service, linker, shell-profile, or configuration changes outside the
mount.

For a failed source or build stage, remove only profile-owned paths after
preserving the diagnostics:

```bash
rm -rf /opt/p4-lab/src/p4-2025-jun-01 /opt/p4-lab/build/p4-2025-jun-01 /opt/p4-lab/toolchains/p4-2025-jun-01
```

Do not purge APT packages automatically. Package removal is a separate operator
review because packages can become shared dependencies after installation.

## G0 and G1a are separate gates

After the toolchain verifier is `PASS`, source the generated isolated
activation file and run G0 in a project copy on the target host:

```bash
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh
```

```bash
make check-env
```

```bash
make validate-config
```

```bash
make static-contract
```

```bash
make compile-p4
```

```bash
make test
```

Only G0 compiler/P4Info success unblocks the following **separate** G1a gates.
They never authorize one another implicitly.

1. **Read-only audit:** run `make check-env` as the normal SSH user. It records
   mandatory G1a tools, optional G3 benchmark capability, visible project-name
   collisions, process/listener state, and unprivileged capability evidence.
   It never creates a namespace, launches Mininet/BMv2, or changes OVS. Missing
   `wrk`, `hping3`, or `iperf3` is reported only as a later G3 limitation.
2. **Privileged preflight:** only after reviewing a passing audit and explicitly
   approving one interactive sudo operation, source the isolated environment and
   run `sudo -v` manually in that terminal. Then run the root-only command below.
   It captures an authoritative, read-only OVS baseline before Mininet exists,
   checks `CAP_NET_ADMIN`, rejects all project-name/BMv2/control-port collisions,
   and creates/removes only a uniquely named disposable namespace. A missing OVS
   baseline is `BLOCKED`; it is never assumed absent.
3. **G1a acceptance:** only after reviewing a passing privileged-preflight JSON,
   run the acknowledgement-required command below. It revalidates collisions
   immediately before topology creation, binds the runtime to the preflight
   run-id, timestamp, pipeline digest, and artifact digest, and compares the
   protected OVS baseline after targeted cleanup.

```bash
sudo "$PYTHON" -I tools/check_environment.py --privileged-preflight --pipeline-json build/load_balancer.json --output artifacts/g1a-preflight.json
```

```bash
sudo "$PYTHON" -I tools/run_g1a_runtime_acceptance.py --operator-approved-runtime --preflight artifacts/g1a-preflight.json --pipeline-json build/load_balancer.json
```

Do not use `sudo -S`, pass passwords through SSH, modify sudoers, install a
package, change sysctl/AppArmor namespace policy, run `mn -c`, or mutate OVS.
The runner treats existing OVS bridges `s1`–`s4` and unrelated Mininet state as
protected foreign resources: it inventories them read-only and neither cleans nor
repairs them. Targeted cleanup applies only to identities created by the current
run and validates process ownership before terminating a service.

A G1a pass establishes only the unprovisioned topology baseline, host/static-ARP
configuration, backend health lifecycle, bounded capture behavior, and cleanup.
It does **not** provision P4Runtime tables or test DNAT, SNAT, reverse NAT,
controller/failover, benchmark workloads, hardening, or other G1b–G4 scope.
Those stages are not implemented yet and require a post-G1a gap assessment and a
separate approved implementation plan.
