# G2 results and event timeline

## Primary runtime record

| Field | Value |
|---|---|
| Run ID | `136c55e2d6b1464cbf976abbe3e061d8` |
| Overall status | `PASS` |
| Window | `2026-11-08T16:53:29.528398+00:00` to `2026-11-08T16:53:40.447088+00:00` |
| Result member SHA-256 | `1cb33844d88ce4331eba75ec5ef152b1a8cb0f91f403a91bf4d1c0deef370231` |
| Journal member SHA-256 | `f79f64a4a18820189f9c9358a3ada14f2f56c17641692b5ff171a46a9af5958a` |
| Pipeline identities | P4Info `d40505bcb17dba2d7c2a8d7fd3c082872ba53423c0bc252319c742827ff73b17`; BMv2 JSON `192706812d9b8f66310bf52d6c39d785487dacd35667169bcbd670c51783a3f4`; device `1` |

## Case status and readback facts

| Case | Status | Direct result fields | VERIFIED result |
|---|---|---|---|
| G2-01 | PASS | `initial_bucket_snapshot`, `cases.G2-01.flows` | Initial allocation `64/64/64`; 48 successful fresh flows observed as `14/14/20`. |
| G2-02 | PASS | `cases.G2-02.bucket_diff`, `.bucket_snapshot`, `.health_events`, `.timestamps`, `.flows` | After s2 DOWN: exactly 64 bucket IDs changed, 128 unchanged; allocation `96/0/96`; 48 successful fresh flows `21/0/27`. |
| G2-03 | PASS | `cases.G2-03.health_only_snapshot`, `.reintegration_diff`, `.bucket_snapshot`, `.timestamps`, `.flows` | Health-only map equals failover map; explicit reintegration changed 64 buckets, retained 128; allocation restored `64/64/64`; flows `14/14/20`. |
| G2-04 | DEFERRED | `cases.G2-04.status`, `.reason` | No all-backends-down runtime result. Do not count as PASS or failure. |

`post_traffic_readback_entries=205` is retained. Cleanup arrays are empty; protected OVS comparison is `PASS` with unchanged digest `5b26836be66399ae0054f92a085e368c280110a52bf4f9355411e455d70bd52c` for `s1`–`s4`.

## Original event timeline

| Marker | Timestamp (UTC) | Event | Derived delta |
|---|---|---|---|
| t0 | `2026-11-08T16:53:34.653992+00:00` | s2 data service stopped | — |
| t1 | `2026-11-08T16:53:35.694269+00:00` | Health state transitioned DOWN; probe from `10.0.0.50` to `http://10.0.0.12/health` observed HTTP 503 | t1−t0 = `1.040277 s` |
| t2 | `2026-11-08T16:53:35.733723+00:00` | Post-failover exact readback confirmed 205 entries | t2−t1 = `0.039454 s`; t2−t0 = `1.079731 s` |
| t3 | `2026-11-08T16:53:35.886333+00:00` | First successful fresh post-failover flow; selected s1 | t3−t2 = `0.152610 s` |
| t4 | `2026-11-08T16:53:38.011146+00:00` | s2 data service restarted | — |
| t5 | `2026-11-08T16:53:39.266614+00:00` | Health state transitioned UP; probe observed HTTP 200 | t5−t4 = `1.255468 s` |
| t6 | `2026-11-08T16:53:39.310458+00:00` | Controlled reintegration exact readback confirmed 205 entries | t6−t5 = `0.043844 s`; t6−t4 = `1.299312 s` |

The deltas are arithmetic differences between runner event timestamps. They are **not** SLA measurements, throughput, latency distributions, p50/p95/p99 values, or a benchmark.

## Scope boundary

The runner’s flow samples are explicitly new HTTP requests with distinct source ports. The evidence supports functional behaviour for **fresh flows after confirmed map state**. It does not demonstrate migration, continuity or resilience of already-established TCP sessions whose assigned bucket is remapped.
