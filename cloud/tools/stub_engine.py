"""冒烟用引擎桩（标准库）：模拟 Python 引擎，可选注册到 Nacos（服务名 parallax-engine）。

端点：
  GET  /health, /ready        回显实例名与收到的追踪/身份头
  GET  /api/v1/meta           回显实例名与收到的头
  POST /api/v1/audits         回显 body 长度并返回 {"run_id": ...}
  GET  /api/v1/audits/<id>/events  分块 SSE（间隔 --sse-delay 秒）
  POST /api/v1/platform-worker/{execute,cancel}  返回 202
  其它                        回显 JSON
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HEADER_ECHO = (
    "x-trace-id",
    "traceparent",
    "x-parallax-operator",
    "x-parallax-credential-id",
    "x-internal-token",
    "last-event-id",
)


class State:
    instance = "A"
    sse_delay = 1.0
    nacos = ""
    nacos_service = "parallax-engine"
    nacos_group = "DEFAULT_GROUP"
    ip = "127.0.0.1"
    port = 8000
    counter = 0
    run_prefix = uuid.uuid4().hex[:8]
    lock = threading.Lock()

    @classmethod
    def next_run_id(cls) -> str:
        with cls.lock:
            cls.counter += 1
            return f"stub-{cls.instance.lower()}-{cls.run_prefix}-{cls.counter}"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002 - 保持简洁，不打印访问日志
        return

    def _echo_headers(self) -> dict[str, str]:
        out = {}
        for name in HEADER_ECHO:
            value = self.headers.get(name)
            if value is not None:
                out[name] = value
        return out

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length > 0 else b""

    def do_GET(self):  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        if path in {"/health", "/ready"}:
            self._json(200, {
                "status": "ok" if path == "/health" else "ready",
                "instance": State.instance,
                "received": self._echo_headers(),
            })
            return
        if path == "/api/v1/meta":
            self._json(200, {
                "version": "stub-engine",
                "instance": State.instance,
                "received": self._echo_headers(),
            })
            return
        if path.startswith("/api/v1/audits/") and path.endswith("/events"):
            self._sse()
            return
        self._json(200, {
            "service": "stub-engine",
            "instance": State.instance,
            "path": path,
            "received": self._echo_headers(),
        })

    def do_POST(self):  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        body = self._read_body()
        if path == "/api/v1/audits":
            self._json(202, {
                "run_id": State.next_run_id(),
                "instance": State.instance,
                "len": len(body),
                "received": self._echo_headers(),
            })
            return
        if path.startswith("/api/v1/platform-worker/"):
            self._json(202, {"accepted": True, "instance": State.instance, "len": len(body)})
            return
        self._json(200, {
            "service": "stub-engine",
            "instance": State.instance,
            "path": path,
            "len": len(body),
            "received": self._echo_headers(),
        })

    def do_DELETE(self):  # noqa: N802
        self._json(202, {"canceled": True, "instance": State.instance})

    def _sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        def chunk(data: bytes) -> None:
            self.wfile.write(f"{len(data):x}\r\n".encode("ascii") + data + b"\r\n")
            self.wfile.flush()

        try:
            first = {"instance": State.instance, "seq": 1, "received": self._echo_headers()}
            chunk(f"data: {json.dumps(first)}\n\n".encode())
            time.sleep(State.sse_delay)
            chunk(f"data: {json.dumps({'instance': State.instance, 'seq': 2})}\n\n".encode())
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


def _nacos_request(url: str, params: dict[str, str], method: str) -> int | None:
    query = urllib.parse.urlencode(params)
    if method == "POST" or method == "PUT":
        request = urllib.request.Request(
            f"{url}?{query}", data=b"", method=method
        )
    else:
        request = urllib.request.Request(f"{url}?{query}", method=method)
    try:
        with urllib.request.urlopen(request, timeout=3.0) as response:  # noqa: S310 - 本地地址
            response.read()
            return response.status
    except Exception as exc:  # noqa: BLE001 - 桩：失败只打印
        print(f"[stub-engine] nacos {method} failed: {exc}", file=sys.stderr, flush=True)
        return None


def _register() -> None:
    base = State.nacos.rstrip("/") + "/nacos/v1/ns/instance"
    params = {
        "serviceName": State.nacos_service,
        "groupName": State.nacos_group,
        "ip": State.ip,
        "port": str(State.port),
        "ephemeral": "true",
        "healthy": "true",
        "enabled": "true",
    }
    _nacos_request(base, params, "POST")


def _heartbeat_loop(stop: threading.Event) -> None:
    base = State.nacos.rstrip("/") + "/nacos/v1/ns/instance/beat"
    beat = json.dumps({
        "cluster": "DEFAULT",
        "ip": State.ip,
        "port": State.port,
        "serviceName": State.nacos_service,
        "metadata": {},
        "scheduled": True,
        "period": 3,
    })
    params = {
        "serviceName": State.nacos_service,
        "groupName": State.nacos_group,
        "ip": State.ip,
        "port": str(State.port),
        "ephemeral": "true",
        "beat": beat,
    }
    while not stop.wait(3.0):
        status = _nacos_request(base, params, "PUT")
        if status != 200:
            # Nacos 重启 / 实例过期：重新注册
            _register()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Parallax 冒烟用引擎桩")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--instance", default="A")
    parser.add_argument("--sse-delay", type=float, default=1.0)
    parser.add_argument("--nacos", default="", help="Nacos 地址，如 http://127.0.0.1:8848")
    parser.add_argument("--ip", default="127.0.0.1")
    parser.add_argument("--service", default="parallax-engine")
    args = parser.parse_args(argv)

    State.instance = args.instance
    State.sse_delay = args.sse_delay
    State.nacos = args.nacos
    State.ip = args.ip
    State.port = args.port
    State.nacos_service = args.service

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    stop = threading.Event()
    if args.nacos:
        _register()
        threading.Thread(target=_heartbeat_loop, args=(stop,), daemon=True).start()

    def shutdown(*_args):
        stop.set()
        if args.nacos:
            base = args.nacos.rstrip("/") + "/nacos/v1/ns/instance"
            _nacos_request(base, {
                "serviceName": State.nacos_service,
                "groupName": State.nacos_group,
                "ip": State.ip,
                "port": str(State.port),
                "ephemeral": "true",
            }, "DELETE")
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)
    print(f"stub-engine {State.instance} listening on {args.port}", flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
