"""Local HTTP server: `agent-memory serve` (issue #277).

Stdlib only. Binds 127.0.0.1 by default; every endpoint except
/health needs a bearer token. Endpoints mirror the CLI and reuse
the Python API, so notes written over HTTP are visible to the CLI
and the MCP server, and the other way round.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .api import Memory
from .audit import AUDIT_LOG_ENV, AuditLog
from .auth import TOKENS_ENV, TokenAuth, parse_tokens
from .ratelimit import RATE_LIMIT_ENV, RateLimiter, parse_rate_limit

TOKEN_ENV = "AGENT_MEMORY_TOKEN"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
MAX_BODY = 1_000_000
MAX_LIMIT = 500


def _int_param(params: dict, name: str, default: int) -> int:
    raw = params.get(name, [None])[0]
    if raw is None:
        return default
    value = int(raw)
    if value < 1:
        raise ValueError(name)
    return min(value, MAX_LIMIT)


def make_handler(
    memory: Memory,
    token: str,
    tokens: dict[str, str] | None = None,
    rate_limit: int | None = None,
    audit_log=None,
):
    auth = TokenAuth(token, tokens)
    limiter = RateLimiter(rate_limit) if rate_limit else None
    audit = (
        audit_log
        if isinstance(audit_log, AuditLog)
        else (AuditLog(audit_log) if audit_log else None)
    )

    class Handler(BaseHTTPRequestHandler):
        timeout = 30

        def log_message(self, *args):  # keep stdout clean
            pass

        def _send(self, status: int, payload, headers: dict | None = None) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            for name, value in (headers or {}).items():
                self.send_header(name, str(value))
            self.end_headers()
            self.wfile.write(body)
            if audit is not None:
                path = urlparse(self.path).path
                if path != "/health":
                    audit.record(
                        self.command,
                        path,
                        status,
                        getattr(self, "_audit_role", None),
                        self.client_address[0],
                    )

        def _rate_limited(self) -> bool:
            """Send 429 and return True when this client is over the limit."""
            if limiter is None:
                return False
            key = RateLimiter.client_key(
                self.client_address[0], self.headers.get("Authorization", "")
            )
            retry = limiter.allow(key)
            if retry is None:
                return False
            self._send(
                429,
                {"error": "rate limit exceeded"},
                headers={"Retry-After": retry},
            )
            return True

        def _require(self, required: str) -> str | None:
            """Return the caller role, or send 401/403 and return None."""
            header = self.headers.get("Authorization", "")
            role = auth.role_for(header)
            self._audit_role = role
            if role is None:
                self._send(401, {"error": "unauthorized"})
                return None
            if auth.allows(header, required) is None:
                self._send(403, {"error": f"forbidden: {required} role required"})
                return None
            return role

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            if parsed.path == "/health":
                return self._send(200, {"status": "ok"})
            if self._rate_limited():
                return
            if self._require("read") is None:
                return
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
            if self._rate_limited():
                return
            if self._require("write") is None:
                return
            if parsed.path != "/remember":
                return self._send(404, {"error": "not found"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._send(400, {"error": "invalid Content-Length"})
            if length < 0 or length > MAX_BODY:
                return self._send(413, {"error": "request body too large"})
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, TypeError):
                return self._send(400, {"error": "invalid JSON body"})
            if not isinstance(data, dict) or not isinstance(data.get("text"), str):
                return self._send(400, {"error": "text is required"})
            if not data["text"].strip():
                return self._send(400, {"error": "text is required"})
            session = data.get("session")
            if session is not None and not isinstance(session, str):
                return self._send(400, {"error": "session must be a string"})
            tags = data.get("tags")
            if tags is not None and not (
                isinstance(tags, list) and all(isinstance(t, str) for t in tags)
            ):
                return self._send(400, {"error": "tags must be a list of strings"})
            try:
                record = memory.remember(data["text"], tags=tags, session=session)
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(201, record)

    return Handler


def serve(
    store=None,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    token: str | None = None,
    tokens: dict[str, str] | None = None,
    rate_limit: int | None = None,
    audit_log=None,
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
    if tokens is None:
        tokens = parse_tokens(os.environ.get(TOKENS_ENV))
    if rate_limit is None:
        rate_limit = parse_rate_limit(os.environ.get(RATE_LIMIT_ENV))
    if audit_log is None:
        audit_log = os.environ.get(AUDIT_LOG_ENV) or None
    memory = Memory(store)
    httpd = ThreadingHTTPServer(
        (host, port),
        make_handler(memory, token, tokens, rate_limit=rate_limit, audit_log=audit_log),
    )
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
