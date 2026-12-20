"""Local HTTP server: `agent-memory serve` (issue #277).

Stdlib only. Binds 127.0.0.1 by default; every endpoint except
/health needs a bearer token. Endpoints mirror the CLI and reuse
the Python API, so notes written over HTTP are visible to the CLI
and the MCP server, and the other way round.
"""

from __future__ import annotations

import json
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .api import Memory

TOKEN_ENV = "AGENT_MEMORY_TOKEN"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _int_param(params: dict, name: str, default: int) -> int:
    raw = params.get(name, [None])[0]
    if raw is None:
        return default
    value = int(raw)
    if value < 1:
        raise ValueError(name)
    return value


def make_handler(memory: Memory, token: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep stdout clean
            pass

        def _send(self, status: int, payload) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authed(self) -> bool:
            header = self.headers.get("Authorization", "")
            return secrets.compare_digest(header, f"Bearer {token}")

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            if parsed.path == "/health":
                return self._send(200, {"status": "ok"})
            if not self._authed():
                return self._send(401, {"error": "unauthorized"})
            try:
                if parsed.path == "/recall":
                    q = params.get("q", [""])[0]
                    semantic = params.get("semantic", [""])[0].lower() in ("1", "true", "yes")
                    return self._send(
                        200,
                        memory.recall(q, limit=_int_param(params, "limit", 5), semantic=semantic),
                    )
                if parsed.path == "/search":
                    q = params.get("q", [""])[0]
                    return self._send(200, memory.search(q, limit=_int_param(params, "limit", 10)))
                if parsed.path == "/list":
                    return self._send(200, memory.list(limit=_int_param(params, "limit", 20)))
                if parsed.path == "/count":
                    return self._send(200, {"count": memory.count()})
            except ValueError:
                return self._send(400, {"error": "limit must be a positive integer"})
            return self._send(404, {"error": "not found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if not self._authed():
                return self._send(401, {"error": "unauthorized"})
            if parsed.path != "/remember":
                return self._send(404, {"error": "not found"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, TypeError):
                return self._send(400, {"error": "invalid JSON body"})
            if not isinstance(data, dict) or not str(data.get("text", "")).strip():
                return self._send(400, {"error": "text is required"})
            tags = data.get("tags")
            if tags is not None and not (
                isinstance(tags, list) and all(isinstance(t, str) for t in tags)
            ):
                return self._send(400, {"error": "tags must be a list of strings"})
            try:
                record = memory.remember(str(data["text"]), tags=tags, session=data.get("session"))
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(201, record)

    return Handler


def serve(
    store=None, *, host: str = "127.0.0.1", port: int = 8765, token: str | None = None
) -> int:
    if not token:
        token = secrets.token_urlsafe(24)
        print(f"Generated bearer token: {token}", flush=True)
    if host not in LOCAL_HOSTS:
        print(
            f"warning: binding {host} exposes the store beyond this machine; keep the token secret",
            file=sys.stderr,
            flush=True,
        )
    memory = Memory(store)
    httpd = ThreadingHTTPServer((host, port), make_handler(memory, token))
    print(
        f"agent-memory serve on http://{host}:{httpd.server_address[1]} (Ctrl-C to stop)",
        flush=True,
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("stopped", flush=True)
    finally:
        httpd.server_close()
    return 0
