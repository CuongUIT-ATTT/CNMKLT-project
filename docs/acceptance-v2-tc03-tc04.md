# TC03 - all three data backends down; TC04 - add a fourth backend

These are separate, bounded acceptance cases. The offline plan verifies table
structure and sequencing against fake P4Runtime readback; it never starts or
configures a lab, sends packets, launches Mininet, or performs privileged work.
Neither case currently has runtime evidence from this v2 plan.

## Safe offline verification

From the project root on Ubuntu with the project venv and an existing compiler artifact:

    .venv/bin/python -I -m unittest discover -s tests -t . -p test_acceptance_v2_cases34.py -v
    /opt/p4-lab/toolchains/p4-2025-jun-01/venv/bin/python -I tools/acceptance_v2/cases34.py

The offline JSON deliberately reports runtime_status=NOT_RUN. Do not equate dry-run
with a switch, throughput or traffic PASS. Do not count Case 3 expected denials
as successful requests.

## TC03 - all s1/s2/s3 down

1. Use a fresh owner-approved isolated lab and a confirmed healthy 192-bucket map.
   Record initial per-backend HTTP health, VIP success, and separate capture points
   at the client's switch ingress and every backend switch egress.
2. Stop only the three project-owned data services (not their independent health
   services, demo HTTP, or host system networking). Confirm consecutive failures
   for each backend according to the actual health policy.
3. Write the explicit drop action on every bucket; require all 192 observed in
   P4Runtime readback and no changes on any other table.
4. Send a small, bounded batch of fresh VIP probes from the lab. Count matching
   ingress packets, matching egress packets by backend, successful application
   responses and unexpected application responses. Capture after the readback
   and correlate the VIP probes by 5-tuple. PASS requires observed ingress,
   zero matching backend egress, and zero VIP application responses. A timeout
   alone is not proof: the packet might be missing even before the switch.
5. Record cleanup and restore the standalone lab's baseline. This policy is
   silent fail-closed; it does not synthesize HTTP 503 for client VIP requests.

Do not use the previous runtime flag as proof: legacy G2 still marks its optional
all-down phase DEFERRED, even with --exercise-all-down. The separate bounded
worker tools/acceptance_v2/tc03_runtime.py is available to a new receipt-bound
TC03 mode; it has not been run against a privileged lab as of this note.

## TC04 - scale out to s4 with exactly 48 changed mappings

1. Build a separate 8-port topology profile from expanded_config(); keep the
   canonical 7-port YAML and historical tests intact. A fresh isolated lab can
   wire port 8 in advance as an unadvertised spare. s4 = 10.0.0.14, MAC
   02:00:00:00:00:14, backend data TCP 8080 and health HTTP 80. Existing host
   neighbours include s4; s4 has only its lab switch link. The baseline switch
   still carries only s1/s2/s3 buckets until activation. The ordinary config
   loader deliberately rejects port 8 and should not be loosened for old cases.
   The existing start_backend.sh and stop_backend.sh also whitelist s1/s2/s3;
   a runtime variant must stage verified s4 lifecycle and cleanup separately.
2. Confirm link, static neighbour and s4 data-service readiness. Stage its
   backend-IP guard, route and reverse NAT entries, then read back exactly
   those entries while retaining the old 64/64/64 map (208 entries total).
   Confirm the probe can see three consecutive HTTP 200 from s4 and that
   backend-local data is responding. No bucket should select s4 at this stage.
3. Protect affected established flows by a verified pinning or bounded drain
   gate, then change only 16 old buckets from each of s1/s2/s3 to s4. Existing
   compiled P4Info capacities are checked offline; the VIP and hash modulus
   stay the same. Read back 48/48/48/48 and confirm 144 unchanged.
4. Fresh VIP flow sampling must reach all four backends. Capture the s4 data
   path to verify forward DNAT to 10.0.0.14:8080 and the reverse restore to the
   VIP. Clear stopped/shared resources only via existing owner-approved lab
   cleanup. No guarantee is made for switching existing connections across
   servers, or that equal buckets produce exactly equal measured traffic.

The offline evidence-gate functions consume collected observations. TC04 does
not have an integrated privileged runtime and remains NOT_RUN. Both runtime
modes need a fresh dedicated isolated lab and operator authorization per the
existing runbook.
