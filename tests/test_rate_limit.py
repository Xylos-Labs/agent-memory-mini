import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from agent_memory.api import Memory
from agent_memory.ratelimit import RateLimiter, parse_rate_limit
from agent_memory.server import make_handler


def test_parse_rate_limit():
    assert parse_rate_limit(None) is None
    assert parse_rate_limit("") is None
    assert parse_rate_limit("120") == 120
    with pytest.raises(ValueError):
        parse_rate_limit("0")
    with pytest.raises(ValueError):
        parse_rate_limit("lots")


def test_limiter_window():
    now = [1000.0]
    limiter = RateLimiter(2, window=60.0, clock=lambda: now[0])
    assert limiter.allow("a") is None
    assert limiter.allow("a") is None
    assert limiter.allow("a") is not None
    assert limiter.allow("b") is None
    now[0] += 61.0
    assert limiter.allow("a") is None


@pytest.fixture()
def base(tmp_path):
    memory = Memory(tmp_path / "memory.jsonl")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(memory, "tok", rate_limit=2))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def call(base, path, token="tok"):
    req = urllib.request.Request(base + path, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.headers, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, json.loads(exc.read())


def test_server_returns_429_with_retry_after(base):
    assert call(base, "/count")[0] == 200
    assert call(base, "/count")[0] == 200
    status, headers, body = call(base, "/count")
    assert status == 429
    assert int(headers["Retry-After"]) >= 1
    assert "rate limit" in body["error"]
    # Health is never limited, and another token has its own budget
    # (it still fails auth, but with 401 rather than 429).
    with urllib.request.urlopen(base + "/health", timeout=5) as resp:
        assert resp.status == 200
    assert call(base, "/count", token="other")[0] == 401
