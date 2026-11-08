from __future__ import annotations

import unittest
from unittest.mock import patch

from controller import p4info
from controller.p4info import P4InfoResolver


class _Preamble:
    def __init__(self, name: str, identifier: int) -> None:
        self.name = name
        self.id = identifier


class _Param:
    def __init__(self, name: str, identifier: int, bitwidth: int) -> None:
        self.name, self.id, self.bitwidth = name, identifier, bitwidth


class _Action:
    def __init__(self, name: str, identifier: int, params=()) -> None:
        self.preamble = _Preamble(name, identifier)
        self.params = list(params)


class _Ref:
    def __init__(self, identifier: int) -> None:
        self.id = identifier


class _Field:
    def __init__(self, name: str, identifier: int, width: int, match: int) -> None:
        self.name, self.id, self.bitwidth, self.match_type = name, identifier, width, match


class _Table:
    def __init__(self, name: str, identifier: int, fields, action_ids) -> None:
        self.preamble = _Preamble(name, identifier)
        self.match_fields = list(fields)
        self.action_refs = [_Ref(item) for item in action_ids]


class _P4Info:
    def __init__(self, tables, actions) -> None:
        self.tables, self.actions = tables, actions


class P4InfoResolutionTests(unittest.TestCase):
    def _p4info(self) -> _P4Info:
        actions = [
            _Action("MyIngress.set_server", 1, (_Param("dip", 1, 32), _Param("dmac", 2, 48), _Param("port", 3, 9))),
            _Action("MyIngress.drop_default", 2),
            _Action("MyIngress.restore_vip", 3, (_Param("vip_mac", 1, 48),)),
            _Action("MyIngress.mark_backend_ip", 4),
            _Action("MyIngress.forward_ipv4", 5, (_Param("dmac", 1, 48), _Param("port", 2, 9))),
            _Action("NoAction", 6),
        ]
        tables = [
            _Table("MyIngress.bucket_to_server", 10, (_Field("meta.bucket", 1, 32, 1),), (1, 2)),
            _Table("MyIngress.reverse_nat", 11, (_Field("std.ingress_port", 1, 9, 1), _Field("hdr.ipv4.srcAddr", 2, 32, 1), _Field("hdr.tcp.srcPort", 3, 16, 1)), (3, 6)),
            _Table("MyIngress.backend_ips", 12, (_Field("hdr.ipv4.dstAddr", 1, 32, 1),), (4, 6)),
            _Table("MyIngress.ipv4_forward_tbl", 13, (_Field("hdr.ipv4.dstAddr", 1, 32, 2),), (5, 2)),
        ]
        return _P4Info(tables, actions)

    def _resolve(self, document: _P4Info) -> P4InfoResolver:
        with patch.object(p4info, "_enum_name", side_effect=lambda field: {1: "EXACT", 2: "LPM"}[field.match_type]):
            return P4InfoResolver.from_message(document)

    def test_resolves_complete_legitimate_action_sets(self) -> None:
        resolver = self._resolve(self._p4info())
        self.assertEqual(resolver.table("MyIngress.bucket_to_server").id, 10)
        self.assertEqual(resolver.action("MyIngress.bucket_to_server", "MyIngress.set_server").params["port"].bitwidth, 9)
        self.assertEqual(resolver.action("MyIngress.bucket_to_server", "MyIngress.drop_default").params, {})
        self.assertEqual(resolver.action("MyIngress.reverse_nat", "NoAction").params, {})
        self.assertEqual(resolver.action("MyIngress.backend_ips", "NoAction").params, {})
        self.assertEqual(resolver.action("MyIngress.ipv4_forward_tbl", "MyIngress.drop_default").params, {})

    def test_rejects_wrong_match_width(self) -> None:
        document = self._p4info()
        document.tables[0].match_fields[0].bitwidth = 31
        with patch.object(p4info, "_enum_name", return_value="EXACT"):
            with self.assertRaisesRegex(ValueError, "match schema"):
                P4InfoResolver.from_message(document)

    def test_rejects_extra_controller_owned_action(self) -> None:
        document = self._p4info()
        document.actions.append(_Action("MyIngress.unexpected", 7))
        document.tables[0].action_refs.append(_Ref(7))
        with self.assertRaisesRegex(ValueError, "action set mismatch"):
            self._resolve(document)


if __name__ == "__main__":
    unittest.main()
