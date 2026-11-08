# G1b controller design

## Scope and safety boundary

G1b adds a P4Info-driven controller for the accepted G0/G1a topology. It does not
modify G0/G1a evidence or use `mn -c`, global cleanup, protected OVS bridge
mutation, package installation, toolchain rebuilds, or source-pin changes.

The non-privileged implementation is deliberately offline: it validates static
configuration, renders deterministic desired state, exercises fake P4Runtime
transports, and writes only test-temporary journals. It does not launch Mininet or
BMv2, connect gRPC, install a pipeline, or write table entries.

## P4Runtime ownership

Only these four tables are controller owned:

1. `MyIngress.bucket_to_server`
2. `MyIngress.reverse_nat`
3. `MyIngress.backend_ips`
4. `MyIngress.ipv4_forward_tbl`

`controller.p4info.P4InfoResolver` resolves all table/action/match/parameter IDs
and widths from compiler-produced P4Info. YAML and source code are compatibility
constraints, never a source of numeric P4Runtime IDs. The pipeline manifest must
also match the local P4Info and BMv2 JSON SHA-256 values before a live operation.

A future live controller must establish master arbitration with a nonzero election
ID, verify the addressed device, install the compiled pipeline through
`SetForwardingPipelineConfig`, and read it back. Loss of mastership, a mismatched
P4Info/device config, a missing device config, or a stream failure prohibits table
writes.

## Deterministic state

The initial state is exactly 205 entries:

- 192 exact bucket entries, IDs `0..191`, assigned round-robin by the declared
  `s1`, `s2`, `s3` order (64 entries each);
- 3 exact reverse-NAT entries for `(backend ingress port, DIP, TCP source 8080)`;
- 3 backend-DIP entries to retain direct `DIP:8080` blocking;
- 7 `/32` forwarding entries for all client, probe, and backend hosts.

There is no VIP route, default route, fifth table, `backend_sources`, `via_vip`, or
host bypass entry. When a backend fails, only its currently assigned buckets move
to still-UP backends. Recovery does not automatically reclaim buckets. If every
backend is DOWN, all 192 bucket keys remain present but use existing
`MyIngress.drop_default` actions.

## Reconciliation and journal

Before any write, the controller records `PREPARED` with pipeline identity,
desired-state hash, and operation context. A successful P4Runtime write response
records `APPLIED`; only normalized full readback equal to desired state records
`CONFIRMED`. Timeout/disconnect is `UNKNOWN`, not success. Partial state,
unexpected state, gate failure, or readback mismatch is `DEGRADED`, and no
unmanaged table entry is silently deleted.

## Health policy

The policy is in `config/controller.yaml`: probe host `probe`, `/health`, 500 ms
cadence, 300 ms timeout, three consecutive non-200 results for DOWN, three
consecutive HTTP 200 results for UP, and a 2-second cooldown. The deterministic
state machine takes injected observations and clocks. A live health adapter must
run in the Mininet `probe` namespace or via an explicit probe agent; a local host
HTTP request is not evidence of source address `10.0.0.50`.

## Deferred live acceptance

A separately approved Ubuntu G1b run must use a new G1b-specific preflight and
isolated artifacts. It must prove master arbitration, pipeline install/readback,
all-four-table provisioning/readback, VIP DNAT, reverse SNAT, TCP/IP checksum
behavior, same-flow stability, multi-client behavior, direct-DIP blocking,
partial/failed provisioning degradation, and targeted teardown with unchanged
protected OVS state.

The four-table reverse-NAT design only identifies a controlled backend tuple; it
is not per-flow connection tracking. Bucket movement can interrupt affected TCP
flows, which is why automatic recovery rebalancing remains disabled.
