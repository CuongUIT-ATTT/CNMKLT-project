# TC03 (All Backends Down — Fail-Closed) & TC04 (Scale-Out to 4th Backend `s4`)

**Current status (2026-12-18):** Both `TC03` and `TC04` are integrated on branch `main` of `/home/cuong/CNMKLT-project`, covered by offline unit tests, and verified by completed privileged Mininet/BMv2 runs with archived evidence in `final-report-evidence/v2/`.

## Offline Verification (No Root / No Mininet)

```bash
cd /home/cuong/CNMKLT-project
.venv/bin/pytest -v tests/unit/test_acceptance_v2_cases34.py \
                    tests/unit/test_tc03_runtime_worker.py \
                    tests/unit/test_tc04_standalone.py
```

Offline dry-runs verify table planning, update ordering, and observation-gate assertions only; runtime status is established exclusively by live Mininet/BMv2 execution.

## TC03 — All Three Data Backends Down (`fail-closed`)

- **Runner:** `tools/run_g2_runtime_acceptance.py --exercise-tc03` (worker: `tools/acceptance_v2/tc03_runtime.py`).
- **Pipeline:** Standard 4-table `build/load_balancer.json` (`SHA-256: 559cf063...`).
- **Procedure & Gate:**
  1. Start from confirmed healthy 3-backend `64/64/64` baseline (`205` entries).
  2. Stop only the lab-owned `backend_data` processes on `s1`, `s2`, `s3`; observe 3 consecutive `HTTP 503` health failures per backend.
  3. Write explicit `MyIngress.drop_default` on all `192/192` buckets and confirm via P4Runtime readback without mutating other tables.
  4. Capture simultaneously on `lb-eth1` (ingress) and `lb-eth5/6/7` (backend egress) while sending 3 bounded VIP probes (`source_port` `32200`, `32201`, `32202`).
- **Verified Runtime Result (`final-report-evidence/v2/tc03-05f945ce-result.json`):** **`PASS`**
  - Readback: `192/192` explicit `drop_default` actions.
  - PCAP ingress (`lb-eth1`): `3` matching packets (`32200: 1`, `32201: 1`, `32202: 1`).
  - PCAP egress (`lb-eth5/6/7`): `s1 = 0`, `s2 = 0`, `s3 = 0` (`24-byte` empty PCAP headers).
  - Client VIP probes: `0` HTTP 200 responses, `3/3` expected timeouts (`curl exit 28`); cleanup clean.

## TC04 — Horizontal Scale-Out to 4th Backend (`s4` on Port 8)

- **Runner:** `tools/run_tc04_runtime_acceptance.py` (worker: `tools/acceptance_v2/tc04_runtime.py`, planner: `tools/acceptance_v2/cases34.py`).
- **Pipeline:** Unmodified 4-table `build/load_balancer.json` (`SHA-256: 559cf063...`) on an isolated 8-port topology (`s4 = 10.0.0.14`, MAC `02:00:00:00:00:14`, port `8` / `lb-eth8`).
- **Procedure & Gate:**
  1. Confirm 3-backend `64/64/64` baseline traffic (`18` baseline flows to `s1/s2/s3` only).
  2. Stage `s4` prerequisite entries (`backend_ips`, `ipv4_forward_tbl`, `reverse_nat` → `208` total entries while buckets remain `64/64/64`).
  3. Confirm `s4` health (`3/3` HTTP 200 from `probe`), local data service `s4:8080`, and `0` open pre-cutover sockets (`drained cutover`).
  4. Reassign exactly `48` buckets (`16` each from `s1`, `s2`, `s3`) while leaving `144` buckets untouched → final `48/48/48/48` (`208` entries).
  5. Sample `48` fresh VIP flows across all four backends and prove bidirectional DNAT/Reverse SNAT on the same 5-tuple via `lb-eth1` and `lb-eth8` PCAPs.
- **Verified Runtime Result (`final-report-evidence/v2/tc04-9693ed06-result.json`):** **`PASS`**
  - Prerequisites readback: `208` entries; `s4` health `[200, 200, 200]`; drained sockets `0`.
  - Bucket cutover: `48` changed (`16` each from `s1`/`s2`/`s3`), `144` unchanged; final `48/48/48/48`.
  - Fresh VIP flows: `48/48` HTTP 200 (`s1=18`, `s2=6`, `s3=12`, `s4=12`).
  - Same-flow NAT proof (`c1:33203`): `4/4` verified across `lb-eth1` and `lb-eth8`; cleanup clean.
