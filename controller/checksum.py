"""RFC 1624 checksum helpers used for offline G1b dataplane cross-checks."""
from __future__ import annotations


def _fold(total: int) -> int:
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return total & 0xFFFF


def adjust_tcp_checksum(checksum: int, old_ip: int, new_ip: int, old_port: int, new_port: int) -> int:
    """Mirror `MyIngress.adjust_tcp_checksum` for one IP and port rewrite."""
    if not all(0 <= value <= limit for value, limit in ((checksum, 0xFFFF), (old_ip, 0xFFFFFFFF), (new_ip, 0xFFFFFFFF), (old_port, 0xFFFF), (new_port, 0xFFFF))):
        raise ValueError("checksum values are outside their wire widths")
    total = (
        (~checksum & 0xFFFF)
        + (~(old_ip >> 16) & 0xFFFF)
        + (~old_ip & 0xFFFF)
        + (~old_port & 0xFFFF)
        + (new_ip >> 16)
        + (new_ip & 0xFFFF)
        + new_port
    )
    return ~_fold(total) & 0xFFFF


def internet_checksum(payload: bytes) -> int:
    """Return the normal one's-complement checksum for an even/odd byte string."""
    if len(payload) % 2:
        payload += b"\x00"
    total = sum((payload[index] << 8) | payload[index + 1] for index in range(0, len(payload), 2))
    return ~_fold(total) & 0xFFFF
