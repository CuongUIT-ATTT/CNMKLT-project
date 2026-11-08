# 06 — Results and discussion

## Consolidated gate status

| Gate | Status | Evidence strength | Report interpretation |
| --- | --- | --- | --- |
| G0 configuration/source/unit checks | PASS where recorded; compiler/environment local gates BLOCKED | **VERIFIED:** local JSON | Static consistency, not live forwarding. |
| G1a offline topology/host/service/runner checks | PASS | **VERIFIED:** local JSON | Offline lab/control checks only. |
| G1a local runtime | BLOCKED | **VERIFIED:** local JSON | No local privileged runtime claim. |
| G1b VIP NAT and direct-DIP policy | PASS | **VERIFIED:** original Ubuntu result, journal, and packet summaries | Confirmed 205-entry reconciliation; VIP traffic selected s2; bidirectional NAT/MAC/checksum evidence and direct-DIP blocking were recorded. |
| G2-01 healthy traffic | PASS | **VERIFIED:** original Ubuntu runtime result | 48 newly established VIP flows reached all three backend identities under a 64/64/64 exact map. |
| G2-02 selective s2 failover | PASS | **VERIFIED:** original Ubuntu runtime result | 64 historical s2 buckets changed; 128 healthy buckets remained unchanged; new flows avoided s2. |
| G2-03 controlled recovery | PASS | **VERIFIED:** original Ubuntu runtime result | Health recovery did not auto-rebalance; explicit reintegration restored the initial 64/64/64 map. |
| G2-04 all-down | DEFERRED | **VERIFIED:** original Ubuntu runtime result | No experimental conclusion. |
| G3 performance | NOT PERFORMED | **NOT RECORDED** | No throughput/latency/resource claim. |

## What the results establish

1. **Deterministic programmed state:** The initial G2 readback reports 192 bucket mappings at 64 per backend, with post-traffic managed-state readback of 205 entries. This is direct evidence of the managed table profile for the recorded run.
2. **Functional new-flow distribution:** Across 48 independent requests, all backends returned successful identified responses. The 14/14/20 count is compatible with deterministic five-tuple hashing over a small sample; it does not assert statistical uniformity.
3. **Selective failure behaviour:** Following a health-detected s2 data-service failure, the recorded map changed 64 bucket IDs, moved to s1=96/s2=0/s3=96, and produced 48 successful new responses only from s1/s3.
4. **Controlled reintegration:** Recovery to HTTP 200 did not change the failover map. A separate confirmed operation changed 64 bucket IDs and restored 64/64/64, followed by 48 successful new flows including s2 responses.
5. **Scoped cleanup/non-interference:** The G2 result recorded empty project-owned residue lists and an unchanged protected-OVS digest. This applies to the bounded run and protected bridge comparison only.

## What the results do not establish

- **NOT RECORDED:** sustained throughput, goodput, loss rate, latency distribution, p50/p95/p99, jitter, CPU, RAM, storage, energy, scalability, or comparison against another load balancer.
- **NOT DEMONSTRATED:** established TCP-session continuity after a remap. The P4 program warns that bucket changes can break affected flows because it is not connection tracking ([`p4src/load_balancer.p4:9-20`](../p4src/load_balancer.p4#L9-L20)).
- **NOT DEMONSTRATED:** all-backends-down data-plane behaviour (G2-04 deferred), arbitrary protocol/IP-option/fragment support, dynamic ARP, multi-switch topologies, or external-network security.
- **NOT RECORDED:** a separate raw arbitration-response payload, full compiler P4Info/BMv2 files outside their bound hashes, exact Ubuntu host/tool versions, and performance/resource measurements. The inspected G1b result, journal-stage summary, and packet summaries are available.

## Threats to validity

### Internal validity

The runner binds source/config/pipeline digests and demands exact state readback, reducing ambiguity between requested and installed state. Results remain bounded by the retained original runtime artifacts; archive the inspected G1b/G2 bundles with their hashes before publication.

### Construct validity

Backend identity headers make it possible to attribute successful application responses to s1/s2/s3. However, 48 requests are a functional sample, not a comprehensive probabilistic characterization of CRC16 bucket distribution.

### External validity

The experiments concern one controlled Mininet/BMv2 topology and fixed addressing/ports. They do not generalize to production hardware switches, distributed controllers, asymmetric paths, internet traffic, long-lived concurrent flows, or unrelated OVS bridges.

### Conclusion wording suitable for a final report

> In the recorded controlled BMv2/Mininet experiment, the load balancer maintained a 192-entry bucket profile, served new VIP flows through all three backends, selectively removed s2 from new-flow selection after health detection, and restored s2 only through an explicit reintegration operation. These functional results do not constitute a performance benchmark, general connection-tracking claim, or evidence for the deferred all-backends-down case.
