/* L4 VIP load balancer - P4_16/v1model/BMv2 simple_switch_grpc
 *
 * Contract (MVP, controlled Mininet):
 * - Clients connect to VIP 10.0.0.100:80; each backend runs DATA service DIP:8080.
 * - Health DIP:80 is an HTTP readiness endpoint that checks the real DIP:8080
 *   data service; a bare TCP listener on 80 is not sufficient.
 * - Direct client traffic to DIP:8080 is DENIED on the switch. This isolation is
 *   essential: only VIP->DIP DNAT is allowed to create DIP:8080 connections.
 * - Backend response is recognized by (ingress port, DIP, TCP source port 8080)
 *   in reverse_nat, not a hashed per-flow register. This relies on the topology
 *   and service-port isolation above; it is NOT a general-purpose NAT firewall.
 * - IP options, IPv4 fragmentation, non-TCP/ICMP, malformed TCP lengths dropped.
 * - Each packet travels through the P4 switch in BOTH directions.
 * - Flow affinity holds while bucket mapping is unchanged. Failure/rebalance
 *   can break TCP flows mapped to affected buckets (no conntrack in this MVP).
 * - P4Runtime provisions four base tables plus the opt-in flow_pin table.
 *   backend_ips, ipv4_forward_tbl.
 * - TCP checksum uses incremental one's-complement adjustment for the changed
 *   address/port. Original invalid TCP checksums remain invalid; this is not
 *   a full TCP checksum verifier. Ethernet padding is never included.
 * - ARP and ICMP to VIP are dropped; ARP must be statically configured.
 */
#include <core.p4>
#include <v1model.p4>

const bit<16> TYPE_IPV4 = 0x0800;
const bit<8> PROTO_ICMP = 1;
const bit<8> PROTO_TCP = 6;
const bit<32> VIP = 0x0A000064;
const bit<16> VIP_PORT = 80;
const bit<16> BACKEND_DATA_PORT = 8080;
const bit<32> NUM_BUCKETS = 192;

const bit<32> DROP_CHECKSUM = 0;
const bit<32> DROP_NOT_IPV4 = 1;
const bit<32> DROP_TTL = 2;
const bit<32> DROP_UNSUPPORTED = 3;
const bit<32> DROP_VIP_PORT = 4;
const bit<32> DROP_NO_BUCKET = 5;
const bit<32> DROP_DIRECT_BACKEND = 6;
const bit<32> DROP_MALFORMED = 7;
const bit<32> DROP_NO_REVERSE = 8;
const bit<32> DROP_NO_ROUTE = 9;
const bit<32> DROP_PARSER = 10;

header ethernet_t {
    bit<48> dstAddr;
    bit<48> srcAddr;
    bit<16> etherType;
}
header ipv4_t {
    bit<4> version;
    bit<4> ihl;
    bit<8> diffserv;
    bit<16> totalLen;
    bit<16> identification;
    bit<3> flags;
    bit<13> fragOffset;
    bit<8> ttl;
    bit<8> protocol;
    bit<16> hdrChecksum;
    bit<32> srcAddr;
    bit<32> dstAddr;
}
header tcp_t {
    bit<16> srcPort;
    bit<16> dstPort;
    bit<32> seqNo;
    bit<32> ackNo;
    bit<4> dataOffset;
    bit<4> res;
    bit<8> flags;
    bit<16> window;
    bit<16> checksum;
    bit<16> urgentPtr;
}
struct headers {
    ethernet_t ethernet;
    ipv4_t ipv4;
    tcp_t tcp;
}
struct metadata {
    bit<1> pin_valid;
    bit<32> pin_dip;
    bit<48> pin_dmac;
    bit<9> pin_port;
    bit<32> bucket;
    bit<1> rewritten;
    bit<1> forward_ipv4;
    bit<1> check_backend_ip;
}

parser MyParser(packet_in packet, out headers hdr,
                inout metadata meta, inout standard_metadata_t std) {
    state start { transition parse_ethernet; }
    state parse_ethernet {
        packet.extract(hdr.ethernet);
        transition select(hdr.ethernet.etherType) {
            TYPE_IPV4: parse_ipv4;
            default: accept;
        }
    }
    state parse_ipv4 {
        packet.extract(hdr.ipv4);
        transition select(hdr.ipv4.ihl, hdr.ipv4.fragOffset, hdr.ipv4.protocol) {
            (4w5, 13w0, PROTO_TCP): parse_tcp;
            default: accept;
        }
    }
    state parse_tcp {
        packet.extract(hdr.tcp);
        transition accept;
    }
}

control MyVerifyChecksum(inout headers hdr, inout metadata meta) {
    apply {
        verify_checksum(hdr.ipv4.isValid() && hdr.ipv4.ihl == 4w5,
            {hdr.ipv4.version, hdr.ipv4.ihl, hdr.ipv4.diffserv,
             hdr.ipv4.totalLen, hdr.ipv4.identification,
             hdr.ipv4.flags, hdr.ipv4.fragOffset, hdr.ipv4.ttl,
             hdr.ipv4.protocol, hdr.ipv4.srcAddr, hdr.ipv4.dstAddr},
            hdr.ipv4.hdrChecksum, HashAlgorithm.csum16);
    }
}

control MyIngress(inout headers hdr, inout metadata meta,
                  inout standard_metadata_t std) {
    counter(NUM_BUCKETS, CounterType.packets_and_bytes) bucket_counter;
    counter(16, CounterType.packets) drop_counter;

    action drop_reason(bit<32> reason) {
        drop_counter.count(reason);
        mark_to_drop(std);
    }
    action drop_default() { mark_to_drop(std); }

    /* RFC 1624 incremental one's-complement checksum update.
     * Change only a 32-bit IPv4 pseudoheader address and one TCP port.
     * This never reads the TCP payload or Ethernet padding, preserves
     * the checksum validity/invalidity of the original segment, and
     * works with TCP options. Sum fits in 32 bits (seven 16-bit terms).
     */
    action adjust_tcp_checksum(bit<32> old_ip, bit<32> new_ip,
                               bit<16> old_port, bit<16> new_port) {
        bit<32> sum;
        sum = (bit<32>)(~hdr.tcp.checksum)
            + (bit<32>)(~((bit<16>)(old_ip >> 16)))
            + (bit<32>)(~((bit<16>)old_ip))
            + (bit<32>)(~old_port)
            + (bit<32>)((bit<16>)(new_ip >> 16))
            + (bit<32>)((bit<16>)new_ip)
            + (bit<32>)new_port;
        sum = (sum & 32w0x0000ffff) + (sum >> 16);
        sum = (sum & 32w0x0000ffff) + (sum >> 16);
        hdr.tcp.checksum = ~((bit<16>)sum);
    }
    /* An explicitly registered lab connection can retain its survivor
     * independently of later bucket updates. Lookups use the exact tuple,
     * never the bucket hash. A drop_default bucket still wins over a pin. */
    action record_flow_pin(bit<32> dip, bit<48> dmac, bit<9> port) {
        meta.pin_valid = 1w1;
        meta.pin_dip = dip;
        meta.pin_dmac = dmac;
        meta.pin_port = port;
    }
    table flow_pin {
        key = {
            hdr.ipv4.srcAddr: exact;
            hdr.ipv4.dstAddr: exact;
            hdr.ipv4.protocol: exact;
            hdr.tcp.srcPort: exact;
            hdr.tcp.dstPort: exact;
        }
        actions = { record_flow_pin; NoAction; }
        size = 4096;
        default_action = NoAction();
    }
    action set_server(bit<32> dip, bit<48> dmac, bit<9> port) {
        bit<32> selected_dip = (meta.pin_valid == 1w1) ? meta.pin_dip : dip;
        bit<48> selected_dmac = (meta.pin_valid == 1w1) ? meta.pin_dmac : dmac;
        bit<9> selected_port = (meta.pin_valid == 1w1) ? meta.pin_port : port;
        adjust_tcp_checksum(hdr.ipv4.dstAddr, selected_dip,
                            hdr.tcp.dstPort, BACKEND_DATA_PORT);
        hdr.ipv4.dstAddr = selected_dip;
        hdr.tcp.dstPort = BACKEND_DATA_PORT;
        hdr.ethernet.dstAddr = selected_dmac;
        std.egress_spec = selected_port;
        meta.rewritten = 1w1;
    }
    table bucket_to_server {
        key = { meta.bucket: exact; }
        actions = { set_server; drop_default; }
        size = 256;
        default_action = drop_default();
    }

    /* Only response from the dedicated VIP backend service is translated.
     * Controller binds each backend's REAL physical ingress port and DIP.
     * Clients cannot establish direct connections to DIP:8080 (below).
     */
    action restore_vip(bit<48> vip_mac) {
        adjust_tcp_checksum(hdr.ipv4.srcAddr, VIP,
                            hdr.tcp.srcPort, VIP_PORT);
        hdr.ipv4.srcAddr = VIP;
        hdr.tcp.srcPort = VIP_PORT;
        hdr.ethernet.srcAddr = vip_mac;
        meta.rewritten = 1w1;
    }
    table reverse_nat {
        key = {
            std.ingress_port: exact;
            hdr.ipv4.srcAddr: exact;
            hdr.tcp.srcPort: exact;
        }
        actions = { restore_vip; NoAction; }
        size = 16;
        default_action = NoAction();
    }

    action forward_ipv4(bit<48> dmac, bit<9> port) {
        hdr.ethernet.dstAddr = dmac;
        std.egress_spec = port;
    }
    table ipv4_forward_tbl {
        key = { hdr.ipv4.dstAddr: lpm; }
        actions = { forward_ipv4; drop_default; }
        size = 64;
        default_action = drop_default();
    }

    /* Direct server access on the reserved service port is forbidden.
     * Only VIP DNAT can reach backend:8080; health checks use backend:80.
     */
    action mark_backend_ip() { meta.check_backend_ip = 1w1; }
    table backend_ips {
        key = { hdr.ipv4.dstAddr: exact; }
        actions = { mark_backend_ip; NoAction; }
        size = 16;
        default_action = NoAction();
    }

    apply {
        meta.pin_valid = 0;
        meta.rewritten = 0;
        meta.forward_ipv4 = 0;
        meta.check_backend_ip = 0;
        if (std.parser_error != error.NoError) {
            drop_reason(DROP_PARSER);
        } else if (std.checksum_error == 1w1) {
            drop_reason(DROP_CHECKSUM);
        } else if (!hdr.ipv4.isValid() || hdr.ipv4.version != 4w4) {
            drop_reason(DROP_NOT_IPV4);
        } else if (hdr.ipv4.ttl <= 8w1) {
            drop_reason(DROP_TTL);
        } else if (hdr.ipv4.ihl != 4w5 || hdr.ipv4.fragOffset != 13w0
                   || hdr.ipv4.flags[0:0] == 1w1) {
            drop_reason(DROP_UNSUPPORTED);
        } else if (hdr.ipv4.totalLen < 16w20
                   || (bit<32>)hdr.ipv4.totalLen + 32w14 > std.packet_length) {
            drop_reason(DROP_MALFORMED);
        } else if (hdr.ipv4.protocol == PROTO_ICMP) {
            meta.forward_ipv4 = 1w1;
        } else if (hdr.ipv4.protocol == PROTO_TCP) {
            if (!hdr.tcp.isValid() || hdr.ipv4.totalLen < 16w40
                || hdr.tcp.dataOffset < 4w5
                || (bit<16>)hdr.tcp.dataOffset * 16w4 > hdr.ipv4.totalLen - 16w20) {
                drop_reason(DROP_MALFORMED);
            } else {
                /* Each P4Runtime table is applied at one control-flow site. This
                 * keeps the BMv2 target's table-to-successor graph unambiguous. */
                backend_ips.apply();
                if (hdr.ipv4.dstAddr == VIP) {
                    if (hdr.tcp.dstPort != VIP_PORT) {
                        drop_reason(DROP_VIP_PORT);
                    } else {
                        hash(meta.bucket, HashAlgorithm.crc16, 32w0,
                             {hdr.ipv4.srcAddr, hdr.ipv4.dstAddr, hdr.ipv4.protocol,
                              hdr.tcp.srcPort, hdr.tcp.dstPort}, NUM_BUCKETS);
                        flow_pin.apply();
                        if (bucket_to_server.apply().hit) {
                            bucket_counter.count(meta.bucket);
                            hdr.ipv4.ttl = hdr.ipv4.ttl - 8w1;
                        } else {
                            drop_reason(DROP_NO_BUCKET);
                        }
                    }
                } else {
                    /* The exact reverse-NAT entry can only match a backend's
                     * ingress port, DIP, and source TCP port 8080. */
                    if (reverse_nat.apply().hit) {
                        meta.forward_ipv4 = 1w1;
                    } else if (hdr.tcp.dstPort == BACKEND_DATA_PORT
                               && meta.check_backend_ip == 1w1) {
                        drop_reason(DROP_DIRECT_BACKEND);
                    } else {
                        meta.forward_ipv4 = 1w1;
                    }
                }
            }
        } else {
            drop_reason(DROP_UNSUPPORTED);
        }

        if (meta.forward_ipv4 == 1w1) {
            if (ipv4_forward_tbl.apply().hit) {
                hdr.ipv4.ttl = hdr.ipv4.ttl - 8w1;
            } else {
                drop_reason(DROP_NO_ROUTE);
            }
        }
    }
}

control MyEgress(inout headers hdr, inout metadata meta,
                 inout standard_metadata_t std) { apply { } }
control MyComputeChecksum(inout headers hdr, inout metadata meta) {
    apply {
        update_checksum(hdr.ipv4.isValid(),
            {hdr.ipv4.version, hdr.ipv4.ihl, hdr.ipv4.diffserv,
             hdr.ipv4.totalLen, hdr.ipv4.identification,
             hdr.ipv4.flags, hdr.ipv4.fragOffset, hdr.ipv4.ttl,
             hdr.ipv4.protocol, hdr.ipv4.srcAddr, hdr.ipv4.dstAddr},
            hdr.ipv4.hdrChecksum, HashAlgorithm.csum16);
        /* TCP checksum is adjusted ONLY in set_server/restore_vip.
         * No full payload rehash: padding cannot contaminate the checksum,
         * and a pre-existing bad TCP checksum is never silently repaired.
         * IPv4 checksum must still update for TTL-only forwarding.
         */
    }
}
control MyDeparser(packet_out packet, in headers hdr) {
    apply {
        packet.emit(hdr.ethernet);
        packet.emit(hdr.ipv4);
        packet.emit(hdr.tcp);
    }
}
V1Switch(MyParser(), MyVerifyChecksum(), MyIngress(), MyEgress(),
         MyComputeChecksum(), MyDeparser()) main;
