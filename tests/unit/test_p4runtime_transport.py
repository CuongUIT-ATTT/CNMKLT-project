from __future__ import annotations

from threading import Event, Lock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from controller.models import PipelineIdentity
from controller.p4runtime_transport import BMv2P4RuntimeTransport


class ArbitrationStateTests(unittest.TestCase):
    def _transport(self) -> BMv2P4RuntimeTransport:
        transport = object.__new__(BMv2P4RuntimeTransport)
        transport._state_lock = Lock()
        transport._arbitration_ready = Event()
        transport._master = True
        transport._stream_failed = False
        transport._device_id = 1
        transport._election_id = 7
        return transport

    def test_current_primary_reuses_live_arbitration(self) -> None:
        transport = self._transport()
        transport._stream_requests = Mock()
        transport.establish_mastership(1, 7)
        transport._stream_requests.put.assert_not_called()

    def test_matching_arbitration_confirms_current_primary(self) -> None:
        transport = self._transport()
        transport._master = False
        update = SimpleNamespace(device_id=1, election_id=SimpleNamespace(low=7), status=SimpleNamespace(code=0))
        transport._handle_arbitration(update)
        transport._require_master(PipelineIdentity(1, "", ""))
        self.assertTrue(transport._arbitration_ready.is_set())

    def test_mastership_loss_blocks_subsequent_mutations(self) -> None:
        transport = self._transport()
        demotion = SimpleNamespace(device_id=1, election_id=SimpleNamespace(low=7), status=SimpleNamespace(code=7))
        transport._handle_arbitration(demotion)
        with self.assertRaisesRegex(RuntimeError, "primary mastership"):
            transport._require_master(PipelineIdentity(1, "", ""))

    def test_incompatible_arbitration_blocks_subsequent_mutations(self) -> None:
        transport = self._transport()
        demotion = SimpleNamespace(device_id=1, election_id=SimpleNamespace(low=8), status=SimpleNamespace(code=0))
        transport._handle_arbitration(demotion)
        with self.assertRaisesRegex(RuntimeError, "primary mastership"):
            transport._require_master(PipelineIdentity(1, "", ""))

    def test_non_arbitration_stream_response_marks_mastership_uncertain(self) -> None:
        transport = self._transport()
        transport._handle_stream_response(SimpleNamespace(HasField=lambda name: False))
        with self.assertRaisesRegex(RuntimeError, "primary mastership"):
            transport._require_master(PipelineIdentity(1, "", ""))

    def test_missing_pipeline_precondition_requires_install(self) -> None:
        class MissingPipelineError(Exception):
            def code(self):
                return "FAILED_PRECONDITION"

            def details(self):
                return "No forwarding pipeline config set for this device"

        class Stub:
            def GetForwardingPipelineConfig(self, *_args, **_kwargs):
                raise MissingPipelineError()

        transport = self._transport()
        transport.bindings = SimpleNamespace(
            grpc=SimpleNamespace(
                RpcError=MissingPipelineError,
                StatusCode=SimpleNamespace(FAILED_PRECONDITION="FAILED_PRECONDITION"),
            ),
        )
        transport._pipeline_config = Stub().GetForwardingPipelineConfig
        self.assertTrue(transport.check_pipeline_before_install(PipelineIdentity(1, "", "")))

    def test_write_failure_preserves_rpc_detail(self) -> None:
        class StatusCode(str):
            @property
            def name(self):
                return str(self)

        class WriteError(Exception):
            def code(self):
                return StatusCode("INVALID_ARGUMENT")

            def details(self):
                return "invalid table entry"

        request = None

        class Stub:
            def Write(self, actual_request, **_kwargs):
                nonlocal request
                request = actual_request
                raise WriteError()

        class WriteRequest:
            CONTINUE_ON_ERROR = 0

            def __init__(self, **_kwargs):
                self.election_id = SimpleNamespace(low=0)
                self.atomicity = None
                self.updates = SimpleNamespace(add=lambda **_kwargs: SimpleNamespace(entity=SimpleNamespace(CopyFrom=lambda _entry: None)))

        transport = self._transport()
        transport.bindings = SimpleNamespace(
            grpc=SimpleNamespace(
                RpcError=WriteError,
                StatusCode=SimpleNamespace(
                    DEADLINE_EXCEEDED=StatusCode("DEADLINE_EXCEEDED"),
                    UNAVAILABLE=StatusCode("UNAVAILABLE"),
                    UNKNOWN=StatusCode("UNKNOWN"),
                ),
            ),
            p4runtime_pb2=SimpleNamespace(
                WriteRequest=WriteRequest,
                Update=SimpleNamespace(INSERT=1, MODIFY=2, DELETE=3),
            ),
        )
        transport.stub = Stub()
        transport.timeout_seconds = 1.0
        transport._entry_entity = lambda *_args, **_kwargs: object()
        with self.assertRaisesRegex(RuntimeError, "INVALID_ARGUMENT: invalid table entry"):
            transport.write(())
        self.assertEqual(request.atomicity, WriteRequest.CONTINUE_ON_ERROR)


if __name__ == "__main__":
    unittest.main()
