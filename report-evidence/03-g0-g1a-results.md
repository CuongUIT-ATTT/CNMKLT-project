# 03 — G0 and G1a results

## G0 static/offline evidence

**VERIFIED:** [`artifacts/g0-result.json`](../artifacts/g0-result.json) records generation at `2026-11-06T14:33:37.946621+00:00` and these case states:

| Case | Status | What the record supports |
| --- | --- | --- |
| `G0-CONFIG-001` | PASS | Configuration consistency across addresses, MACs, ports, backend mappings, and declared bucket allocation. |
| `G0-SOURCE-001` | PASS | Static P4 declaration consistency against the immutable contract. |
| `G0-UNIT-001` | PASS | Offline unit-test gate recorded by the artifact. |
| `G0-P4INFO-001` | BLOCKED | No local compiler-produced P4Info was available for this record. |
| `G0-ENV-001` | BLOCKED | Required local P4/BMv2/Mininet/runtime capability was unavailable. |

**Interpretation:** G0 PASS entries establish offline consistency only. They do not prove compilation on the local machine, P4Runtime provisioning, packet forwarding, or NAT behaviour.

## G1a static/offline evidence

**VERIFIED:** [`artifacts/g1a-result.json`](../artifacts/g1a-result.json) contains:

| Case | Status | Scope |
| --- | --- | --- |
| `G1A-TOPO-001` | PASS | Fixed seven-port topology invariants. |
| `G1A-HOST-001` | PASS | Host configuration/static-neighbour plan. |
| `G1A-SVC-001` | PASS | Backend data identity and health endpoint semantics. |
| `G1A-RUNNER-001` | PASS | Runtime-runner safety/structure checks. |
| `G1A-LAB-ENV-001` | BLOCKED | Live lab environment unavailable locally. |
| `G1A-LAB-COMPILE-001` | BLOCKED | Local compiler evidence unavailable. |
| `G1A-LAB-RUNTIME-001` | BLOCKED | Live privileged runtime unavailable locally. |
| `G1A-UNPROVISIONED-DROP` | BLOCKED | No local live unprovisioned packet capture. |
| `G1A-G1B-DEFERRED-001` | SKIPPED | NAT/controller work explicitly out of G1a scope. |

The separate local G1a runtime envelope is **VERIFIED** as `BLOCKED`: it gives error `BLOCKED: G1a runtime acceptance requires root/CAP_NET_ADMIN` ([`artifacts/g1a-runtime/result.json`](../artifacts/g1a-runtime/result.json)).

## Meaning of G1a

G1a is deliberately a non-provisioning stage. Its runner validates topology ownership, host setup, backend health lifecycle, captures, and targeted cleanup, but it must not be cited as proof of VIP DNAT/SNAT, reverse NAT, load distribution, or P4Runtime control ([`tools/run_g1a_runtime_acceptance.py`](../tools/run_g1a_runtime_acceptance.py); [`docs/g1a-evidence.md:3-5`](../docs/g1a-evidence.md#L3-L5)).

## Report-safe statement

> G0 and the offline portions of G1a passed their recorded static/configuration checks. The locally retained G1a runtime attempt was blocked before privileged execution, so these local artifacts alone provide no live dataplane or NAT result.

This statement remains valid even though later G1b/G2 experiments were performed on the controlled Ubuntu lab; those results are covered separately.
