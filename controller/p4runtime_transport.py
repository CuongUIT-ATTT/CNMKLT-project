"""Lazy-imported P4Runtime adapter for separately approved G1b lab use.

This module is intentionally never constructed by offline commands. It owns the
long-lived arbitration stream, P4Info-derived entity encoding, pipeline identity
checks, and managed-table readback. Missing bindings are a BLOCKED condition,
never a fallback to hard-coded IDs or a Thrift/simple_switch_CLI path.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
from queue import Queue
from threading import Event, Lock, Thread
from typing import Any, Iterator

from controller.models import DesiredState, PipelineIdentity, TableEntry, TableUpdate, UpdateType, WriteOutcome
from controller.p4info import P4InfoResolver


@dataclass(frozen=True)
class _Bindings:
    grpc: Any
    p4runtime_pb2: Any
    p4runtime_pb2_grpc: Any
    p4info_pb2: Any
    text_format: Any


def _load_bindings() -> _Bindings:
    try:
        import grpc
        from google.protobuf import text_format
        from p4.config.v1 import p4info_pb2
        from p4.v1 import p4runtime_pb2, p4runtime_pb2_grpc
    except ImportError as error:  # pragma: no cover - lab toolchain dependent
        raise RuntimeError("BLOCKED: grpcio and P4Runtime protobuf bindings are required for live G1b") from error
    return _Bindings(grpc, p4runtime_pb2, p4runtime_pb2_grpc, p4info_pb2, text_format)


def _encode(value: int, bitwidth: int) -> bytes:
    return value.to_bytes((bitwidth + 7) // 8, "big")


class BMv2P4RuntimeTransport:
    """Real adapter; instantiate only from a future explicit G1b runtime path."""

    def __init__(
        self,
        address: str,
        p4info_path: Path,
        json_path: Path,
        resolver: P4InfoResolver,
        *,
        timeout_seconds: float = 5.0,
        bindings: _Bindings | None = None,
    ) -> None:
        self.bindings = bindings or _load_bindings()
        self.address = address
        self.timeout_seconds = timeout_seconds
        self.resolver = resolver
        self.channel = self.bindings.grpc.insecure_channel(address)
        self.stub = self.bindings.p4runtime_pb2_grpc.P4RuntimeStub(self.channel)
        self.p4info = self.bindings.p4info_pb2.P4Info()
        self.bindings.text_format.Parse(p4info_path.read_text(encoding="utf-8"), self.p4info)
        self.json = json_path.read_bytes()
        self._stream_requests: Queue[Any | None] = Queue()
        self._arbitration_ready = Event()
        self._state_lock = Lock()
        self._master = False
        self._stream_failed = False
        self._device_id: int | None = None
        self._election_id: int | None = None
        self._stream = self.stub.StreamChannel(self._requests())
        self._reader = Thread(target=self._consume_stream, name="p4runtime-arbitration", daemon=True)
        self._reader.start()

    def _requests(self) -> Iterator[Any]:
        while True:
            request = self._stream_requests.get()
            if request is None:
                return
            yield request

    def _consume_stream(self) -> None:  # pragma: no cover - wire lifecycle exercised with fake bindings
        try:
            for response in self._stream:
                self._handle_stream_response(response)
        except Exception:
            pass
        finally:
            self._mark_mastership_uncertain()

    def _handle_stream_response(self, response: Any) -> None:
        if response.HasField("arbitration"):
            self._handle_arbitration(response.arbitration)
            return
        self._mark_mastership_uncertain()

    def _mark_mastership_uncertain(self) -> None:
        with self._state_lock:
            self._master = False
            self._stream_failed = True
        self._arbitration_ready.set()

    def _handle_arbitration(self, update: Any) -> None:
        with self._state_lock:
            matching_device = self._device_id is not None and update.device_id == self._device_id
            matching_election = self._election_id is not None and update.election_id.low == self._election_id
            self._master = bool(matching_device and matching_election and update.status.code == 0)
            if not self._master:
                self._stream_failed = True
        self._arbitration_ready.set()

    def establish_mastership(self, device_id: int, election_id: int) -> None:
        if election_id <= 0:
            raise ValueError("P4Runtime election ID must be nonzero")
        with self._state_lock:
            if (
                self._master
                and not self._stream_failed
                and self._device_id == device_id
                and self._election_id == election_id
            ):
                return
            self._master = False
            self._stream_failed = False
            self._device_id = device_id
            self._election_id = election_id
        self._arbitration_ready.clear()
        request = self.bindings.p4runtime_pb2.StreamMessageRequest()
        update = request.arbitration
        update.device_id = device_id
        update.election_id.low = election_id
        self._stream_requests.put(request)
        if not self._arbitration_ready.wait(self.timeout_seconds):
            with self._state_lock:
                self._master = False
                self._stream_failed = True
            raise RuntimeError("P4Runtime arbitration response timed out")
        self._require_master(PipelineIdentity(device_id, "", ""))

    def _require_master(self, identity: PipelineIdentity) -> None:
        with self._state_lock:
            primary = self._master and not self._stream_failed and self._device_id == identity.device_id
        if not primary:
            raise RuntimeError("P4Runtime writes require current primary mastership")

    def _pipeline_config(self, identity: PipelineIdentity) -> Any:
        self._require_master(identity)
        request = self.bindings.p4runtime_pb2.GetForwardingPipelineConfigRequest(device_id=identity.device_id)
        request.response_type = self.bindings.p4runtime_pb2.GetForwardingPipelineConfigRequest.ALL
        return self.stub.GetForwardingPipelineConfig(request, timeout=self.timeout_seconds)

    def check_pipeline_before_install(self, identity: PipelineIdentity) -> bool:
        """Return True only when the target reports an empty pipeline."""
        try:
            config = self._pipeline_config(identity).config
        except self.bindings.grpc.RpcError as error:
            missing_pipeline = (
                error.code() == self.bindings.grpc.StatusCode.FAILED_PRECONDITION
                and error.details() == "No forwarding pipeline config set for this device"
            )
            if missing_pipeline:
                return True
            raise
        if not config.p4info or not config.p4info.tables:
            return True
        remote = config.p4info.SerializeToString(deterministic=True)
        local = self.p4info.SerializeToString(deterministic=True)
        if remote != local:
            raise RuntimeError("PIPELINE_IDENTITY_UNVERIFIED: target P4Info conflicts with requested compiler output")
        return False

    def verify_pipeline(self, identity: PipelineIdentity) -> None:
        config = self._pipeline_config(identity).config
        remote_p4info = config.p4info.SerializeToString(deterministic=True)
        local_p4info = self.p4info.SerializeToString(deterministic=True)
        if remote_p4info != local_p4info:
            raise RuntimeError("PIPELINE_IDENTITY_UNVERIFIED: target P4Info differs from local compiler output")
        if not config.p4_device_config:
            raise RuntimeError("PIPELINE_IDENTITY_UNVERIFIED: target did not return a BMv2 device config")
        if hashlib.sha256(config.p4_device_config).hexdigest() != identity.bmv2_json_sha256:
            raise RuntimeError("PIPELINE_IDENTITY_UNVERIFIED: target BMv2 device config differs from local JSON")

    def install_pipeline(self, identity: PipelineIdentity) -> None:
        self._require_master(identity)
        request = self.bindings.p4runtime_pb2.SetForwardingPipelineConfigRequest(device_id=identity.device_id)
        request.election_id.low = self._election_id
        request.action = self.bindings.p4runtime_pb2.SetForwardingPipelineConfigRequest.VERIFY_AND_COMMIT
        request.config.p4info.CopyFrom(self.p4info)
        request.config.p4_device_config = self.json
        self.stub.SetForwardingPipelineConfig(request, timeout=self.timeout_seconds)

    def _entry_entity(self, entry: TableEntry, *, include_action: bool = True) -> Any:
        p4entry = self.bindings.p4runtime_pb2.TableEntry(table_id=self.resolver.table(entry.table).id)
        for key in entry.keys:
            binding = self.resolver.field(entry.table, key.name)
            field = p4entry.match.add(field_id=binding.id)
            encoded = _encode(key.value, binding.bitwidth)
            if binding.match_type == "EXACT":
                field.exact.value = encoded
            elif binding.match_type == "LPM":
                field.lpm.value = encoded
                field.lpm.prefix_len = key.prefix_len
            else:  # resolver makes this unreachable for the four-table contract
                raise ValueError(f"unsupported P4Runtime match type {binding.match_type}")
        if include_action:
            action = self.resolver.action(entry.table, entry.action.name)
            p4entry.action.action.action_id = action.id
            for name, value, _declared_width in entry.action.params:
                parameter = p4entry.action.action.params.add(param_id=action.params[name].id)
                parameter.value = _encode(value, action.params[name].bitwidth)
        entity = self.bindings.p4runtime_pb2.Entity()
        entity.table_entry.CopyFrom(p4entry)
        return entity

    def write(self, updates: tuple[TableUpdate, ...]) -> WriteOutcome:
        if self._device_id is None:
            raise RuntimeError("P4Runtime writes require current primary mastership")
        self._require_master(PipelineIdentity(self._device_id, "", ""))
        request = self.bindings.p4runtime_pb2.WriteRequest(device_id=self._device_id)
        request.election_id.low = self._election_id
        # BMv2 P4Runtime does not implement atomic write modes. Reconciliation
        # treats this acknowledgement as tentative and always verifies exact
        # managed-state readback before confirming the desired state.
        request.atomicity = self.bindings.p4runtime_pb2.WriteRequest.CONTINUE_ON_ERROR
        update_type = {
            UpdateType.INSERT: self.bindings.p4runtime_pb2.Update.INSERT,
            UpdateType.MODIFY: self.bindings.p4runtime_pb2.Update.MODIFY,
            UpdateType.DELETE: self.bindings.p4runtime_pb2.Update.DELETE,
        }
        for planned in updates:
            update = request.updates.add(type=update_type[planned.type])
            update.entity.CopyFrom(self._entry_entity(planned.entry, include_action=planned.type is not UpdateType.DELETE))
        try:
            self.stub.Write(request, timeout=self.timeout_seconds)
        except self.bindings.grpc.RpcError as error:  # pragma: no cover - live transport
            code = error.code()
            if code in {self.bindings.grpc.StatusCode.DEADLINE_EXCEEDED, self.bindings.grpc.StatusCode.UNAVAILABLE, self.bindings.grpc.StatusCode.UNKNOWN}:
                with self._state_lock:
                    self._master = False
                    self._stream_failed = True
                return WriteOutcome.UNKNOWN
            raise RuntimeError(f"P4Runtime Write failed: {code.name}: {error.details()}") from error
        return WriteOutcome.APPLIED

    def read_managed_state(self) -> DesiredState:
        if self._device_id is None:
            raise RuntimeError("P4Runtime readback requires current primary mastership")
        self._require_master(PipelineIdentity(self._device_id, "", ""))
        request = self.bindings.p4runtime_pb2.ReadRequest(device_id=self._device_id)
        for table_name in ("MyIngress.backend_ips", "MyIngress.ipv4_forward_tbl", "MyIngress.reverse_nat", "MyIngress.bucket_to_server"):
            request.entities.add().table_entry.table_id = self.resolver.table(table_name).id
        entries = []
        for response in self.stub.Read(request, timeout=self.timeout_seconds):
            for entity in response.entities:
                if not entity.HasField("table_entry"):
                    continue
                entries.append(self._decode_entry(entity.table_entry))
        return DesiredState(tuple(entries))

    def _decode_entry(self, p4entry: Any) -> TableEntry:
        from controller.models import ActionCall, TableEntry, TableKey

        table_name = self.resolver.table_name_by_id(p4entry.table_id)
        keys = []
        for field_match in p4entry.match:
            name, binding = self.resolver.field_by_id(table_name, field_match.field_id)
            if field_match.HasField("exact"):
                keys.append(TableKey(name, int.from_bytes(field_match.exact.value, "big"), binding.bitwidth, "EXACT"))
            elif field_match.HasField("lpm"):
                keys.append(TableKey(name, int.from_bytes(field_match.lpm.value, "big"), binding.bitwidth, "LPM", field_match.lpm.prefix_len))
            else:
                raise ValueError(f"unsupported readback match for {table_name}/{name}")
        if not p4entry.action.HasField("action"):
            raise ValueError(f"readback entry has no direct action: {table_name}")
        action_name, binding = self.resolver.action_by_id(table_name, p4entry.action.action.action_id)
        params = []
        for parameter in p4entry.action.action.params:
            name, param_binding = self.resolver.param_by_id(binding, parameter.param_id)
            params.append((name, int.from_bytes(parameter.value, "big"), param_binding.bitwidth))
        return TableEntry(table_name, tuple(keys), ActionCall(action_name, tuple(params)))

    def close(self) -> None:
        with self._state_lock:
            self._master = False
            self._stream_failed = True
        self._stream_requests.put(None)
        self.channel.close()
