import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from agent_memory.api import Memory
from agent_memory.server import make_handler

TOKEN = "test-token"


@pytest.fixture()
def base(tmp_path):
    memory = Memory(tmp_path / "memory.jsonl")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(memory, TOKEN))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def call(base, path, token=TOKEN, data=None):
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


def test_health_no_auth(base):
    with urllib.request.urlopen(base + "/health", timeout=5) as resp:
        assert resp.status == 200
        assert json.loads(resp.read()) == {"status": "ok"}


def test_auth_required(base):
    assert call(base, "/count", token="wrong")[0] == 401
    req = urllib.request.Request(base + "/count")
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req, timeout=5)
    assert exc.value.code == 401


def test_remember_recall_search_list_count(base):
    status, rec = call(
        base, "/remember", data={"text": "deploys go through staging", "tags": ["ops"]}
    )
    assert status == 201 and rec["text"] == "deploys go through staging"
    call(base, "/remember", data={"text": "login bug fixed in auth"})
    assert call(base, "/count")[1] == {"count": 2}
    hits = call(base, "/recall?q=deploy+staging")[1]
    assert hits and "staging" in hits[0]["text"]
    hits = call(base, "/recall?q=deployment&semantic=true")[1]
    assert isinstance(hits, list)
    hits = call(base, "/search?q=login")[1]
    assert hits and "login" in hits[0]["text"]
    notes = call(base, "/list?limit=1")[1]
    assert len(notes) == 1


def test_errors(base):
    assert call(base, "/remember", data={})[0] == 400
    assert call(base, "/remember", data={"text": "x", "tags": "ops"})[0] == 400
    assert call(base, "/nope")[0] == 404
    assert call(base, "/list?limit=0")[0] == 400
    assert call(base, "/list?limit=abc")[0] == 400
