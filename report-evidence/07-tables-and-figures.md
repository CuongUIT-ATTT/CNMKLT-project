# 07 — Report-ready tables and figure specifications

This file provides reproducible figure specifications rather than rendered images. Every chart must cite the raw artifact field and preserve the confidence distinction below.

## Table A — Fixed identities

| Role | Name | IP | MAC | BMv2 port |
| --- | --- | --- | --- | ---: |
| Client | c1 | 10.0.0.1 | 02:00:00:00:00:01 | 1 |
| Client | c2 | 10.0.0.2 | 02:00:00:00:00:02 | 2 |
| Client | c3 | 10.0.0.3 | 02:00:00:00:00:03 | 3 |
| Health probe | probe | 10.0.0.50 | 02:00:00:00:00:50 | 4 |
| Backend | s1 | 10.0.0.11 | 02:00:00:00:00:11 | 5 |
| Backend | s2 | 10.0.0.12 | 02:00:00:00:00:12 | 6 |
| Backend | s3 | 10.0.0.13 | 02:00:00:00:00:13 | 7 |
| Virtual IP | VIP | 10.0.0.100 | 02:00:00:00:00:64 | — |

**VERIFIED:** [`config/addresses.yaml`](../config/addresses.yaml), [`config/ports.yaml`](../config/ports.yaml).

## Table B — G2 state and new-flow observations

| Phase | Bucket map (s1/s2/s3) | Changed buckets | Successful new flows | Response distribution | Status |
| --- | --- | ---: | ---: | --- | --- |
| G2-01 healthy | 64 / 64 / 64 | — | 48 | 14 / 14 / 20 | PASS |
| G2-02 failover | 96 / 0 / 96 | 64 | 48 | 21 / 0 / 27 | PASS |
| G2-03 reintegration | 64 / 64 / 64 | 64 | 48 | 14 / 14 / 20 | PASS |
| G2-04 all-down | — | — | — | — | DEFERRED |

**VERIFIED:** original G2 `artifacts/g2-runtime/136c55e2d6b1464cbf976abbe3e061d8/result.json`: `cases.*.bucket_snapshot`, `bucket_diff`/`reintegration_diff`, `flows`, `status`. Bucket maps and observed responses must remain separate columns.

## Table C — G2 timing event deltas

| Interval | Formula | Value (s) | Interpretation |
| --- | --- | ---: | --- |
| Failure detection | t1 DOWN − t0 stop | 1.040277 | Health-policy and runner event interval, not universal failover latency. |
| Readback after detection | t2 confirmed − t1 DOWN | 0.039454 | Reconciliation/readback interval in this run. |
| Stop to confirmed map | t2 − t0 | 1.079731 | End-to-end timestamp delta in this run. |
| First recorded post-failover flow | t3 − t2 | 0.152610 | First sampled successful new request after confirmation. |
| Recovery detection | t5 UP − t4 restart | 1.255468 | Health-policy and runner event interval. |
| Explicit reintegration | t6 confirmed − t5 UP | 0.043844 | Explicit operation/readback interval. |
| Restart to confirmed reintegration | t6 − t4 | 1.299312 | End-to-end timestamp delta in this run. |

All values are **DERIVED** from the verified ISO-8601 timestamps in [G2 results](05-g2-results.md). Do not label them throughput, SLA, p95/p99, or general latency.

## Figure specifications

### Figure 1 — Controlled topology diagram

- **Form:** directed network diagram.
- **Nodes:** c1/c2/c3; probe; `lb`; s1/s2/s3; controller.
- **Edges:** c1/c2/c3/probe/s1/s2/s3 to `lb`, labeled BMv2 ports 1–7; controller to lb labeled P4Runtime/gRPC.
- **Source:** [`config/ports.yaml`](../config/ports.yaml), [`config/addresses.yaml`](../config/addresses.yaml), [`topology/mininet_topology.py`](../topology/mininet_topology.py).
- **Caption:** *Controlled seven-port BMv2/Mininet topology; static identities and port assignments.*

### Figure 2 — VIP translation sequence

- **Form:** sequence diagram.
- **Steps:** client `VIP:80` request → CRC16 five-tuple bucket → `set_server(DIP,DMAC,port)` → backend `DIP:8080` → `restore_vip(VIP MAC)` response → client observes `VIP:80`.
- **Source:** [`p4src/load_balancer.p4:154-190`](../p4src/load_balancer.p4#L154-L190), [`p4src/load_balancer.p4:243-268`](../p4src/load_balancer.p4#L243-L268).
- **Caption qualification:** *Fixed-topology NAT, not per-flow connection tracking.*

### Figure 3 — G2 bucket map and response distribution

- **Form:** paired grouped bar charts, not a stacked single chart.
- **Panel A:** deterministic bucket targets for G2-01/02/03: (64,64,64), (96,0,96), (64,64,64).
- **Panel B:** observed successful response counts: (14,14,20), (21,0,27), (14,14,20).
- **Raw fields:** original G2 `cases.G2-01/G2-02/G2-03.bucket_snapshot.allocation_by_dip` and `.flows.distribution` in the artifact cited above.
- **Caption:** *Programmed bucket allocation and independently sampled new-flow outcomes must not be conflated.*

### Figure 4 — Failure/recovery event timeline

- **Form:** time axis with t0 through t6.
- **Events:** s2 data stop, DOWN, confirmed failover map, first new flow, s2 restart, UP, confirmed explicit reintegration.
- **Raw fields:** original G2 `cases.G2-02.timestamps`, `cases.G2-03.timestamps` in `artifacts/g2-runtime/136c55e2d6b1464cbf976abbe3e061d8/result.json`.
- **Caption:** *Recorded runner timestamps; displayed intervals are event deltas, not latency percentiles.*

### Figure 5 — Reconciliation assurance workflow

- **Form:** flowchart: arbitration → pipeline identity → readback → delta → write → readback → confirmed/degraded.
- **Source:** [`controller/reconciler.py:79-123`](../controller/reconciler.py#L79-L123).
- **Caption:** *A successful write is insufficient; exact managed-state readback is the confirmation gate.*
