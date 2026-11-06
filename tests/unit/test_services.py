from __future__ import annotations

from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
import threading
import time
import unittest

from services.backend_data.app import create_server as create_data_server
from services.health_endpoint.app import READY_TIMEOUT_SECONDS, create_server as create_health_server, probe_data_service


class ServerHarness:
    def __init__(self, server: ThreadingHTTPServer) -> None:
        self.server = server
        self.thread = threading.Thread(target=server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self.server

    def __exit__(self, _type, _value, _traceback) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


def request_json(port: int, path: str = "/health") -> tuple[int, dict]:
    connection = HTTPConnection("127.0.0.1", port, timeout=1)
    connection.request("GET", path)
    response = connection.getresponse()
    payload = json.loads(response.read().decode("utf-8"))
    connection.close()
    return response.status, payload


class ServicesTests(unittest.TestCase):
    def test_data_service_returns_backend_identity(self) -> None:
        with ServerHarness(create_data_server("127.0.0.1", 0, "s1")) as server:
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=1)
            connection.request("GET", "/")
            response = connection.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
            connection.close()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("X-Backend-Id"), "s1")
        self.assertEqual(payload["backend"], "s1")

    def test_health_returns_200_when_data_service_is_healthy(self) -> None:
        with ServerHarness(create_data_server("127.0.0.1", 0, "s1")) as data:
            def probe():
                return probe_data_service(port=data.server_port)

            with ServerHarness(create_health_server("127.0.0.1", 0, probe)) as health:
                status, payload = request_json(health.server_port)
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"ready": True, "reason": "ok"})

    def test_health_returns_503_when_data_service_is_down(self) -> None:
        unused_port = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        unused_port.bind(("127.0.0.1", 0))
        port = unused_port.getsockname()[1]
        unused_port.close()
        with ServerHarness(create_health_server("127.0.0.1", 0, lambda: probe_data_service(port=port))) as health:
            status, payload = request_json(health.server_port)
        self.assertEqual(status, 503)
        self.assertFalse(payload["ready"])
        self.assertTrue(payload["reason"].startswith("upstream-error-"))

    def test_health_returns_503_for_timeout(self) -> None:
        class SlowHandler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                time.sleep(READY_TIMEOUT_SECONDS + 0.1)
                self.send_response(200)
                self.end_headers()

            def log_message(self, _format, *_args):
                return

        with ServerHarness(ThreadingHTTPServer(("127.0.0.1", 0), SlowHandler)) as data:
            with ServerHarness(create_health_server("127.0.0.1", 0, lambda: probe_data_service(port=data.server_port))) as health:
                status, payload = request_json(health.server_port)
        self.assertEqual(status, 503)
        self.assertFalse(payload["ready"])
        self.assertTrue(payload["reason"].startswith("upstream-error-"))

    def test_health_returns_503_for_malformed_http_response(self) -> None:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]

        def malformed_server() -> None:
            connection, _ = listener.accept()
            connection.recv(1024)
            connection.sendall(b"not-http\r\n\r\n")
            connection.close()
            listener.close()

        thread = threading.Thread(target=malformed_server, daemon=True)
        thread.start()
        with ServerHarness(create_health_server("127.0.0.1", 0, lambda: probe_data_service(port=port))) as health:
            status, payload = request_json(health.server_port)
        thread.join(timeout=1)
        self.assertEqual(status, 503)
        self.assertFalse(payload["ready"])
        self.assertTrue(payload["reason"].startswith("upstream-error-"))

    def test_health_rejects_non_health_path(self) -> None:
        with ServerHarness(create_health_server("127.0.0.1", 0, lambda: (True, "ok"))) as health:
            connection = HTTPConnection("127.0.0.1", health.server_port, timeout=1)
            connection.request("GET", "/wrong")
            response = connection.getresponse()
            response.read()
            connection.close()
        self.assertEqual(response.status, 404)
