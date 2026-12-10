# Final evidence audit — P4/SDN Load Balancer

**Audit date:** 2026-11-09
**Method:** read-only inspection of retained source, local static records, the `report-evidence/` dossier, `report-evidence-package.zip`, and the final DOCX extraction. No G1a/G1b/G2 execution, benchmark, state change, or source/report modification was performed.

## Evidence classification

- **VERIFIED** — a retained artifact directly contains the reported status, value, packet summary, readback, or hash.
- **PARTIALLY VERIFIED** — the retained artifact supports the bounded result but not the broader interpretation stated or implied by a claim.
- **NOT RECORDED** — no retained artifact identifies the requested fact.
- **CONTRADICTED** — a retained artifact conflicts with the claim.

No material claim below was classified `CONTRADICTED`.

## Audit result

| Area | Classification | Direct retained evidence | Bounded conclusion |
|---|---|---|---|
| G0 static/configuration gate | VERIFIED | `artifacts/g0-result.json`, SHA-256 `6394017f84e6ea7d2a8acae9cdbfdcca069d9736024f45b6cb5dc1813a795a28` | `G0-CONFIG-001`, `G0-SOURCE-001`, `G0-UNIT-001` passed locally; `G0-P4INFO-001` and `G0-ENV-001` were BLOCKED. It is not live dataplane evidence. |
| Local G1a offline checks | VERIFIED | `artifacts/g1a-result.json`, SHA-256 `a17b0a45f6914effb13d9d5acbf2576ec28a2f6248cbfa134467e6a95b9081c8` | Offline topology/host/service/runner checks passed. The local runtime envelope is separately BLOCKED. |
| Final Ubuntu G1a runtime | VERIFIED | package member `evidence/ubuntu/artifacts/g1a-runtime/result.json`, SHA-256 `eb944d3cb2becbf304af0be4a22447e0d60b3f618a658176e303f2a3c083330b` | Run `3e5ee7a6d218429e863e21631b3a42b8` passed topology, host configuration, health lifecycle and unprovisioned-drop baseline. It is not NAT/provisioning evidence. |
| G1b P4Runtime lifecycle | VERIFIED | package member `evidence/ubuntu/artifacts/g1b-runtime/d80c9defd7de4e62be62914bd501c72e/result.json`, SHA-256 `408dc3ac31f62639e3e16615518fa98e6d6bd3efcb1b262b1875c558051d8045`; journal SHA-256 `b5898bb97dd841f592e7717404864d839532d9132a4b3c1ef9334cfa8cd45c73` | G1b run `d80c9defd7de4e62be62914bd501c72e` recorded `confirmed`, `205/205/205` desired/initial-actual/post-traffic entries, and `PREPARED → APPLIED → CONFIRMED`. |
| G1b NAT packet observation | VERIFIED | G1b result and PCAP member hashes in `g1b-packet-evidence.md` | One captured client-to-s2 transaction shows VIP:80→DIP:8080 DNAT and DIP:8080→VIP:80 reverse SNAT, with recorded expected MACs and checksum observations. It does not prove all flows, tuples or bypass paths. |
| G1b direct-DIP guard | VERIFIED | `direct_backend_negative` in G1b result; three zero-packet backend-facing capture members | The recorded bounded direct-DIP probe timed out after 1001 ms and did not appear on backend-facing captures. It is not a general security proof. |
| G2 healthy/failover/reintegration | VERIFIED | package member `evidence/ubuntu/artifacts/g2-runtime/136c55e2d6b1464cbf976abbe3e061d8/result.json`, SHA-256 `1cb33844d88ce4331eba75ec5ef152b1a8cb0f91f403a91bf4d1c0deef370231`; journal SHA-256 `f79f64a4a18820189f9c9358a3ada14f2f56c17641692b5ff171a46a9af5958a` | G2-01/02/03 passed. Readback allocations and fresh-flow observations are documented in `g2-results-and-timeline.md`. |
| G2-04 all-backends-down | VERIFIED | `cases.G2-04.status` in G2 result | The recorded case status is `DEFERRED`; no all-backends-down runtime outcome exists. |
| G3 performance | NOT RECORDED | `report-evidence/09-missing-information.md` and report scope | The report status is `NOT PERFORMED`; no throughput, latency percentile, loss, CPU/RAM, jitter or comparative dataset exists. |
| Historic runtime environment | PARTIALLY VERIFIED | G1b/G2 retained records bind the pipeline/config/source-manifest hashes and record isolated Python `3.14.4`; detailed toolchain/host fields are absent | See `runtime-environment.md`; no current-host detail was substituted. |

## Cross-check against implementation

The following are implementation facts, not runtime evidence by themselves:

- [P4 pipeline](../p4src/load_balancer.p4) defines VIP `10.0.0.100:80`, backend data port `8080`, CRC16 five-tuple hashing into 192 buckets, `set_server`, `restore_vip`, four P4Runtime tables, direct-DIP guard, IPv4 checksum recomputation and incremental TCP checksum adjustment.
- [Desired state](../controller/desired_state.py) generates 205 managed entries; failure remaps only buckets whose currently selected backend is unavailable, while reintegration restores only the recovered backend’s historical buckets.
- [Reconciler](../controller/reconciler.py) marks confirmation only after exact managed-state readback matches desired state.

The G1b/G2 retained results independently provide the runtime observations required for the bounded claims in this package.

## Package integrity and handling

- Canonical prior evidence package: `../report-evidence-package.zip`.
- SHA-256 of canonical prior package: `83d5295d4d88aa82387f4f9bf11b68258f2cf0b48da3551615ecbc22a49a17a9`.
- ZIP structural check: PASS; 51 members; embedded `manifest.json` supplies per-member SHA-256 values.
- This audit package intentionally does **not** duplicate full raw result JSON files or host inventories. The canonical ZIP already retains the selected runtime artifacts; duplication would add host/process metadata not required by the report. The member paths and hashes needed for an offline review are recorded here.

## Final audit disposition

The evidence supports a **functional, controlled BMv2/Mininet verification** of the documented MVP. It does not support production-readiness, generic NAT/firewall security, established-session continuity through remapping, throughput/latency claims, statistical-fairness claims, hardware equivalence, or all-backends-down behaviour.
