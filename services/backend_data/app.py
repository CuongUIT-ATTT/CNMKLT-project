#!/usr/bin/env python3
"""Small dependency-free HTTP data service with observable backend identity."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os


class BackendHandler(BaseHTTPRequestHandler):
    server_version = "P4LoadBalancerData/1.0"

    def do_GET(self) -> None:  # noqa: N802
        identity = self.server.backend_identity  # type: ignore[attr-defined]
        payload = json.dumps({"backend": identity, "path": self.path}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("X-Backend-Id", identity)
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, _format: str, *_args: object) -> None:
        return


def create_server(host: str, port: int, backend_identity: str) -> ThreadingHTTPServer:
    class Handler(BackendHandler):
        protocol_version = "HTTP/1.1" if os.environ.get("CASE2_KEEPALIVE") == "1" else "HTTP/1.0"
    server = ThreadingHTTPServer((host, port), Handler)
    server.backend_identity = backend_identity  # type: ignore[attr-defined]
    return server


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--backend-id", default=os.environ.get("BACKEND_ID", "unknown"))
    args = parser.parse_args()
    create_server(args.host, args.port, args.backend_id).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
