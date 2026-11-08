# Final report evidence package

This directory is a **documentation-only evidence package** for the controlled P4 SDN Layer-4 load balancer. It separates direct observations from calculations and from material that was not retained or could not be reopened during collection.

## Confidence vocabulary

- **VERIFIED** — directly inspected source, original runtime artifact, journal, packet-analysis summary, or local JSON record; the relevant locator and SHA-256 are recorded in [08-evidence-traceability.md](08-evidence-traceability.md).
- **DERIVED** — calculated from explicitly cited verified values; the formula is stated.
- **HISTORICALLY REPORTED PASS** — a prior execution report says a case passed, but its original raw artifact was not inspected in this package. This is weaker than `VERIFIED` and stronger than a missing claim.
- **RAW ARTIFACT NOT CURRENTLY RETRIEVED** — an expected artifact locator is known but the original file was not retrieved in the current collection. This does not negate a historically reported result.
- **NOT RECORDED** — absent from the available evidence or outside the experiment scope. It is not a negative result.

A successful write RPC is not treated as confirmation: the controller requires exact P4Runtime managed-state readback before a reconciliation is `CONFIRMED` ([`controller/reconciler.py`](../controller/reconciler.py)). Likewise, source declarations and unit tests are not presented as live dataplane proof.

## Reading order

1. [Project and architecture](01-project-and-architecture.md)
2. [Experimental environment](02-experimental-environment.md)
3. [G0 and G1a results](03-g0-g1a-results.md)
4. [G1b results](04-g1b-results.md)
5. [G2 results](05-g2-results.md)
6. [Results and discussion](06-results-and-discussion.md)
7. [Report-ready tables and figures](07-tables-and-figures.md)
8. [Evidence traceability](08-evidence-traceability.md)
9. [Missing information and limitations](09-missing-information.md)

## Scope control

No new Mininet, BMv2, P4Runtime, privileged-preflight, benchmark, cleanup, toolchain, or package action was run to create these documents. Only new Markdown files in this directory were created. G2-04 remains **DEFERRED** and G3 is **NOT PERFORMED**.

The original G1b and G2 result JSON artifacts were retrieved read-only from the Ubuntu experiment checkout on 2026-11-09. Selected original G1b journal and packet-analysis summaries were also inspected. The evidence bundles remain external to this local repository; see [traceability](08-evidence-traceability.md) and [missing information](09-missing-information.md) before using the package as a final submission record.
