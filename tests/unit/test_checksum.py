from __future__ import annotations

import unittest

from controller.checksum import adjust_tcp_checksum, internet_checksum


class ChecksumTests(unittest.TestCase):
    def test_incremental_adjustment_matches_full_tcp_pseudoheader_recomputation(self) -> None:
        old_ip = 0x0A000064  # VIP
        new_ip = 0x0A00000B  # s1
        old_port, new_port = 80, 8080
        source_ip, source_port = 0x0A000001, 49152
        tcp_header_without_checksum = (
            source_port.to_bytes(2, "big") + old_port.to_bytes(2, "big") + b"\x00" * 12 + b"\x50\x18" + b"\x20\x00" + b"\x00\x00\x00\x00"
        )
        payload = b"GET / HTTP/1.1\r\n\r\n"
        old_pseudo = source_ip.to_bytes(4, "big") + old_ip.to_bytes(4, "big") + b"\x00\x06" + (len(tcp_header_without_checksum) + len(payload)).to_bytes(2, "big")
        old_checksum = internet_checksum(old_pseudo + tcp_header_without_checksum + payload)
        updated = adjust_tcp_checksum(old_checksum, old_ip, new_ip, old_port, new_port)
        rewritten_header = (
            source_port.to_bytes(2, "big") + new_port.to_bytes(2, "big") + b"\x00" * 12 + b"\x50\x18" + b"\x20\x00" + b"\x00\x00\x00\x00"
        )
        new_pseudo = source_ip.to_bytes(4, "big") + new_ip.to_bytes(4, "big") + b"\x00\x06" + (len(rewritten_header) + len(payload)).to_bytes(2, "big")
        self.assertEqual(updated, internet_checksum(new_pseudo + rewritten_header + payload))

    def test_invalid_checksum_is_not_normalized_to_full_checksum(self) -> None:
        adjusted = adjust_tcp_checksum(0x1234, 0x0A000064, 0x0A00000B, 80, 8080)
        self.assertNotEqual(adjusted, 0)


if __name__ == "__main__":
    unittest.main()
