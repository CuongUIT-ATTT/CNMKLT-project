# 05 — G2 results

## Evidence basis

**VERIFIED:** The original final G2 result at `artifacts/g2-runtime/136c55e2d6b1464cbf976abbe3e061d8/result.json` was retrieved read-only from the Ubuntu experiment checkout. It has `run_id` `136c55e2d6b1464cbf976abbe3e061d8`, overall `status` `PASS`, and runtime window `2026-11-08T16:53:29.528398+00:00` to `2026-11-08T16:53:40.447088+00:00`. Its SHA-256 and exact field map appear in [08-evidence-traceability.md](08-evidence-traceability.md). The case map is `G2-01=PASS`, `G2-02=PASS`, `G2-03=PASS`, `G2-04=DEFERRED`.

## G2-01 — healthy independent-flow distribution

| Measure | Value | Confidence |
| --- | ---: | --- |
| Exact initial P4Runtime bucket map | s1=64, s2=64, s3=64 | **VERIFIED** (`initial_bucket_snapshot.allocation_by_dip`) |
| Fresh VIP flows | 48 | **VERIFIED** (`cases.G2-01.flows.successful`) |
| Successful responses from s1 / s2 / s3 | 14 / 14 / 20 | **VERIFIED** (`cases.G2-01.flows.distribution`) |
| Observed s1 / s2 / s3 share | 29.17% / 29.17% / 41.67% | **DERIVED:** 14/48, 14/48, 20/48 |
| Result | PASS | **VERIFIED** (`cases.G2-01.status`) |

The runner uses independent HTTP requests with non-overlapping explicit source ports ([`tools/run_g2_runtime_acceptance.py:194-223`](../tools/run_g2_runtime_acceptance.py#L194-L223)). The 64/64/64 state is a deterministic bucket allocation; the 14/14/20 sample is an independent measurement and is not expected to be exactly equal.

## G2-02 — health-driven selective s2 failover

| Measure | Value | Confidence |
| --- | --- | --- |
| s2 data-service stop (`t0`) | 2026-11-08T16:53:34.653992+00:00 | **VERIFIED** |
| DOWN transition (`t1`) | 2026-11-08T16:53:35.694269+00:00 | **VERIFIED** |
| Probe context | `probe` / `10.0.0.50` → `http://10.0.0.12/health`, HTTP 503 | **VERIFIED** (`t1_down`) |
| Exact-readback confirmation (`t2`) | 2026-11-08T16:53:35.733723+00:00; 205 entries | **VERIFIED** |
| First successful post-failover new flow (`t3`) | 2026-11-08T16:53:35.886333+00:00, backend s1 | **VERIFIED** |
| Changed / unchanged bucket IDs | 64 / 128 | **VERIFIED** (`bucket_diff`) |
| Confirmed allocation after remap | s1=96, s2=0, s3=96 | **VERIFIED** (`bucket_snapshot.allocation_by_dip`) |
| Successful fresh flows | 48; s1=21, s2=0, s3=27 | **VERIFIED** (`flows`) |
| Result | PASS | **VERIFIED** |

**DERIVED timing (event deltas, not a performance benchmark):** `t1-t0 = 1.040277 s`; `t2-t1 = 0.039454 s`; `t2-t0 = 1.079731 s`; `t3-t2 = 0.152610 s`.

The record establishes behaviour for **new flows after confirmed remap**. It does not demonstrate migration or continuity of an already established TCP connection.

## G2-03 — recovery and explicit reintegration

| Measure | Value | Confidence |
| --- | --- | --- |
| s2 data restart (`t4`) | 2026-11-08T16:53:38.011146+00:00 | **VERIFIED** |
| UP transition (`t5`) | 2026-11-08T16:53:39.266614+00:00; HTTP 200 from probe context | **VERIFIED** |
| Reintegration confirmation (`t6`) | 2026-11-08T16:53:39.310458+00:00; 205 entries | **VERIFIED** |
| Health-only map | Exactly equal to the failover map | **VERIFIED** (`health_only_snapshot`) |
| Reintegration changed / unchanged buckets | 64 / 128 | **VERIFIED** (`reintegration_diff`) |
| Final allocation | s1=64, s2=64, s3=64 | **VERIFIED** |
| Successful fresh flows | 48; s1=14, s2=14, s3=20 | **VERIFIED** |
| Result | PASS | **VERIFIED** |

**DERIVED timing:** `t5-t4 = 1.255468 s`; `t6-t5 = 0.043844 s`; `t6-t4 = 1.299312 s`. Health recovery itself did not rewrite the map; the separately recorded controlled-reintegration step restored only historical s2 buckets, consistent with [`controller/desired_state.py:108-157`](../controller/desired_state.py#L108-L157).

## G2-04 and post-run safety

`G2-04` is **VERIFIED as DEFERRED**, with no all-backends-down experiment result. It is not a failed case and must not be counted as a PASS.

**VERIFIED (original result):** post-traffic readback has 205 entries. Targeted cleanup reports empty arrays for cleanup errors, lingering capture PIDs, interfaces, service PIDs, and switches. Protected OVS comparison is `PASS`; its before and after SHA-256 are identical:

```text
5b26836be66399ae0054f92a085e368c280110a52bf4f9355411e455d70bd52c
```

The protected bridge set was `s1`, `s2`, `s3`, and `s4` before and after. This establishes the runner's recorded non-interference result for that experiment, not a broad host-security guarantee.
