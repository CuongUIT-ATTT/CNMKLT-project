# Case 2: protected reintegration, controlled lab variant

**Scope:** Only the exact test-cohort flows explicitly registered while s2 is down
are protected through s2 reintegration. This is not a solution for arbitrary
live TCP traffic, raw packet-loss absence, the immediate s2 crash, a second
survivor crash, a switch restart, or uncontrolled source-port reuse. Baseline
worktree, deployed :8090, and its stored evidence are untouched.

The switch matches each protected TCP connection by exact TCP 5-tuple. The
overlay records the pinned survivor; the normal bucket table still runs, so
an explicit DROP bucket takes priority. For an ordinary (unpinned) connection,
the bucket action uses the current allocation. The controlled runner installs
and reads back the two pins before the test generator opens those sockets, then
holds them on s1 and s3. When s2 is healthy, reconciliation restores the 64
original buckets only if the complete pin readback is still exact. There is
no transparent TCP reconnect or retry. It sends the first half of an HTTP
request on each old socket, waits for its TCP acknowledgment before the update, and completes it on the same
socket afterward, followed by another request. Fresh unpinned VIP traffic must
reach s2. After successful verification, the runner closes the held sockets
before removing pins and confirms removal by readback. On any failure, cleanup
is bounded to the controlled runtime.

To compile and verify the opt-in variant without Mininet or sudo:
shell: source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh
shell: bash tools/compile-case2-recovery.sh

To run only after approving privileged lab changes and confirming no overlap
with other cases, use the existing G2 safety flow with the explicit variant:
shell: sudo "$PYTHON" -I tools/run_g2_runtime_acceptance.py --protect-failback --p4info build/case2-recovery.p4info.txt --pipeline-json build/case2-recovery.json --manifest build/case2-recovery.manifest.json --preflight-only
shell: sudo "$PYTHON" -I tools/run_g2_runtime_acceptance.py --protect-failback --p4info build/case2-recovery.p4info.txt --pipeline-json build/case2-recovery.json --manifest build/case2-recovery.manifest.json --operator-approved-runtime

Look under cases / G2-03 / protection in the fresh result.json. Expected:
two held survivor sockets, six HTTP 200 responses, zero request errors and zero
reconnects, zero client TCP retransmissions (Linux TCP_INFO delta; not a reverse-path packet-loss proof), correct backend IDs before/during/after, 64 restored buckets,
and independent fresh unpinned flows reaching s2. If these requirements are not
all proven by a completed runtime, do not mark Case 2 PASS.
