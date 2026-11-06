#!/usr/bin/env python3
"""HTTP readiness endpoint which validates the local data service via HTTP."""
from __future__ import annotations

import argparse
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json

READY_TIMEOUT_SECONDS = 0.2


def probe_data_service(host: str = "127.0.0.1", port: int = 8080, timeout: float = READY_TIMEOUT_SECONDS) -> tuple[bool, str]:
    connection = HTTPConnection(host, port, timeout=timeout)
    try:
        connection.request("GET", "/")
        response = connection.getresponse()
        body = response.read()
        if response.status != 200:
            return False, f"upstream-status-{response.status}"
        if not body:
            return False, "empty-upstream-response"
        return True, "ok"
    except (OSError, HTTPException) as error:
        return False, f"upstream-error-{type(error).__name__}"
    finally:
        connection.close()


class HealthHandler(BaseHTTPRequestHandler):
    server_version = "P4LoadBalancerHealth/1.0"

    def do_GET(self) -> None:  # noqa: N802
        if self.path != "/health":
            self.send_error(404)
            return
        probe = self.server.probe  # type: ignore[attr-defined]
        ready, reason = probe()
        payload = json.dumps({"ready": ready, "reason": reason}).encode("utf-8")
        self.send_response(200 if ready else 503)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, _format: str, *_args: object) -> None:
        return


def create_server(host: str, port: int, probe=probe_data_service) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), HealthHandler)
    server.probe = probe  # type: ignore[attr-defined]
    return server


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=80)
    parser.add_argument("--data-host", default="127.0.0.1")
    parser.add_argument("--data-port", type=int, default=8080)
    args = parser.parse_args()

    def probe() -> tuple[bool, str]:
        return probe_data_service(args.data_host, args.data_port)

    create_server(args.host, args.port, probe).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
