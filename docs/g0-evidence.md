# G0 evidence record

## Acceptance cases

| ID | Status | Command | Evidence |
| --- | --- | --- | --- |
| G0-CONFIG-001 | PASS | `make validate-config` | Runtime configuration is internally consistent with the four-table MVP contract. |
| G0-SOURCE-001 | PASS | `make static-contract` | Static source checks passed; `p4src/load_balancer.p4` SHA-256 equals the reference file. |
| G0-UNIT-001 | PASS | `make test` | Two offline checks passed; the compiler P4Info check skipped only because output is absent. |
| G0-P4INFO-001 | BLOCKED | `make compile-p4` | `p4c-bm2-ss` is not installed; no P4Info/JSON exists. |
| G0-ENV-001 | BLOCKED | `make check-env` | [environment report](../artifacts/environment.json): P4C, BMv2, Mininet, tcpdump, wrk and hping3 are absent. |
| G0-PYTEST-001 | BLOCKED | `python3 -I -m pytest` | pytest is absent; G0 core checks use standard-library unittest and passed. |

The static source case cannot satisfy G0-P4INFO-001. That case is PASS only after `p4c-bm2-ss` generated `build/load_balancer.p4info.txt` and `tools/check_p4info_contract.py` validated it.

## Current limitation

No compiler or lab result is claimed until the command output and generated artifacts are present.
