"""Resolve G1b's four-table schema from compiler-produced P4Info.

No numeric P4Runtime ID is accepted from configuration.  This module is the sole
name-to-ID authority for the controller once a compiler artifact is supplied.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from controller.desired_state import BACKEND_IPS_TABLE, BUCKET_TABLE, FORWARD_TABLE, REVERSE_NAT_TABLE


@dataclass(frozen=True)
class FieldBinding:
    id: int
    bitwidth: int
    match_type: str


@dataclass(frozen=True)
class ParamBinding:
    id: int
    bitwidth: int


@dataclass(frozen=True)
class ActionBinding:
    id: int
    params: dict[str, ParamBinding]

    def widths(self) -> dict[str, int]:
        return {name: parameter.bitwidth for name, parameter in self.params.items()}


@dataclass(frozen=True)
class TableBinding:
    id: int
    fields: dict[str, FieldBinding]
    actions: dict[str, ActionBinding]


_REQUIRED: dict[str, dict[str, Any]] = {
    BUCKET_TABLE: {
        "fields": {"meta.bucket": (32, "EXACT")},
        "actions": {"MyIngress.set_server": {"dip": 32, "dmac": 48, "port": 9}, "MyIngress.drop_default": {}},
    },
    REVERSE_NAT_TABLE: {
        "fields": {"std.ingress_port": (9, "EXACT"), "hdr.ipv4.srcAddr": (32, "EXACT"), "hdr.tcp.srcPort": (16, "EXACT")},
        "actions": {"MyIngress.restore_vip": {"vip_mac": 48}, "NoAction": {}},
    },
    BACKEND_IPS_TABLE: {
        "fields": {"hdr.ipv4.dstAddr": (32, "EXACT")},
        "actions": {"MyIngress.mark_backend_ip": {}, "NoAction": {}},
    },
    FORWARD_TABLE: {
        "fields": {"hdr.ipv4.dstAddr": (32, "LPM")},
        "actions": {"MyIngress.forward_ipv4": {"dmac": 48, "port": 9}, "MyIngress.drop_default": {}},
    },
}


_RECOVERY_PIN_TABLE = "MyIngress.flow_pin"
_RECOVERY_PIN_CONTRACT = {
    "fields": {"hdr.ipv4.srcAddr": (32, "EXACT"), "hdr.ipv4.dstAddr": (32, "EXACT"),
               "hdr.ipv4.protocol": (8, "EXACT"), "hdr.tcp.srcPort": (16, "EXACT"),
               "hdr.tcp.dstPort": (16, "EXACT")},
    "actions": {"MyIngress.record_flow_pin": {"dip": 32, "dmac": 48, "port": 9}, "NoAction": {}},
}


def _enum_name(field: Any) -> str:
    try:
        from p4.config.v1 import p4info_pb2
    except ImportError as error:  # pragma: no cover - toolchain dependent
        raise RuntimeError("BLOCKED: P4Runtime protobuf bindings are required to resolve P4Info") from error
    return p4info_pb2.MatchField.MatchType.Name(field.match_type)


class P4InfoResolver:
    def __init__(self, tables: dict[str, TableBinding]) -> None:
        self._tables = tables

    @classmethod
    def from_message(cls, p4info: Any, *, recovery_pins: bool = False) -> "P4InfoResolver":
        actions = {action.preamble.id: action for action in p4info.actions}
        table_by_name = {table.preamble.name: table for table in p4info.tables}
        contracts = {**_REQUIRED, _RECOVERY_PIN_TABLE: _RECOVERY_PIN_CONTRACT} if recovery_pins else _REQUIRED
        if set(table_by_name) != set(contracts):
            raise ValueError(f"P4Info must contain exactly managed tables: {sorted(table_by_name)}")
        bindings: dict[str, TableBinding] = {}
        for table_name, required in contracts.items():
            table = table_by_name[table_name]
            fields = {
                field.name: FieldBinding(field.id, field.bitwidth, _enum_name(field))
                for field in table.match_fields
            }
            if {name: (field.bitwidth, field.match_type) for name, field in fields.items()} != required["fields"]:
                raise ValueError(f"P4Info match schema mismatch for {table_name}")
            action_bindings: dict[str, ActionBinding] = {}
            for action_ref in table.action_refs:
                action = actions.get(action_ref.id)
                if action is None:
                    raise ValueError(f"P4Info table {table_name} references unknown action {action_ref.id}")
                action_bindings[action.preamble.name] = ActionBinding(
                    action.preamble.id,
                    {param.name: ParamBinding(param.id, param.bitwidth) for param in action.params},
                )
            required_actions = required["actions"]
            if set(action_bindings) != set(required_actions):
                raise ValueError(f"P4Info action set mismatch for {table_name}")
            for action_name, params in required_actions.items():
                binding = action_bindings[action_name]
                if binding.widths() != params:
                    raise ValueError(f"P4Info action schema mismatch for {table_name}/{action_name}")
            bindings[table_name] = TableBinding(table.preamble.id, fields, action_bindings)
        return cls(bindings)

    @classmethod
    def from_file(cls, path: Path, *, recovery_pins: bool = False) -> "P4InfoResolver":
        try:
            from google.protobuf import text_format
            from p4.config.v1 import p4info_pb2
        except ImportError as error:  # pragma: no cover - toolchain dependent
            raise RuntimeError("BLOCKED: P4Runtime protobuf bindings are required to parse P4Info") from error
        document = p4info_pb2.P4Info()
        text_format.Parse(path.read_text(encoding="utf-8"), document)
        return cls.from_message(document, recovery_pins=recovery_pins)

    def table_names(self) -> tuple[str, ...]:
        return tuple(self._tables)

    def table(self, name: str) -> TableBinding:
        try:
            return self._tables[name]
        except KeyError as error:
            raise ValueError(f"unmanaged P4Runtime table: {name}") from error

    def field(self, table: str, name: str) -> FieldBinding:
        try:
            return self.table(table).fields[name]
        except KeyError as error:
            raise ValueError(f"unknown P4Info field {table}/{name}") from error

    def action(self, table: str, name: str) -> ActionBinding:
        try:
            return self.table(table).actions[name]
        except KeyError as error:
            raise ValueError(f"unknown P4Info action {table}/{name}") from error

    def table_name_by_id(self, table_id: int) -> str:
        for name, table in self._tables.items():
            if table.id == table_id:
                return name
        raise ValueError(f"unmanaged P4Runtime table ID: {table_id}")

    def field_by_id(self, table: str, field_id: int) -> tuple[str, FieldBinding]:
        for name, field in self.table(table).fields.items():
            if field.id == field_id:
                return name, field
        raise ValueError(f"unknown P4Info field ID {table}/{field_id}")

    def action_by_id(self, table: str, action_id: int) -> tuple[str, ActionBinding]:
        for name, action in self.table(table).actions.items():
            if action.id == action_id:
                return name, action
        raise ValueError(f"unknown P4Info action ID {table}/{action_id}")

    @staticmethod
    def param_by_id(action: ActionBinding, param_id: int) -> tuple[str, ParamBinding]:
        for name, parameter in action.params.items():
            if parameter.id == param_id:
                return name, parameter
        raise ValueError(f"unknown P4Info parameter ID: {param_id}")
