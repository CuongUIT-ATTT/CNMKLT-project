# TC02 — Protected Reintegration with Exact 5-Tuple `flow_pin`

**Current status (2026-12-18):** Integrated on branch `main` of `/home/cuong/CNMKLT-project` via `p4src/load_balancer_case2.p4`, `controller/recovery_pin.py`, `tools/compile-case2-recovery.sh`, and `tools/run_g2_runtime_acceptance.py --protect-failback`. Runtime verified **`PASS`** in `final-report-evidence/v2/tc02-a0ec2d6c-result.json`.

**Scope:** Protects the explicitly registered test-cohort TCP flows held on surviving backends (`s1`, `s3`) while `s2` is down and across `s2` bucket restoration. This does not claim general-purpose conntrack for arbitrary unregistered traffic, crash survival for connections hosted on `s2` itself at failure time, or switch-restart state persistence.

## Mechanism

- `p4src/load_balancer_case2.p4` adds `MyIngress.flow_pin` (exact TCP 5-tuple match → `record_flow_pin(dip, dmac, port)`) evaluated before `MyIngress.bucket_to_server`.
- When `bucket_to_server` hits `set_server`, an active pin overrides the destination to the pinned survivor; when `bucket_to_server` hits `drop_default`, the drop still takes precedence (preserving fail-closed semantics).
- Unpinned new connections follow the restored `bucket_to_server` mapping and reach `s2`.
- `controller/recovery_pin.py` enforces two safety gates: (1) bucket restoration proceeds only after `s2` health is confirmed AND exact readback of all installed pins succeeds; (2) pin deletion proceeds only after held sockets are confirmed closed.

## Build and Offline Unit Tests (No Root / No Mininet)

```bash
cd /home/cuong/CNMKLT-project
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh
P4C=p4c-bm2-ss PYTHON="$PYTHON" bash tools/compile-case2-recovery.sh
.venv/bin/pytest -v tests/unit/test_case2_recovery_pin.py
```

## Live Runtime Execution

```bash
cd /home/cuong/CNMKLT-project
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --protect-failback \
  --p4info build/case2-recovery.p4info.txt \
  --pipeline-json build/case2-recovery.json \
  --manifest build/case2-recovery.manifest.json \
  --preflight artifacts/tc02-preflight.json \
  --artifact-dir artifacts/tc02-runtime --preflight-only && \
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --protect-failback \
  --p4info build/case2-recovery.p4info.txt \
  --pipeline-json build/case2-recovery.json \
  --manifest build/case2-recovery.manifest.json \
  --preflight artifacts/tc02-preflight.json \
  --artifact-dir artifacts/tc02-runtime --operator-approved-runtime
```

## Verified Runtime Evidence (`final-report-evidence/v2/tc02-a0ec2d6c-result.json`)

- **Failover (`s2` down):** detected in `1.040,97 ms`, `64` buckets moved / `128` unchanged in `38,96 ms`, `48/48` HTTP 200 to `s1`/`s3`, `0` packets on `lb-eth6` (`s2`).
- **Protected failback (`s2` restored):** `64` buckets restored / `128` unchanged in `146,38 ms`; both held survivor sockets (`c1:34001` on `s1` bucket `#79` and `c1:34006` on `s3` bucket `#190`) completed `6/6` HTTP 200 across `before` / split-request `crossing` / `after` with `0` reconnects and `0` client `TCP_INFO` retransmissions; `48/48` fresh unpinned flows reached all three backends (`s1=14`, `s2=13`, `s3=21`); pins removed and confirmed by readback; cleanup clean.
