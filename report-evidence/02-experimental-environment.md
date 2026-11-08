# 02 — Experimental environment

## Logical lab configuration

| Item | Value | Confidence and source |
| --- | --- | --- |
| Switch | `lb`, P4Runtime device ID 1 | **VERIFIED:** [`config/ports.yaml`](../config/ports.yaml) |
| Data plane | P4_16 / v1model / BMv2 `simple_switch_grpc` | **VERIFIED (source intent):** [`p4src/load_balancer.p4`](../p4src/load_balancer.p4), [`topology/switch_launcher.py`](../topology/switch_launcher.py) |
| VIP | `10.0.0.100`, MAC `02:00:00:00:00:64`, TCP 80 | **VERIFIED:** [`config/addresses.yaml`](../config/addresses.yaml), [`config/pipeline_contract.yaml`](../config/pipeline_contract.yaml) |
| Backends | `s1=10.0.0.11`, `s2=10.0.0.12`, `s3=10.0.0.13`; data TCP 8080 | **VERIFIED:** [`config/addresses.yaml`](../config/addresses.yaml), [`config/pipeline_contract.yaml`](../config/pipeline_contract.yaml) |
| Health | `probe` (`10.0.0.50`) queries backend `/health` on TCP 80 | **VERIFIED:** [`config/addresses.yaml`](../config/addresses.yaml), [`config/controller.yaml`](../config/controller.yaml) |
| Bucket policy | 192 buckets; round-robin declared order `s1,s2,s3`; initial 64/64/64 | **VERIFIED:** [`config/buckets.yaml`](../config/buckets.yaml) |
| Host ports | c1/c2/c3/probe/s1/s2/s3 map to 1/2/3/4/5/6/7 | **VERIFIED:** [`config/ports.yaml`](../config/ports.yaml) |

## Reproducibility controls

**VERIFIED (source):** The G1b/G2 runners require operator acknowledgement, root plus `CAP_NET_ADMIN`, a fresh short-lived preflight receipt, a compiler/P4Info/manifest identity check, collision revalidation, and protected-OVS baseline comparison before topology creation ([`tools/run_g1b_runtime_acceptance.py:87-174`](../tools/run_g1b_runtime_acceptance.py#L87-L174); [`tools/run_g2_runtime_acceptance.py:108-171`](../tools/run_g2_runtime_acceptance.py#L108-L171)). Receipt consumption uses exclusive file creation, which prevents reuse.

**VERIFIED (original G1b and G2 records):** The inspected final G1b and G2 results bind the following identical identifiers:

| Bound item | SHA-256 |
| --- | --- |
| P4Info | `d40505bcb17dba2d7c2a8d7fd3c082872ba53423c0bc252319c742827ff73b17` |
| BMv2 JSON | `192706812d9b8f66310bf52d6c39d785487dacd35667169bcbd670c51783a3f4` |
| Controller configuration | `b09b9820c544f71a4c1888c2ca78e43c1a5bd6fe0c810b9f2fb618ad52e6dd29` |
| Source manifest | `329a6ae31af371ab7f221fe71bbb13c7847e6859e0635111765657a446b426b8` |

Both inspected results report `pipeline.device_id` as `1`. The complete original-result digests and artifact locators are recorded in [08-evidence-traceability.md](08-evidence-traceability.md).

## Toolchain and host evidence

- **NOT RECORDED:** exact OS release, kernel, CPU model/count, RAM, disk, BMv2 version, p4c version, PI version, Mininet version, tcpdump version, Python package versions, and system load for the final live G1b/G2 run are not present in the locally accessible final-report inputs.
- **VERIFIED (local environment only):** [`artifacts/environment.json`](../artifacts/environment.json) records `BLOCKED` for the local non-privileged environment. It must not be substituted for the Ubuntu experiment host.
- **NOT RECORDED:** interface link speed, queue settings, offload state during the final runtime, and synchronization/clock-error characterization.

These omissions preclude claims about throughput, latency, CPU/RAM efficiency, hardware equivalence, or comparison with external systems.

## Experiment boundary

The G2 runner limits sampled independent flows to 96 total and defaults to 16 per client ([`tools/run_g2_runtime_acceptance.py:70-73`](../tools/run_g2_runtime_acceptance.py#L70-L73), [`tools/run_g2_runtime_acceptance.py:194-223`](../tools/run_g2_runtime_acceptance.py#L194-L223)). The reported 48-flow cases are therefore controlled functional samples, not performance benchmarks.
