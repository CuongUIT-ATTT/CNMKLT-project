# Runtime environment and version provenance

## Classification rule

This file records only facts present in historical result/receipt records. The current local CachyOS host is excluded as a substitute for the historical Ubuntu runtime environment.

## Historic environment fields

| Requested field | Classification | Retained fact | Evidence / limitation |
|---|---|---|---|
| Runtime operating system | PARTIALLY VERIFIED | Historical records identify the execution context as the controlled Ubuntu lab/worktree. | No retained `os-release` value or Ubuntu release number was found. Do not state a version. |
| Kernel version | NOT RECORDED | — | No retained kernel-release field. |
| CPU model/count | NOT RECORDED | — | No retained CPU inventory. |
| RAM | NOT RECORDED | — | No retained memory inventory. |
| Disk/storage | NOT RECORDED | — | No retained storage inventory. |
| Runtime Python | VERIFIED | Isolated runtime interpreter: Python `3.14.4 (main, Aug 20 2026, 10:41:58) [GCC 15.2.0]`. | `runtime_python.python` in the retained G1b result. This is a runtime interpreter fact, not a complete package lockfile. |
| Mininet Python modules | PARTIALLY VERIFIED | Runtime receipt gives module origins under `/usr/lib/python3/dist-packages/mininet/`. | Exact Mininet release/version is not recorded. |
| P4 compiler output | PARTIALLY VERIFIED | P4Info SHA-256 `d40505bcb17dba2d7c2a8d7fd3c082872ba53423c0bc252319c742827ff73b17`; BMv2 JSON SHA-256 `192706812d9b8f66310bf52d6c39d785487dacd35667169bcbd670c51783a3f4`; preflight P4Info contract `PASS`. | The output identities are retained, while compiler version and raw compiler log/output are NOT RECORDED. |
| BMv2 version | NOT RECORDED | BMv2 JSON identity is bound by SHA-256 above. | No `simple_switch_grpc` version field. |
| Mininet version | NOT RECORDED | Module origins retained. | No release/version field. |
| P4Runtime / PI version | NOT RECORDED | P4Runtime provisioning and readback results are retained. | No package-version field. |
| tcpdump version | NOT RECORDED | tcpdump command results are embedded in selected runtime records. | No version field. |
| Source commit / revision | NOT RECORDED | — | Do not infer Git commit from the current checkout. |
| Source manifest identity | VERIFIED | Source manifest SHA-256 `329a6ae31af371ab7f221fe71bbb13c7847e6859e0635111765657a446b426b8`. | `receipt.artifact_sha256.manifest` in G1b/G2 result. |
| Controller configuration identity | VERIFIED | SHA-256 `b09b9820c544f71a4c1888c2ca78e43c1a5bd6fe0c810b9f2fb618ad52e6dd29`. | `receipt.artifact_sha256.controller_config` in G1b/G2 result. |
| Controller source-file identities | VERIFIED | Per-file SHA-256 mapping retained in G1b/G2 receipts. | Supports receipt-bound source identity; does not reconstruct a commit id. |

## Local records are not historical runtime environment records

The local `artifacts/environment.json` describes a different host and is `BLOCKED` for P4C/BMv2/Mininet/P4Runtime runtime capability. It must be used only to explain local G0/G1a blocking, never as the environment for the final G1b/G2 run.

## Reproducibility implication

The retained evidence permits integrity checking of the reported runtime results and their bound pipeline/config/source identifiers. It does **not** permit a full independent environment rebuild from exact OS, toolchain or hardware parameters. Therefore the report must avoid resource, benchmark, or platform-equivalence conclusions.
