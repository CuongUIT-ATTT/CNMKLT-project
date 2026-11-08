# 08 — Evidence traceability

## Primary artifacts

| Label | Locator | Direct fields / sections used | Availability | SHA-256 |
| --- | --- | --- | --- | --- |
| Local G0 record | [`artifacts/g0-result.json`](../artifacts/g0-result.json) | `generated_at`, `cases.*.status` | Local; directly inspected | **NOT RECORDED here** |
| Local G1a record | [`artifacts/g1a-result.json`](../artifacts/g1a-result.json) | `generated_at`, `cases.*.status`, `runtime_result` | Local; directly inspected | **NOT RECORDED here** |
| Local G1a runtime envelope | [`artifacts/g1a-runtime/result.json`](../artifacts/g1a-runtime/result.json) | `status`, `error`, `started_at`, `finished_at` | Local; directly inspected | **NOT RECORDED here** |
| Final G1b runtime | `artifacts/g1b-runtime/d80c9defd7de4e62be62914bd501c72e/result.json` | `status`, `run_id`, `pipeline`, `receipt`, `reconciliation`, `vip_request`, `direct_backend_negative`, `post_traffic_readback_entries`, `cleanup`, `protected_ovs_comparison` | Original retrieved read-only from Ubuntu on 2026-11-09 | `408dc3ac31f62639e3e16615518fa98e6d6bd3efcb1b262b1875c558051d8045` |
| Final G2 runtime | `artifacts/g2-runtime/136c55e2d6b1464cbf976abbe3e061d8/result.json` | `status`, `run_id`, `pipeline`, `receipt`, `initial_bucket_snapshot`, `cases`, `post_traffic_readback_entries`, `cleanup`, `protected_ovs_comparison` | Original retrieved read-only from Ubuntu on 2026-11-09 | `1cb33844d88ce4331eba75ec5ef152b1a8cb0f91f403a91bf4d1c0deef370231` |

The original G1b/G2 result digests were computed on the Ubuntu checkout and matched the read-only retrieved JSON files. The external artifact bundles were not copied into this repository; preserve those original directories, their PCAPs/logs/journals, and preflight/consumption receipts for final archival.

## Source-to-claim mapping

| Claim area | Authoritative implementation location |
| --- | --- |
| P4 constants, parser, DNAT/SNAT, direct-DIP policy, checksums | [`p4src/load_balancer.p4`](../p4src/load_balancer.p4) |
| VIP, hosts, MACs | [`config/addresses.yaml`](../config/addresses.yaml) |
| switch and seven ports | [`config/ports.yaml`](../config/ports.yaml) |
| bucket policy | [`config/buckets.yaml`](../config/buckets.yaml) |
| health policy | [`config/controller.yaml`](../config/controller.yaml) |
| topology construction | [`topology/mininet_topology.py`](../topology/mininet_topology.py) — `expected_interface_pairs`, `build_network` |
| desired state/failover/reintegration | [`controller/desired_state.py`](../controller/desired_state.py) — `build_desired_state`, `reassign_failed_buckets`, `reintegrate_recovered_backend`, `bucket_assignments` |
| P4Info schema authority | [`controller/p4info.py`](../controller/p4info.py) — `P4InfoResolver` |
| primary-gated, readback-confirmed reconciliation | [`controller/reconciler.py`](../controller/reconciler.py) — `Reconciler.reconcile` |
| health hysteresis | [`controller/health.py`](../controller/health.py) — `HealthStateMachine.observe` |
| G1b live acceptance assertions | [`tools/run_g1b_runtime_acceptance.py`](../tools/run_g1b_runtime_acceptance.py) — `consume_preflight`, `_require_nat`, `run` |
| G2 experiment assertions | [`tools/run_g2_runtime_acceptance.py`](../tools/run_g2_runtime_acceptance.py) — `_run_flow_sample`, `_probe_health`, `_bucket_diff`, `run` |

## Inspected G1b field and packet map

| Reported result | Original evidence locator / JSON field |
| --- | --- |
| Run status/window | `result.json`: `status`, `run_id`, `started_at`, `finished_at` |
| Pipeline identity | `result.json`: `pipeline.p4info_sha256`, `pipeline.bmv2_json_sha256`, `pipeline.device_id` |
| Preflight/one-use receipt | `result.json`: `receipt.schema`, `receipt.p4info_contract`, `receipt.consumption_receipt` |
| Reconciliation/readback | `result.json`: `reconciliation.status`, `.actual_entries`, `desired_entry_count`, `post_traffic_readback_entries`; `controller-journal.jsonl`: `PREPARED`, `APPLIED`, `CONFIRMED` |
| VIP selected backend and required translations | `result.json`: `vip_request.backend`, `.nat_proof.required_tuples`, `.nat_proof.required_macs` |
| VIP-side packet proof | `capture-lb-eth1.pcap`, SHA-256 `85e9a6c02e67cdf8d426625b31032a5842a2ba4571830750b700db335cf33c8d`; original tcpdump summary shows VIP IP/port and VIP MAC in both directions |
| s2-side packet proof | `capture-lb-eth6.pcap`, SHA-256 `2a0cfd65e8f2db09433caf8da11d352f34347a92837f553d6bd955116a432e67`; original tcpdump summary shows DIP:8080 and s2 MAC in both directions |
| Checksum validation | `result.json`: `vip_request.captures[*].checksum_validated_packets`; 10 on eth1 and 10 on eth6; original verbose tcpdump labels inspected TCP checksums `(correct)` |
| Direct-DIP negative result | `result.json`: `direct_backend_negative.output`, `.captures`; three `direct-backend-negative/capture-lb-eth[5-7].pcap` summaries were empty/zero-packet |
| Cleanup/OVS preservation | `result.json`: `cleanup`, `protected_ovs_comparison` |

## Inspected G2 field map

| Reported result | Original JSON path |
| --- | --- |
| Run status/window | `status`, `run_id`, `started_at`, `finished_at` |
| Pipeline hashes | `pipeline.p4info_sha256`, `pipeline.bmv2_json_sha256`, `pipeline.device_id` |
| Receipt-bound content | `receipt.artifact_sha256`, `receipt.controller_source_sha256`, `receipt.consumption_receipt` |
| Initial map | `initial_bucket_snapshot.entries`, `.assignments`, `.allocation_by_dip` |
| Healthy flows | `cases.G2-01.flows.successful`, `.distribution`, `.events` |
| Failover state/flows | `cases.G2-02.bucket_diff`, `.bucket_snapshot`, `.health_events`, `.timestamps`, `.flows` |
| Recovery state/flows | `cases.G2-03.health_only_snapshot`, `.reintegration_diff`, `.bucket_snapshot`, `.timestamps`, `.flows` |
| G2-04 deferral | `cases.G2-04.status`, `.reason` |
| Final state/safety | `post_traffic_readback_entries`, `cleanup`, `protected_ovs_comparison` |

## Test evidence references

These tests establish code-level regression properties, not live-network measurements:

| Test file | Examples of covered property |
| --- | --- |
| [`tests/unit/test_desired_state.py`](../tests/unit/test_desired_state.py) | 205-entry desired state, selective remap, explicit controlled reintegration. |
| [`tests/unit/test_health.py`](../tests/unit/test_health.py) | 200-only health success, thresholds/cooldown. |
| [`tests/unit/test_reconciler.py`](../tests/unit/test_reconciler.py) | readback confirmation and degraded outcomes. |
| [`tests/unit/test_p4runtime_transport.py`](../tests/unit/test_p4runtime_transport.py) | primary-arbitration reuse, write error handling. |
| [`tests/unit/test_g2_runtime_acceptance.py`](../tests/unit/test_g2_runtime_acceptance.py) | receipt/runner boundaries, map diffs, no health-only remap, capture drain. |

## Evidence classification rule

A source declaration supports an implementation fact. A unit-test pass supports a regression property. A P4Runtime readback supports the target's reported managed state. A capture supports packets decoded at the capture location. Neither a source file nor a successful Write RPC is automatically evidence of live end-to-end behaviour.
