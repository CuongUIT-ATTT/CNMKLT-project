# G1b packet evidence — bounded NAT verification

## Primary runtime record

| Field | Value |
|---|---|
| Run ID | `d80c9defd7de4e62be62914bd501c72e` |
| Overall status | `PASS` |
| Window | `2026-11-08T12:41:12.650857+00:00` to `2026-11-08T12:41:21.726149+00:00` |
| Result member | `evidence/ubuntu/artifacts/g1b-runtime/d80c9defd7de4e62be62914bd501c72e/result.json` |
| Result SHA-256 | `408dc3ac31f62639e3e16615518fa98e6d6bd3efcb1b262b1875c558051d8045` |
| P4Runtime device ID | `1` |
| P4Info / BMv2 JSON SHA-256 | `d40505bcb17dba2d7c2a8d7fd3c082872ba53423c0bc252319c742827ff73b17` / `192706812d9b8f66310bf52d6c39d785487dacd35667169bcbd670c51783a3f4` |

## Managed state and journal

**VERIFIED.** The retained result records `desired_entry_count=205`, `reconciliation.actual_entries=205`, `post_traffic_readback_entries=205`, and `reconciliation.status=confirmed`. The retained journal member has SHA-256 `b5898bb97dd841f592e7717404864d839532d9132a4b3c1ef9334cfa8cd45c73` and records the expected lifecycle `PREPARED → APPLIED → CONFIRMED`.

This is exact controller-owned state readback confirmation. It is not proof of arbitrary unmanaged P4Runtime state or all controller behaviours.

## Captured VIP transaction

**VERIFIED for one captured transaction selected to backend `s2`.** The recorded tuple markers are:

```text
10.0.0.1:38306 → 10.0.0.100:80
10.0.0.1:38306 → 10.0.0.12:8080
10.0.0.12:8080 → 10.0.0.1:38306
10.0.0.100:80 → 10.0.0.1:38306
```

| Observation | Evidence member | SHA-256 | Direct support |
|---|---|---|---|
| Client/VIP-facing capture | `.../capture-lb-eth1.pcap` | `85e9a6c02e67cdf8d426625b31032a5842a2ba4571830750b700db335cf33c8d` | Client request to VIP:80 and response with VIP source tuple/MAC. |
| s2-facing capture | `.../capture-lb-eth6.pcap` | `2a0cfd65e8f2db09433caf8da11d352f34347a92837f553d6bd955116a432e67` | Rewritten request to `10.0.0.12:8080` and response from that tuple. |
| Nonselected backend captures | `.../capture-lb-eth5.pcap`, `.../capture-lb-eth7.pcap` | each `704e5e5b3234433c01fcfd1b20a306e77e985038120492dc53965c3edd38a4ea` | Zero validated packets, consistent with selection of s2 for this transaction. |

The G1b `nat_proof.required_macs` records backend destination MAC `02:00:00:00:00:12` and restored VIP source MAC `02:00:00:00:00:64`.

## Checksum observation

**VERIFIED, bounded.** The result records `checksum_validated_packets=10` for the `lb-eth1` and `lb-eth6` captures (20 validations total); retained verbose tcpdump summaries mark the shown TCP checksums as `(correct)`.

This supports checksum observations for captured packets. It does not prove full payload checksum recomputation for all packets; the P4 implementation uses incremental one’s-complement adjustment for changed pseudoheader/port fields.

## Direct-DIP negative probe

**VERIFIED, bounded.** `direct_backend_negative.output` records:

```text
curl: (28) Connection timed out after 1001 milliseconds
```

The three backend-facing direct-negative capture members (`eth5`, `eth6`, `eth7`) each have SHA-256 `704e5e5b3234433c01fcfd1b20a306e77e985038120492dc53965c3edd38a4ea`, empty decoded content, zero inspected packets and zero checksum-validated packets.

This establishes the recorded direct `DIP:8080` probe result under the runner’s conditions. It does not establish comprehensive bypass resistance or a general security certification.

## Safety residue

**VERIFIED, bounded.** G1b cleanup arrays are empty and protected OVS comparison reports `PASS` with unchanged digest `5b26836be66399ae0054f92a085e368c280110a52bf4f9355411e455d70bd52c` for protected bridges `s1`–`s4`. This is a non-interference observation for this run only.
