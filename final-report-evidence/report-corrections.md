# Report corrections required after final evidence audit

The final DOCX was read through its extracted text and tables. The report is generally evidence-aware. The following corrections are required or recommended; none requires rerunning G1a/G1b/G2.

## Required corrections

| Report location | Classification | Required correction | Reason |
|---|---|---|---|
| Table 5, E5 and E13 | PARTIALLY VERIFIED locator | Replace bare local paths `artifacts/g1b-runtime/...` and `artifacts/g2-runtime/...` with the portable-package member paths: `report-evidence-package.zip!/evidence/ubuntu/artifacts/...`; retain result SHA-256 values. | Local raw G1b/G2 directories are absent; the accessible retained copies are in the ZIP. The current claim is supported, but the locator is misleading for an offline examiner. |
| Paragraph 81 | NOT RECORDED placeholder | Resolve or remove `[CẦN MINH CHỨNG]`. Keep the conservative local statement: 27 local tests passed and one P4Info test was skipped, as recorded in `artifacts/g0-result.json`; do not claim an Ubuntu compiler/P4Info PASS, an 86-test result or a historical revision without a retained log. | The local G0 artifact is direct evidence for 27/1 only; final Ubuntu compiler/test log is not retained. |
| Paragraph 144 | NOT RECORDED placeholder | Resolve or remove `[CẦN MINH CHỨNG]` for verified academic references before submission if IEEE citations are required. | This audit found project/runtime evidence, not an academic bibliography. Do not fabricate citations. |
| Evidence-package attachment | PARTIALLY VERIFIED delivery | Submit `report-evidence-package.zip` alongside the report, or include an approved immutable link and its SHA-256. | G1a/G1b/G2 runtime records needed for primary claims live in the portable package. |

## Recommended precision edits

| Report location | Recommendation | Basis |
|---|---|---|
| Paragraphs 98, 107, 114 and Table 6 | Keep “fresh/new HTTP flows” in captions/tables wherever the `14/14/20`, `21/0/27`, `14/14/20` values appear. | G2 samples are new requests; they are not throughput or statistical-fairness measures. |
| Paragraphs 99–102 | Add a compact packet-evidence table or cite `g1b-packet-evidence.md` in the electronic appendix. | It supplies member hashes, exact tuples, MACs, checksums and direct-DIP scope. |
| Paragraphs 119–128 | Add the `t0–t6` timeline or cite `g2-results-and-timeline.md`. | All timestamps are retained; label deltas as runner event deltas, not SLA. |
| Paragraphs 135–137 | Preserve the scope limits: no general production, performance, all-down or established-session claim. | These limitations accurately match retained evidence. |
| Table 4 | Retain `G2-04 = DEFERRED` and `G3 = NOT PERFORMED` exactly. | Verified status; no basis for reclassification. |

## Claims checked with no correction required

- `205/205/205` G1b managed-entry reconciliation/readback is verified.
- One G1b transaction through s2 demonstrates the stated VIP/DIP tuple changes, MAC values and checksum observations within its bounded scope.
- G2 `64/64/64 → 96/0/96 → 64/64/64`, flow samples `14/14/20 → 21/0/27 → 14/14/20`, and `64/128` changed/unchanged bucket counts are verified.
- G2 timestamps are presented as event deltas rather than benchmark latency.
- Local G0 `BLOCKED` cases and local G1a runtime `BLOCKED` status are not promoted to PASS.
