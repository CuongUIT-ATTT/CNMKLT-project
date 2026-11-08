# 01 — Project and architecture

## Purpose

**VERIFIED (source):** The P4 program implements a controlled Layer-4 VIP service: clients address `10.0.0.100:80`; selected backends receive traffic at `DIP:8080`; direct client access to `DIP:8080` is denied ([`p4src/load_balancer.p4:3-21`](../p4src/load_balancer.p4#L3-L21)). The fixed topology is intentionally not a general NAT firewall or a connection-tracking design.

## Components and data path

```text
c1/c2/c3 ── ports 1/2/3 ─┐
probe ───── port 4 ──────┼── lb (BMv2 simple_switch_grpc; device 1)
                         ├── port 5 ── s1 (10.0.0.11)
                         ├── port 6 ── s2 (10.0.0.12)
                         └── port 7 ── s3 (10.0.0.13)

P4Runtime controller ── gRPC 127.0.0.1:50051 ── lb
```

**VERIFIED (configuration/source):** The seven host-to-switch links are created in port order by `build_network`; Mininet's switch object only owns interfaces while the independently launched BMv2 process owns forwarding ([`topology/mininet_topology.py:20-60`](../topology/mininet_topology.py#L20-L60)). Address and port identities are in [`config/addresses.yaml`](../config/addresses.yaml) and [`config/ports.yaml`](../config/ports.yaml).

## Dataplane behaviour

| Stage | Verified behaviour | Evidence |
| --- | --- | --- |
| Parse/validate | IPv4/TCP is parsed only for IPv4 IHL 5, unfragmented TCP; malformed, unsupported, checksum-invalid, non-IPv4, and low-TTL packets are dropped. | [`p4src/load_balancer.p4:89-120`](../p4src/load_balancer.p4#L89-L120), [`p4src/load_balancer.p4:215-273`](../p4src/load_balancer.p4#L215-L273) |
| VIP selection | CRC16 hashes source IP, VIP, protocol, source TCP port, and destination TCP port into a bounded 192-bucket space. | [`p4src/load_balancer.p4:243-255`](../p4src/load_balancer.p4#L243-L255) |
| DNAT | `set_server` changes VIP destination IP/port to backend DIP/8080 and rewrites destination MAC/egress port. | [`p4src/load_balancer.p4:154-167`](../p4src/load_balancer.p4#L154-L167) |
| Reverse SNAT | A backend response matching ingress port, backend source DIP, and source port 8080 restores the VIP source IP/port and VIP MAC. | [`p4src/load_balancer.p4:170-190`](../p4src/load_balancer.p4#L170-L190) |
| Direct-backend policy | Backend destination IPs are marked; TCP to a marked DIP on port 8080 is dropped unless the VIP path has already rewritten it. | [`p4src/load_balancer.p4:204-212`](../p4src/load_balancer.p4#L204-L212), [`p4src/load_balancer.p4:259-268`](../p4src/load_balancer.p4#L259-L268) |
| Checksums | IPv4 checksum is verified and recomputed. TCP translation uses incremental one's-complement adjustment for changed addresses/ports, not a generic payload recomputation. | [`p4src/load_balancer.p4:112-120`](../p4src/load_balancer.p4#L112-L120), [`p4src/load_balancer.p4:134-153`](../p4src/load_balancer.p4#L134-L153), [`p4src/load_balancer.p4:287-300`](../p4src/load_balancer.p4#L287-L300) |

## Managed P4Runtime state

**VERIFIED (source contract):** The controller permits exactly four tables and resolves numeric IDs and bit widths from compiler-produced P4Info rather than YAML or hard-coded numeric identifiers ([`controller/p4info.py:44-108`](../controller/p4info.py#L44-L108)). The source contract is:

| Table | Match fields | Direct actions | Source-declared size |
| --- | --- | --- | ---: |
| `MyIngress.bucket_to_server` | `meta.bucket` exact, 32 bit | `set_server(dip:32,dmac:48,port:9)`, `drop_default` | 256 |
| `MyIngress.reverse_nat` | ingress port, source DIP, TCP source port; all exact | `restore_vip(vip_mac:48)`, `NoAction` | 16 |
| `MyIngress.backend_ips` | destination DIP exact, 32 bit | `mark_backend_ip`, `NoAction` | 16 |
| `MyIngress.ipv4_forward_tbl` | destination IPv4 LPM, 32 bit | `forward_ipv4(dmac:48,port:9)`, `drop_default` | 64 |

The intended initial profile contains 192 bucket entries, three reverse-NAT entries, three backend-IP entries, and seven `/32` forwarding entries: **205 total** ([`controller/desired_state.py:39-77`](../controller/desired_state.py#L39-L77)). A compiler-generated P4Info document was not available in this local checkout for independent schema re-parsing; therefore the specific emitted P4Info IDs are **NOT RECORDED** here. The original inspected G1b/G2 runtime records bind a P4Info SHA-256; see [traceability](08-evidence-traceability.md).

## Control-plane lifecycle

```text
load compiler-bound identity → establish/reuse primary arbitration
  → check/install pipeline → verify pipeline identity → read actual state
  → plan INSERT/MODIFY/DELETE → journal PREPARED → Write
  → journal APPLIED (acknowledged only) → exact readback
  → CONFIRMED if canonical state equals desired; otherwise DEGRADED
```

**VERIFIED (source):** This sequence and duplicate-key protection are implemented by `Reconciler.reconcile` ([`controller/reconciler.py:27-123`](../controller/reconciler.py#L27-L123)). A Write acknowledgement alone is explicitly not proof of installed state.

## Health, failover, and controlled recovery

The policy uses a `probe` namespace request to `/health`, 500 ms cadence, 300 ms timeout, three failures/successes for transition, and a 2 s cooldown ([`config/controller.yaml`](../config/controller.yaml); [`controller/health.py:18-49`](../controller/health.py#L18-L49)). Only HTTP 200 is healthy.

**VERIFIED (source):** `reassign_failed_buckets` changes only entries that target non-UP backends and preserves all 192 keys; if none are UP, it retains all keys using `drop_default` ([`controller/desired_state.py:80-100`](../controller/desired_state.py#L80-L100)). Health recovery does not rebalance automatically. A separately invoked `reintegrate_recovered_backend` restores only the recovered backend's historical buckets and rejects unrelated changes ([`controller/desired_state.py:108-157`](../controller/desired_state.py#L108-L157)).
