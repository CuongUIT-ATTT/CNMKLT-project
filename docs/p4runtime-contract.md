# MVP P4Runtime contract

The control plane must provision only these P4 tables, using IDs and field metadata resolved from compiler-produced P4Info:

1. `MyIngress.bucket_to_server`: exact 32-bit bucket; `set_server(dip, dmac, port)`.
2. `MyIngress.reverse_nat`: exact ingress port, source DIP and TCP source port; `restore_vip(vip_mac)`.
3. `MyIngress.backend_ips`: exact destination DIP; `mark_backend_ip()`.
4. `MyIngress.ipv4_forward_tbl`: LPM destination IPv4; `forward_ipv4(dmac, port)`.

`backend_sources`, `via_vip`, and any additional MVP provisioning table are forbidden. `bucket_to_server` must cover all integer bucket IDs `0..191`; no bitmask replacement for the P4 CRC16 bounded hash is allowed. The controller resolves all table/action/field IDs and widths from compiler-produced P4Info, not YAML or hard-coded numeric values.

The initial profile has 205 entries: 192 round-robin `set_server` buckets over the declared `s1`, `s2`, `s3` order; 3 reverse-NAT entries; 3 backend-DIP entries; and seven host `/32` routes. When all backends are DOWN, all 192 exact bucket entries remain present but use the existing `drop_default` action. Backend recovery never auto-rebalances buckets.

Before an entry write, a primary controller must establish nonzero-election master arbitration and install the compiler-bound pipeline with `SetForwardingPipelineConfig`; identity must be read back before provisioning. P4Runtime write success does not substitute for table read-back. The controller records PREPARED/APPLIED/CONFIRMED journal states, handles a Write response as success/failure/unknown, and uses Read-back to establish confirmed state. A mastership/pipeline gate error, partial write, unknown write result, unexpected state, or read-back mismatch is DEGRADED and must not be reported as successful provisioning.

The `reverse_nat` match is controlled-topology source eligibility, not per-flow connection tracking. It cannot prevent affected TCP-flow disruption during a failure remap; do not claim general-purpose stateful NAT semantics.
