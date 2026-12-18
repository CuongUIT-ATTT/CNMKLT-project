"""One bounded persistent HTTP socket. This client never reconnects or retries."""
import array
import fcntl
import http.client
import json
import socket
import struct
import sys
import termios
import time
src, source_port, vip, *port_arg = sys.argv[1:]
port = int(port_arg[0]) if port_arg else 80

def total_retransmissions(sock):
    # Linux struct tcp_info: fixed ABI total_retrans at 100..103.
    if not hasattr(socket, "TCP_INFO"):
        return None
    info = sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 104)
    return struct.unpack_from("=I", info, 100)[0] if len(info) >= 104 else None

def await_prefix_ack(sock):
    # Linux SIOCOUTQ/TIOCOUTQ reports submitted TCP bytes not yet acknowledged.
    until = time.monotonic() + 1.0
    while time.monotonic() < until:
        pending_bytes = array.array("i", [0])
        fcntl.ioctl(sock, termios.TIOCOUTQ, pending_bytes, True)
        if pending_bytes[0] == 0:
            return
        time.sleep(0.01)
    raise RuntimeError("survivor did not acknowledge split request prefix")

pending = None
with socket.create_connection((vip, port), timeout=4, source_address=(src, int(source_port))) as sock:
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    for index, line in enumerate(sys.stdin, 1):
        command = line.strip()
        if command == "CLOSE" and pending is None:
            break
        mode, token = command.split(" ", 1)
        if mode not in {"GET", "SPLIT", "FINISH"} or not token.isascii() or not token.isalnum() or len(token) > 24 or index > 20:
            raise ValueError("invalid hold-client command")
        data = f"GET /case2/{token} HTTP/1.1\r\nHost: {vip}\r\nConnection: keep-alive\r\n\r\n".encode("ascii")
        if mode == "SPLIT":
            if pending is not None:
                raise ValueError("another split request is pending")
            sock.sendall(data[:-2])
            await_prefix_ack(sock)
            pending = token
            print(json.dumps({"token": token, "in_flight": True, "prefix_acknowledged": True}), flush=True)
            continue
        if mode == "FINISH":
            if pending != token:
                raise ValueError("no matching split request")
            sock.sendall(b"\r\n")
            pending = None
        else:
            if pending is not None:
                raise ValueError("finish split request before another GET")
            sock.sendall(data)
        response = http.client.HTTPResponse(sock)
        response.begin()
        payload = json.loads(response.read())
        backend = response.getheader("X-Backend-Id")
        if response.status != 200 or payload != {"backend": backend, "path": f"/case2/{token}"} or response.will_close:
            raise RuntimeError("held socket did not preserve request, backend identity, or keep-alive")
        print(json.dumps({"sequence": index, "token": token, "client_port": sock.getsockname()[1],
                          "status": response.status, "backend": backend, "socket_reconnects": 0,
                          "client_tcp_total_retrans": total_retransmissions(sock)}), flush=True)
