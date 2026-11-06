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

The bootstrap rejects a target unless `/opt/p4-lab` is mounted read/write from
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
or use `sudo`. From the checked-out project directory, run the following exact,
read-only sequence:

```bash
umask 077
```

```bash
REPORT_DIR="$HOME/p4-lab-apt-simulation-$(date -u +%Y%m%dT%H%M%SZ)"
```

```bash
bash tools/bootstrap_ubuntu_p4_toolchain.sh --apt-simulate --report-dir "$REPORT_DIR"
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
bash tools/bootstrap_ubuntu_p4_toolchain.sh --apt-investigate-systemd --report-dir "$REPORT_DIR"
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

## Approved bootstrap (do not run before approval)

Only after the simulated transaction is accepted, execute the reviewed script
with its explicit guard:

```bash
bash tools/bootstrap_ubuntu_p4_toolchain.sh --bootstrap --approve-install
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

## Python compatibility gates

The selected Ubuntu 26.04 interpreter must be Python 3.14. The isolated venv
uses exact `PyYAML 6.0.3`, `requests 2.32.5`, `grpcio 1.85.1`, `protobuf
6.33.6`, and `scapy 2.8.0`. Python 3.14 support must be established by actual
installation and the following isolated import probe—not inferred from a
`PYTHONPATH` development checkout:

```bash
/opt/p4-lab/toolchains/p4-2025-jun-01/venv/bin/python -I -c 'from p4.config.v1 import p4info_pb2; import grpc, google.protobuf, p4runtime_lib, scapy, yaml; print("imports OK")'
```

The verifier rejects a module outside the selected venv's `site-packages` and
records resolved distribution versions. This makes `python -I` correctness a
component gate rather than relying on environment activation behavior.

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
`simple_switch_grpc`, `mn`, and `tcpdump`) and validates PI bindings,
`p4runtime_lib`, and pinned Python dependencies in isolated mode. It does not
start any process or topology.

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

Only G0 compiler/P4Info success unblocks a separately approved, root-required
G1a runtime invocation. G1a still does not provision P4Runtime tables or test
DNAT, SNAT, reverse NAT, controllers, or other G1b scope.
