# G1a evidence record

## Scope boundary

G1a accepts only deterministic topology construction, host configuration/static ARP, no-bypass setup, backend data service, and the HTTP readiness service. It deliberately does **not** claim DNAT, SNAT, reverse NAT, VIP end-to-end TCP, or P4Runtime provisioning; those are G1b.

## Safety gates

G1a now requires three non-interchangeable gates: a non-root read-only audit, a
separately approved root-only privileged preflight, and acknowledgement-required
runtime acceptance. Each passing preflight artifact is atomically consumed once
by its run ID and immutable artifact digest before topology creation; reuse is
rejected. The ordinary audit never creates namespaces. The privileged preflight
captures an authoritative read-only OVS baseline before Mininet exists,
checks root plus `CAP_NET_ADMIN`, rejects collisions, and creates/removes only one
uniquely named disposable namespace. The runtime is bound to the preflight run ID,
timestamp, pipeline digest, and preflight artifact digest; it revalidates all
collisions immediately before topology creation and compares the protected OVS
baseline after targeted teardown.

Existing OVS bridges `s1`–`s4` and unrelated Mininet state are protected foreign
resources: they are inventoried only and never cleaned, repaired, or mutated. G1a
never invokes `mn -c`, `ovs-vsctl` mutation commands, global process cleanup, or
P4Runtime. Missing `wrk`, `hping3`, and `iperf3` are recorded as optional G3
benchmark limitations, not G1a blockers.

G1b P4Runtime provisioning, live NAT/checksum/drop tests, controller/failover,
G2 comparators, G3 workload harnesses, named hardening, and G4 are not implemented
runnable stages. A verified Ubuntu G1a runtime PASS is required before a separate
repository gap assessment and implementation plan for those stages.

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

## Current runtime status

The Ubuntu privileged preflight ran successfully, but the first explicitly approved runtime invocation stopped before topology creation with `ValueError: preflight evidence has an invalid run_id`. The preflight produced the documented checker envelope, whose authoritative preflight record is nested under `safety_audit`; the runtime consumer initially read only the envelope's top level. No Mininet topology, BMv2 process, namespace, capture, or preflight-consumption receipt was created, and the post-attempt inventory found no project-owned resources. The consumer now accepts and validates the documented envelope, with regression coverage for it.

A separate environment blocker is now recorded: the selected Python 3.14 venv,
when invoked with `-I`, cannot see Ubuntu's system-owned Mininet while its
`include-system-site-packages` value is `false`. The controlled compatibility
repair enables that venv setting and proves the actual topology import modules
come from Ubuntu `dist-packages`, while every direct pin, generated binding, and
P4Runtime asset remains venv-origin. This verification is non-network and must
pass before any new preflight; no privileged G1a action is authorized by this
evidence. The expired preflight cannot be reused: any future G1a runtime attempt
requires a new privileged preflight and a new explicit operator-approved runtime
invocation. See the exact structured result in [`artifacts/g1a-runtime/result.json`](../artifacts/g1a-runtime/result.json).

## Lab cases (currently blocked)

| ID | Status | Acceptance evidence |
| --- | --- | --- |
| G1A-LAB-001 | BLOCKED | Mininet/BMv2 no-bypass graph, static ARP and no ARP responder. |
| G1A-LAB-002 | BLOCKED | Host route/neighbour/interface dumps and checksum-offload evidence. |
| G1A-LAB-003 | BLOCKED | HTTP 200 while data process runs, HTTP 503 after data stop while health stays running. |
| G1A-LAB-004 | BLOCKED | Ethernet path capture with ingress/egress port, source/destination MAC, IP and TCP port fields. This capture is only a topology path proof in G1a; NAT rewrites wait for G1b. |

See [Ubuntu P4 VM runbook](ubuntu-p4-vm-runbook.md) to remove the lab blockers.
