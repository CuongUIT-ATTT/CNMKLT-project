# Source and configuration provenance

## Bound runtime identities

The retained G1b and G2 records bind the following common identities:

| Item | SHA-256 | Classification |
|---|---|---|
| P4Info | `d40505bcb17dba2d7c2a8d7fd3c082872ba53423c0bc252319c742827ff73b17` | VERIFIED |
| BMv2 JSON | `192706812d9b8f66310bf52d6c39d785487dacd35667169bcbd670c51783a3f4` | VERIFIED |
| Controller configuration | `b09b9820c544f71a4c1888c2ca78e43c1a5bd6fe0c810b9f2fb618ad52e6dd29` | VERIFIED |
| Source manifest | `329a6ae31af371ab7f221fe71bbb13c7847e6859e0635111765657a446b426b8` | VERIFIED |
| G1b result | `408dc3ac31f62639e3e16615518fa98e6d6bd3efcb1b262b1875c558051d8045` | VERIFIED |
| G2 result | `1cb33844d88ce4331eba75ec5ef152b1a8cb0f91f403a91bf4d1c0deef370231` | VERIFIED |

## Source-level facts used only as implementation provenance

| Area | Current source location | Runtime distinction |
|---|---|---|
| P4 constants, DNAT, reverse SNAT, direct-DIP guard, checksum model | [`p4src/load_balancer.p4`](../p4src/load_balancer.p4) | Source declares behaviour; G1b capture supplies one runtime transaction observation. |
| Address/MAC/service identities | [`config/addresses.yaml`](../config/addresses.yaml) | Configuration fact; runtime status requires an artifact. |
| Device and port mapping | [`config/ports.yaml`](../config/ports.yaml) | Configuration fact; G1a topology result supports the retained lab topology. |
| Bucket policy | [`config/buckets.yaml`](../config/buckets.yaml) | Source/configuration fact; G2 readback supports recorded allocations. |
| Health thresholds and cooldown | [`config/controller.yaml`](../config/controller.yaml) | Policy fact; G2 retains actual DOWN/UP events for one run. |
| Desired state/failover/reintegration | [`controller/desired_state.py`](../controller/desired_state.py) | Source semantics; G2 supports the recorded selective-remap outcome. |
| Readback confirmation | [`controller/reconciler.py`](../controller/reconciler.py) | Source semantics; G1b/G2 journals/results support recorded confirmed outcomes. |
| Health state machine | [`controller/health.py`](../controller/health.py) | Source semantics; retained G2 events support one runtime transition sequence. |
| Runtime runner contracts | [`tools/run_g1a_runtime_acceptance.py`](../tools/run_g1a_runtime_acceptance.py), [`tools/run_g1b_runtime_acceptance.py`](../tools/run_g1b_runtime_acceptance.py), [`tools/run_g2_runtime_acceptance.py`](../tools/run_g2_runtime_acceptance.py) | Test method definition; outcome remains in the result artifacts. |

## Revision caveat

A historical Git commit identifier was **not retained** in the accessible result/package inputs. The source manifest and per-controller-file receipt hashes provide identity binding, but must not be represented as a Git commit. Current repository history is not substituted for historical runtime revision evidence.

## Canonical portable package

`../report-evidence-package.zip` is the canonical retained delivery package used by this audit. It has 51 members, passes ZIP structural validation, includes `manifest.json` / `manifest.md`, and has SHA-256 `83d5295d4d88aa82387f4f9bf11b68258f2cf0b48da3551615ecbc22a49a17a9`.
