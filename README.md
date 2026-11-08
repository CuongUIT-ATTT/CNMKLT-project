# P4/SDN L4 Load Balancer

A reproducible BMv2/P4Runtime/Mininet project implementing a controlled-lab L4 VIP load balancer.

## MVP contract

- VIP: `10.0.0.100:80`; backend data: `10.0.0.11-13:8080`.
- The P4 pipeline provisioned by the controller has exactly four tables: `bucket_to_server`, `reverse_nat`, `backend_ips`, and `ipv4_forward_tbl`.
- Traffic is DNATed only from VIP:80 to DIP:8080. Reverse NAT trusts the controlled topology tuple `(backend ingress port, DIP, TCP source port 8080)`; this is not a general-purpose stateful NAT firewall.
- The lab requires static ARP. ARP reaching the P4 switch is intentionally dropped because the pipeline only accepts IPv4.
- P4 compile-time constants are validated by `config/pipeline_contract.yaml`; runtime config cannot override them.

## G0 commands

```bash
make validate-config
```

```bash
make static-contract
```

```bash
make check-env
```

```bash
make compile-p4
```

`make compile-p4` is the only command that can establish the compiler-produced P4Info contract. If `p4c-bm2-ss` is unavailable, that case is **BLOCKED**, not PASS.

## G1b offline controller development

```bash
make test-controller
```

```bash
make controller-dry-run
```

`make test-controller` uses only deterministic fake transports and does not start a
switch, Mininet, a gRPC connection, or P4Runtime provisioning. `make controller-dry-run`
requires already-compiled P4Info/JSON/manifest artifacts; it returns **BLOCKED** if
those are absent and never compiles or changes them. Live P4Runtime arbitration,
pipeline installation, table writes, NAT validation, and captures need separate
Ubuntu acceptance approval.

## Evidence semantics

Each phase stores commands, hashes, logs and artifacts under `artifacts/`. `PASS` means the stated acceptance check ran successfully; `FAIL` means it ran and violated the contract; `BLOCKED` means a prerequisite is absent; `SKIPPED` means an intentional scope decision.
