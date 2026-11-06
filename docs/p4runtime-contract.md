# MVP P4Runtime contract

The control plane must provision only these P4 tables, using IDs and field metadata resolved from compiler-produced P4Info:

1. `MyIngress.bucket_to_server`: exact 32-bit bucket; `set_server(dip, dmac, port)`.
2. `MyIngress.reverse_nat`: exact ingress port, source DIP and TCP source port; `restore_vip(vip_mac)`.
3. `MyIngress.backend_ips`: exact destination DIP; `mark_backend_ip()`.
4. `MyIngress.ipv4_forward_tbl`: LPM destination IPv4; `forward_ipv4(dmac, port)`.

`backend_sources`, `via_vip`, and any additional MVP provisioning table are forbidden. `bucket_to_server` must cover all integer bucket IDs `0..191`; no bitmask replacement for the P4 CRC16 bounded hash is allowed.

P4Runtime write success does not substitute for table read-back. The controller records PREPARED/APPLIED/CONFIRMED journal states, handles a Write response as success/failure/unknown, and uses Read-back to establish confirmed state.
