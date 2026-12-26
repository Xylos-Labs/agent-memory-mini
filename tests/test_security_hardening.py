"""Regression tests for the 2026-12-26 security audit fixes."""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from agent_memory import extract as extract_mod
from agent_memory import gitsync
from agent_memory.api import Memory
from agent_memory.server import MAX_LIMIT, make_handler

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


def call(base, path, data=None, raw_headers=None):
    body = json.dumps(data).encode() if data is not None else None
    headers = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
    headers.update(raw_headers or {})
    req = urllib.request.Request(base + path, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read()), resp.headers
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read()), exc.headers


def test_server_limit_is_capped_and_headers_set(base):
    for i in range(3):
        call(base, "/remember", data={"text": f"note {i}"})
    status, notes, headers = call(base, "/list?limit=999999")
    assert status == 200
    assert len(notes) == 3
    assert MAX_LIMIT == 500
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Cache-Control"] == "no-store"


def test_server_rejects_oversized_body_and_bad_types(base):
    status, _, _ = call(
        base, "/remember", data={"text": "x"}, raw_headers={"Content-Length": "2000000"}
    )
    assert status == 413
    assert call(base, "/remember", data={"text": {"nested": True}})[0] == 400
    assert call(base, "/remember", data={"text": "ok", "session": ["work"]})[0] == 400
    assert call(base, "/remember", data={"text": "ok", "session": "work"})[0] == 201


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "ftp://127.0.0.1:21", "http://user:pass@127.0.0.1:11434", "127.0.0.1"],
)
def test_ollama_url_scheme_and_credentials_rejected(url):
    with pytest.raises(extract_mod.ExtractionUnavailable):
        extract_mod.ollama_facts("hello world fact", url=url)


def test_ollama_response_size_capped(monkeypatch):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size=-1):
            return b"x" * size

    monkeypatch.setattr(
        extract_mod.urllib.request, "urlopen", lambda request, timeout: FakeResponse()
    )
    with pytest.raises(extract_mod.ExtractionUnavailable, match="too large"):
        extract_mod.ollama_facts("hello world fact", url="http://127.0.0.1:11434")


def test_git_remote_option_injection_rejected(tmp_path):
    with pytest.raises(gitsync.GitError):
        gitsync.init_git(tmp_path / "memory.jsonl", remote="--upload-pack=touch pwned")
    with pytest.raises(gitsync.GitError):
        gitsync.init_git(tmp_path / "memory.jsonl", remote="ext::sh -c id")


def test_git_invocation_disables_untrusted_config(monkeypatch, tmp_path):
    seen = {}

    class Result:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(argv, **kwargs):
        seen["argv"] = argv
        return Result()

    monkeypatch.setattr(gitsync.subprocess, "run", fake_run)
    monkeypatch.setattr(gitsync.shutil, "which", lambda name: "/usr/bin/git")
    gitsync._git(tmp_path, "status")
    argv = seen["argv"]
    assert "core.fsmonitor=false" in argv
    assert "core.hooksPath=.git/agent-memory-no-hooks" in argv
    assert "protocol.ext.allow=never" in argv
