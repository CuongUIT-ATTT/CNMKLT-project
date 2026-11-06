# G1a evidence record

## Scope boundary

G1a accepts only deterministic topology construction, host configuration/static ARP, no-bypass setup, backend data service, and the HTTP readiness service. It deliberately does **not** claim DNAT, SNAT, reverse NAT, VIP end-to-end TCP, or P4Runtime provisioning; those are G1b.

## Offline cases

| ID | Status | Command | Acceptance |
| --- | --- | --- | --- |
| G1A-TOPO-001 | PASS | `make test` | Fixed ports 1–7, no port 0, unique IP/MAC, no-VLAN config invariants. |
| G1A-HOST-001 | PASS | `make test` | Static ARP and checksum-offload command generation uses each host's sole interface. |
| G1A-SVC-001 | PASS | `make test` | Data service identity; health endpoint 200/503, timeout and malformed upstream response behavior. |
| G1A-CLEANUP-001 | PASS | `make test` | Start/stop/cleanup scripts and cleanup command plans are idempotent. |

The latest offline execution at `2026-11-06T14:08:08Z` ran 27 tests successfully. One compiler-P4Info contract test was correctly skipped because compiler-produced output is unavailable. Python module compilation and POSIX shell syntax checks also succeeded. The reproducible result envelope is [`artifacts/g1a-result.json`](../artifacts/g1a-result.json).

The deterministic VM runner is [tools/run_g1a_runtime_acceptance.py](../tools/run_g1a_runtime_acceptance.py). It is deliberately no-provisioning: `topology.switch_launcher.launch_switch` owns the only BMv2 process, verifies a fresh process and compiled JSON, captures `lb-eth1` plus **all** backend-facing ports `lb-eth5`–`lb-eth7`, validates bounded/decoded pcaps, proves the backend-local `200 → 503 → 200` health cycle, and preserves execution versus cleanup errors. It never imports P4Runtime or invokes `simple_switch_CLI`.

Live environment discovery at `2026-11-06T14:33:05Z` is recorded in [`artifacts/environment.json`](../artifacts/environment.json). The current session still runs on a non-root CachyOS host, without the Ubuntu P4 VM toolchain or network-namespace capability, so all runtime cases remain **BLOCKED**; no G1a runtime PASS is claimed.

## Unprovisioned-drop meaning

When the VM runner executes after G0 compilation, it requires a fresh BMv2 instance using the generated MVP JSON and no table provisioning. The valid G1a baseline is a matching VIP probe ingress on `lb-eth1` and no matching egress on `lb-eth5`, `lb-eth6`, or `lb-eth7` during the bounded capture window. This is not DNAT/SNAT/reverse-NAT validation and does not require any backend to receive a packet.

## G1b-deferred cases

P4Runtime entries, VIP DNAT/SNAT, reverse NAT, bucket allocation, controller behavior, and end-to-end VIP-to-backend service are deliberately **SKIPPED** until G1b. They are neither runtime failures nor passing G1a evidence.

## Current runtime blocker

`make compile-p4` returned `BLOCKED: p4c-bm2-ss is not installed`; the runtime runner then returned `BLOCKED: G1a runtime acceptance requires root/CAP_NET_ADMIN`. See the exact structured statuses in [`artifacts/g0-result.json`](../artifacts/g0-result.json), [`artifacts/g1a-result.json`](../artifacts/g1a-result.json), and [`artifacts/g1a-runtime/result.json`](../artifacts/g1a-runtime/result.json).

## Lab cases (currently blocked)

| ID | Status | Acceptance evidence |
| --- | --- | --- |
| G1A-LAB-001 | BLOCKED | Mininet/BMv2 no-bypass graph, static ARP and no ARP responder. |
| G1A-LAB-002 | BLOCKED | Host route/neighbour/interface dumps and checksum-offload evidence. |
| G1A-LAB-003 | BLOCKED | HTTP 200 while data process runs, HTTP 503 after data stop while health stays running. |
| G1A-LAB-004 | BLOCKED | Ethernet path capture with ingress/egress port, source/destination MAC, IP and TCP port fields. This capture is only a topology path proof in G1a; NAT rewrites wait for G1b. |

See [Ubuntu P4 VM runbook](ubuntu-p4-vm-runbook.md) to remove the lab blockers.
