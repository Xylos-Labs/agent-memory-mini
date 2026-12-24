import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from agent_memory.api import Memory
from agent_memory.auth import TokenAuth, parse_tokens
from agent_memory.server import make_handler


def test_parse_tokens():
    assert parse_tokens(None) == {}
    assert parse_tokens("") == {}
    assert parse_tokens("a:read, b:write ,c:admin") == {
        "a": "read",
        "b": "write",
        "c": "admin",
    }
    with pytest.raises(ValueError):
        parse_tokens("a:superuser")
    with pytest.raises(ValueError):
        parse_tokens("no-role-here")


def test_token_auth_roles():
    auth = TokenAuth("main", {"reader": "read", "writer": "write"})
    assert auth.role_for("Bearer main") == "admin"
    assert auth.role_for("Bearer reader") == "read"
    assert auth.role_for("Bearer wrong") is None
    assert auth.role_for("") is None
    assert auth.allows("Bearer reader", "read") == "read"
    assert auth.allows("Bearer reader", "write") is None
    assert auth.allows("Bearer writer", "read") == "write"
    with pytest.raises(ValueError):
        TokenAuth("main", {"x": "root"})


@pytest.fixture()
def base(tmp_path):
    memory = Memory(tmp_path / "memory.jsonl")
    handler = make_handler(memory, "admin-token", {"reader": "read", "writer": "write"})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def call(base, path, token, data=None):
    req = urllib.request.Request(
        base + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_read_token_cannot_write(base):
    assert call(base, "/count", "reader")[0] == 200
    status, body = call(base, "/remember", "reader", {"text": "nope"})
    assert status == 403
    assert "write" in body["error"]


def test_write_and_admin_tokens(base):
    assert call(base, "/remember", "writer", {"text": "from writer"})[0] == 201
    assert call(base, "/remember", "admin-token", {"text": "from admin"})[0] == 201
    assert call(base, "/count", "reader")[1] == {"count": 2}
    assert call(base, "/count", "wrong")[0] == 401
