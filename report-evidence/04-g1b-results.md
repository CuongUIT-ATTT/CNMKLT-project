# 04 — G1b results

## Evidence basis

**VERIFIED:** The original G1b runtime bundle was inspected read-only on the Ubuntu experiment checkout. Its primary record is:

```text
artifacts/g1b-runtime/d80c9defd7de4e62be62914bd501c72e/result.json
SHA-256: 408dc3ac31f62639e3e16615518fa98e6d6bd3efcb1b262b1875c558051d8045
```

The record has `status=PASS`, `run_id=d80c9defd7de4e62be62914bd501c72e`, and ran from `2026-11-08T12:41:12.650857+00:00` to `2026-11-08T12:41:21.726149+00:00`. Supporting original artifacts include `controller-journal.jsonl`, four primary PCAPs, three direct-backend-negative PCAPs, their tcpdump logs, `topology-graph.json`, host network dumps, `bmv2.json`, and `bmv2.log` in the same directory.

## Pipeline identity, arbitration, and reconciliation

| Result | Original JSON field / artifact | Value | Confidence |
| --- | --- | --- | --- |
| Device identity | `pipeline.device_id` | `1` | **VERIFIED** |
| P4Info digest | `pipeline.p4info_sha256` | `d40505bcb17dba2d7c2a8d7fd3c082872ba53423c0bc252319c742827ff73b17` | **VERIFIED** |
| BMv2 JSON digest | `pipeline.bmv2_json_sha256` | `192706812d9b8f66310bf52d6c39d785487dacd35667169bcbd670c51783a3f4` | **VERIFIED** |
| Preflight contract | `receipt.schema`, `receipt.p4info_contract` | `g1b-preflight-v1`, `PASS` | **VERIFIED** |
| One-use receipt | `receipt.consumption_receipt` | `artifacts/g1b-preflight-consumed/d80c9defd7de4e62be62914bd501c72e-b4834c019de7f455a3f224884fa0a518f52cdc35210b282930d4065c2420f758.json` | **VERIFIED** |
| Reconciliation outcome | `reconciliation.status`, `reconciliation.reason` | `confirmed`, `null` | **VERIFIED** |
| Desired / initial actual / post-traffic readback | `desired_entry_count`, `reconciliation.actual_entries`, `post_traffic_readback_entries` | `205 / 205 / 205` | **VERIFIED** |
| Journal sequence | `controller-journal.jsonl` | `PREPARED → APPLIED → CONFIRMED` | **VERIFIED** |

The result record does not expose the arbitration response payload itself. It establishes confirmed reconciliation under the runner's primary-arbitration gate; the specific elected controller identity/status response is **NOT RECORDED** as a separate retained JSON field.

## VIP translation, MACs, and checksums

The primary transaction selected **s2** (`vip_request.backend`). `vip_request.nat_proof` requires and records these four tuple markers:

```text
> 10.0.0.100.80:
> 10.0.0.12.8080:
10.0.0.12.8080 >
10.0.0.100.80 >
```

It also records the backend destination MAC `02:00:00:00:00:12` and restored VIP source MAC `02:00:00:00:00:64` (`vip_request.nat_proof.required_macs`).

**VERIFIED (original packet summaries):**

- `capture-lb-eth1.pcap` (`85e9a6c02e67cdf8d426625b31032a5842a2ba4571830750b700db335cf33c8d`) shows `02:...:01 → 02:...:64`, `10.0.0.1:38306 → 10.0.0.100:80`, and the reverse `10.0.0.100:80 → 10.0.0.1:38306` with VIP MAC source.
- `capture-lb-eth6.pcap` (`2a0cfd65e8f2db09433caf8da11d352f34347a92837f553d6bd955116a432e67`) shows `02:...:01 → 02:...:12`, `10.0.0.1:38306 → 10.0.0.12:8080`, and backend responses `10.0.0.12:8080 → 10.0.0.1:38306`.
- The result reports `checksum_validated_packets=10` for each of those two captures (20 packet validations total). Original verbose tcpdump summaries label the shown TCP checksums `(correct)` on both VIP- and s2-facing traces.
- `capture-lb-eth5.pcap` and `capture-lb-eth7.pcap` have digest `704e5e5b3234433c01fcfd1b20a306e77e985038120492dc53965c3edd38a4ea` and zero validated packets, consistent with selection of s2 for this one transaction.

These observations substantiate the recorded packet translation for the captured connection. They do not establish general TCP payload checksum recomputation beyond the program's documented incremental update model.

## Direct backend-DIP policy

**VERIFIED:** `direct_backend_negative.output` records `curl: (28) Connection timed out after 1001 milliseconds`. Its three captured backend-facing PCAPs (`direct-backend-negative/capture-lb-eth5.pcap`, `...eth6.pcap`, `...eth7.pcap`) each have empty decoded content, zero packets in direct inspection, zero checksum-validated packets, and digest `704e5e5b3234433c01fcfd1b20a306e77e985038120492dc53965c3edd38a4ea`. This is direct evidence for the runner's bounded direct-DIP negative probe; it is not a claim about every possible bypass path.

## Cleanup and protected OVS comparison

**VERIFIED:** `cleanup` contains empty arrays for `cleanup_errors`, `lingering_capture_pids`, `lingering_interfaces`, `lingering_service_pids`, and `lingering_switches`. `protected_ovs_comparison.status` is `PASS`, with equal before/after digest:

```text
5b26836be66399ae0054f92a085e368c280110a52bf4f9355411e455d70bd52c
```

The protected set `s1`, `s2`, `s3`, `s4` was present before and after. This supports non-interference for the protected-bridge comparison in this bounded run, not a general host-security certification.

## Report-safe statement

> The inspected G1b Ubuntu runtime artifact records a passing, receipt-bound P4Runtime lifecycle with confirmed 205-entry state readback. Packet summaries for a VIP request selected s2 show VIP-to-DIP:8080 DNAT, reverse SNAT, expected MAC rewriting, and validated packet checksums; the direct-DIP negative probe timed out without backend-facing captured packets. Targeted cleanup and the protected-OVS baseline comparison also passed.
