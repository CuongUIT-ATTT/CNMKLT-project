# 09 — Missing information and limitations

## Material that must be obtained before a fully auditable final report

| Needed item | Current state | Why it matters |
| --- | --- | --- |
| Full archived copies of G1b/G2 bundles in this local repository | Original `result.json` files and selected G1b packet/journal summaries were inspected remotely; bundles were not copied into the repository | Needed if an offline examiner must reproduce every referenced artifact without Ubuntu access. |
| G2 preflight/consumption JSON and individual PCAP hashes/files | Original G2 `result.json` was retrieved and its receipt fields inspected; separate auxiliary files were not downloaded | Needed for a full file-by-file archival manifest. |
| Compiler-produced `.p4info` and BMv2 JSON | Result hashes verified; raw compiler outputs were not copied locally | Needed to independently list emitted numeric IDs/table schema and rerun contract validation. |
| Exact Ubuntu versions and host specifications | **NOT RECORDED** | Required for reproducibility and any resource/performance discussion. |
| Full unit-test command output and revision identifier | **NOT RECORDED** | Needed to present an execution date, test count, and exact source revision. |
| Screenshots/figure images | **NOT RECORDED** | This package provides figure specifications only. |
| Academic literature/citations | **NOT RECORDED** | No literature search was performed; do not fabricate citations. |

## Explicit non-results

- **G2-04 all backends down:** **DEFERRED.** The source implements a capability for 192 explicit `drop_default` entries when no backend is UP ([`controller/desired_state.py:80-100`](../controller/desired_state.py#L80-L100)), but no all-down runtime experiment was reported.
- **G3 performance:** **NOT PERFORMED.** There is no benchmark dataset for throughput, latency, loss, CPU, RAM, or percentile claims.
- **Established-flow behaviour:** **NOT DEMONSTRATED.** The design is not general connection tracking and affected bucket remaps may interrupt TCP flows ([`p4src/load_balancer.p4:9-20`](../p4src/load_balancer.p4#L9-L20)). G2 validates newly created flows after map confirmation.
- **General deployment/security:** **NOT DEMONSTRATED.** The experiment is a fixed, controlled Mininet/BMv2 topology with static ARP and constrained protocol handling.
- **Statistical fairness:** **NOT DEMONSTRATED.** A 48-flow sample proves observed coverage and success under the recorded conditions, not a distributional guarantee.

## Claims to avoid

Do not write that the system is production-ready, high-performance, line-rate, fault-tolerant for established sessions, secure against arbitrary network attacks, validated on hardware, or benchmarked against alternatives. Do not reclassify a `DEFERRED`, `BLOCKED`, or `NOT RECORDED` item as a failed or passing experiment.

## Recommended archival procedure

Before final submission, use read-only collection to archive the original G1b/G2 result directories with their SHA-256 manifests; record source revision, exact tool versions, and system hardware; and attach only redacted, report-appropriate capture excerpts. Any follow-on experiment requires the existing separately authorized safety/preflight process; it should not be started merely to fill documentation gaps.
