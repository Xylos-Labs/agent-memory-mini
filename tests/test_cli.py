"""CLI tests: run as a subprocess exactly as a user would."""

import csv
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

from agent_memory import __version__


def _run(tmp_path, *args, store_path=None, input_text=None):
    store = store_path or tmp_path / "memory.jsonl"
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(store), *args],
        capture_output=True,
        text=True,
        cwd=".",
        input=input_text,
        check=False,
    )


def test_cli_version_without_subcommand(tmp_path):
    result = _run(tmp_path, "--version")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"agent-memory {__version__}"
    assert not (tmp_path / "memory.jsonl").exists()


@pytest.fixture(params=[False, True], ids=["missing-file", "zero-byte-file"])
def empty_store_dir(tmp_path, request):
    if request.param:
        (tmp_path / "memory.jsonl").touch()
    return tmp_path


@pytest.mark.parametrize("args", [("recall", "x"), ("list",)], ids=["recall", "list"])
def test_cli_empty_store_returns_no_records(empty_store_dir, args):
    r = _run(empty_store_dir, *args)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == []


def test_cli_summary_empty_store(empty_store_dir):
    r = _run(empty_store_dir, "summary")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["total"] == 0


@pytest.mark.parametrize("record_id", ["abc12345", "ABC1"])
@pytest.mark.parametrize("command", [("show",), ("forget", "--dry-run")], ids=["show", "preview"])
def test_cli_preview_one_note(tmp_path, command, record_id):
    note = {
        "id": "abc12345",
        "timestamp": "2026-01-01T00:00:00+00:00",
        "session": "work",
        "text": "one note",
        "tags": ["bug"],
    }
    store = tmp_path / "memory.jsonl"
    store.write_text(json.dumps(note) + "\n", encoding="utf-8")
    before = store.read_bytes()

    result = _run(tmp_path, *command, record_id)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == note
    assert store.read_bytes() == before


@pytest.mark.parametrize("record_id", ["deadbeef", "abc"])
@pytest.mark.parametrize("command", [("show",), ("forget", "--dry-run")], ids=["show", "preview"])
def test_cli_preview_requires_a_unique_match(tmp_path, command, record_id):
    store = tmp_path / "memory.jsonl"
    store.write_text('{"id": "abc12345"}\n{"id": "abc23456"}\n', encoding="utf-8")
    before = store.read_bytes()

    result = _run(tmp_path, *command, record_id)
    assert result.returncode == 2
    assert result.stdout == ""
    assert f"no unique note with id {record_id!r}" in result.stderr
    assert store.read_bytes() == before


def test_cli_show_missing_store_does_not_create_it(tmp_path):
    result = _run(tmp_path, "show", "abc12345")
    assert result.returncode == 2
    assert not (tmp_path / "memory.jsonl").exists()


def test_cli_forget_empty_store(empty_store_dir):
    record_id = "a1b2c3d4"
    r = _run(empty_store_dir, "forget", record_id)
    assert r.returncode == 2
    assert "no record" in r.stderr
    assert record_id in r.stderr


def test_cli_export_empty_store(empty_store_dir):
    out = empty_store_dir / "out.csv"
    r = _run(empty_store_dir, "export", "--out", str(out))
    assert r.returncode == 0, r.stderr
    assert out.read_text(encoding="utf-8").splitlines() == [
        "id,timestamp,session,text,tags",
    ]


def test_cli_init_creates_store_and_prints_path(tmp_path):
    store = tmp_path / "new" / "nested" / "memory.jsonl"
    result = _run(tmp_path, "init", store_path=store)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"Store ready at {store}"
    assert store.is_file()
    assert store.read_text(encoding="utf-8") == ""


def test_cli_init_is_idempotent_without_losing_data(tmp_path):
    store = tmp_path / "memory.jsonl"
    first = _run(tmp_path, "init")
    assert first.returncode == 0, first.stderr

    saved = _run(tmp_path, "remember", "keep this note")
    assert saved.returncode == 0, saved.stderr
    content = store.read_bytes()

    second = _run(tmp_path, "init")

    assert second.returncode == 0, second.stderr
    assert second.stdout.strip() == f"Store ready at {store}"
    assert store.read_bytes() == content


def test_cli_remember_recall_forget(tmp_path):
    r = _run(tmp_path, "remember", "fixed login bug", "--tags", "bug,auth")
    assert r.returncode == 0, r.stderr
    record = json.loads(r.stdout)
    assert record["text"] == "fixed login bug"

    r = _run(tmp_path, "recall", "login")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)[0]["id"] == record["id"]

    r = _run(tmp_path, "forget", record["id"])
    assert r.returncode == 0, r.stderr
    r = _run(tmp_path, "recall", "login")
    assert json.loads(r.stdout) == []


def test_cli_remember_empty_fails(tmp_path):
    r = _run(tmp_path, "remember", "   ")
    assert r.returncode == 2
    assert "empty" in r.stderr


def test_cli_remember_stdin_saves_piped_text(tmp_path):
    r = _run(tmp_path, "remember", "--stdin", "--tags", "bug", input_text="  fixed login bug\n")
    assert r.returncode == 0, r.stderr
    record = json.loads(r.stdout)
    assert record["text"] == "fixed login bug"
    assert record["tags"] == ["bug"]


def test_cli_remember_empty_stdin_fails(tmp_path):
    r = _run(tmp_path, "remember", "--stdin", input_text="   \n")
    assert r.returncode == 2
    assert "empty" in r.stderr


def test_cli_remember_stdin_with_text_fails(tmp_path):
    r = _run(tmp_path, "remember", "fixed login bug", "--stdin", input_text="piped text")
    assert r.returncode == 2
    assert "--stdin cannot be used with a text argument" in r.stderr


def test_cli_forget_dry_run_leaves_record(tmp_path):
    r = _run(tmp_path, "remember", "fixed login bug", "--tags", "bug,auth")
    record = json.loads(r.stdout)
    store_file = tmp_path / "memory.jsonl"
    before = store_file.read_text(encoding="utf-8")
    r = _run(tmp_path, "forget", record["id"], "--dry-run")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == record
    assert store_file.read_text(encoding="utf-8") == before
    r = _run(tmp_path, "forget", record["id"])
    assert r.returncode == 0, r.stderr
    assert json.loads(_run(tmp_path, "recall", "login").stdout) == []


def test_cli_forget_dry_run_missing_id_fails(tmp_path):
    r = _run(tmp_path, "forget", "nope1234", "--dry-run")
    assert r.returncode == 2
    assert "no unique note with id 'nope1234'" in r.stderr


def test_cli_remember_date_backdates_note(tmp_path):
    r = _run(tmp_path, "remember", "met the client", "--date", "2026-11-20T10:00:00+00:00")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["timestamp"] == "2026-11-20T10:00:00+00:00"
    r = _run(tmp_path, "list", "--days", "30")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert [note["text"] for note in out] == ["met the client"]
    assert out[0]["timestamp"] == "2026-11-20T10:00:00+00:00"


def test_cli_remember_invalid_date_fails(tmp_path):
    r = _run(tmp_path, "remember", "met the client", "--date", "not-a-date")
    assert r.returncode == 2
    assert "ISO 8601" in r.stderr


def test_cli_recall_limit_zero_fails(tmp_path):
    r = _run(tmp_path, "recall", "x", "--limit", "0")
    assert r.returncode == 2
    assert "--limit must be a positive integer" in r.stderr


def test_cli_list_limit_negative_fails(tmp_path):
    r = _run(tmp_path, "list", "--limit", "-1")
    assert r.returncode == 2
    assert "--limit must be a positive integer" in r.stderr


def test_cli_recall_session_filter(tmp_path):
    _run(tmp_path, "remember", "fixed login bug", "--session", "auth")
    _run(tmp_path, "remember", "fixed login bug", "--session", "billing")
    r = _run(tmp_path, "recall", "login", "--session", "auth")
    out = json.loads(r.stdout)
    assert len(out) == 1 and out[0]["session"] == "auth"


def test_cli_recall_sort_recency(tmp_path):
    _run(tmp_path, "remember", "login bug fixed")
    _run(tmp_path, "remember", "login page style")
    r = _run(tmp_path, "recall", "login bug", "--sort", "recency")
    assert r.returncode == 0, r.stderr
    assert [row["text"] for row in json.loads(r.stdout)] == [
        "login page style",
        "login bug fixed",
    ]
    r = _run(tmp_path, "recall", "login bug", "--sort", "score")
    assert r.returncode == 0, r.stderr
    assert [row["text"] for row in json.loads(r.stdout)] == [
        "login bug fixed",
        "login page style",
    ]


def test_cli_recall_sort_invalid_value_fails(tmp_path):
    r = _run(tmp_path, "recall", "login", "--sort", "oldest")
    assert r.returncode == 2
    assert "invalid choice" in r.stderr


@pytest.mark.parametrize("sort", ["score", "recency"])
def test_cli_recall_exact_combines_with_filters(tmp_path, sort):
    now = datetime.now(timezone.utc)
    rows = [
        ("Login Bug first", 5, "work", ["bug", "auth"]),
        ("LOGIN BUG second", 3, "work", ["bug", "auth"]),
        ("login bug before range", 10, "work", ["bug", "auth"]),
        ("login bug outside days", 8, "work", ["bug", "auth"]),
        ("login bug after range", 1, "work", ["bug", "auth"]),
        ("login bug other session", 3, "home", ["bug", "auth"]),
        ("login bug missing tag", 3, "work", ["auth"]),
        ("login bug missing tags", 3, "work", ["bug"]),
        ("bug in login flow", 3, "work", ["bug", "auth"]),
        ("unrelated text", 3, "work", ["bug", "auth", "login bug"]),
    ]
    notes = [
        {
            "text": text,
            "timestamp": (now - timedelta(days=age)).isoformat(),
            "session": session,
            "tags": tags,
        }
        for text, age, session, tags in rows
    ]
    (tmp_path / "memory.jsonl").write_text(
        "".join(json.dumps(note) + "\n" for note in notes), encoding="utf-8"
    )
    filters = [
        "--session",
        "work",
        "--tag",
        "bug",
        "--tags",
        "auth",
        "--days",
        "7",
        "--sort",
        sort,
        "--limit",
        "20",
        "--after",
        (now - timedelta(days=9)).date().isoformat(),
        "--before",
        (now - timedelta(days=2)).date().isoformat(),
    ]

    result = _run(tmp_path, "recall", "--exact", "login bug", *filters)
    assert result.returncode == 0, result.stderr
    assert [note["text"] for note in json.loads(result.stdout)] == [
        "LOGIN BUG second",
        "Login Bug first",
    ]


def test_cli_recall_tag_filter(tmp_path):
    _run(tmp_path, "remember", "fixed login bug", "--tags", "bug,auth")
    _run(tmp_path, "remember", "login page copy", "--tags", "copy")
    r = _run(tmp_path, "recall", "login", "--tag", "bug")
    out = json.loads(r.stdout)
    assert len(out) == 1 and "bug" in out[0]["tags"]


def test_cli_list_tags_requires_all_tags(tmp_path):
    _run(tmp_path, "remember", "fixed login bug", "--tags", "bug,auth")
    _run(tmp_path, "remember", "login page copy", "--tags", "copy,auth")
    _run(tmp_path, "remember", "fixed logout bug", "--tags", "bug")
    r = _run(tmp_path, "list", "--tags", "bug,auth")
    assert r.returncode == 0, r.stderr
    assert [row["text"] for row in json.loads(r.stdout)] == ["fixed login bug"]
    r = _run(tmp_path, "list", "--tags", "Bug, AUTH ")
    assert r.returncode == 0, r.stderr
    assert [row["text"] for row in json.loads(r.stdout)] == ["fixed login bug"]


def test_cli_recall_tags_requires_all_tags(tmp_path):
    _run(tmp_path, "remember", "fixed login bug", "--tags", "bug,auth")
    _run(tmp_path, "remember", "login page copy", "--tags", "copy,auth")
    r = _run(tmp_path, "recall", "login", "--tags", "bug,auth")
    assert r.returncode == 0, r.stderr
    assert [row["text"] for row in json.loads(r.stdout)] == ["fixed login bug"]


@pytest.mark.parametrize("days", ["0", "-1"])
def test_cli_recall_rejects_non_positive_days(tmp_path, days):
    result = _run(tmp_path, "recall", "login", "--days", days)
    assert result.returncode == 2
    assert result.stderr.strip() == "error: --days must be a positive integer"


def test_cli_recall_before_after_date_filters(tmp_path):
    notes = [
        {
            "id": "aaaa0001",
            "timestamp": "2026-11-01T09:00:00+00:00",
            "session": "work",
            "text": "login on first",
            "tags": ["auth"],
        },
        {
            "id": "aaaa0002",
            "timestamp": "2026-11-15T09:00:00+00:00",
            "session": "work",
            "text": "login mid month",
            "tags": ["auth"],
        },
        {
            "id": "aaaa0003",
            "timestamp": "2026-11-30T09:00:00+00:00",
            "session": "work",
            "text": "login end of month",
            "tags": ["auth"],
        },
    ]
    (tmp_path / "memory.jsonl").write_text(
        "".join(json.dumps(n) + "\n" for n in notes), encoding="utf-8"
    )
    r = _run(tmp_path, "recall", "login", "--after", "2026-11-01", "--before", "2026-11-30")
    assert r.returncode == 0, r.stderr
    assert {n["id"] for n in json.loads(r.stdout)} == {"aaaa0001", "aaaa0002", "aaaa0003"}
    r = _run(tmp_path, "recall", "login", "--after", "2026-11-15")
    assert {n["id"] for n in json.loads(r.stdout)} == {"aaaa0002", "aaaa0003"}
    r = _run(tmp_path, "recall", "login", "--before", "2026-11-15")
    assert {n["id"] for n in json.loads(r.stdout)} == {"aaaa0001", "aaaa0002"}


def test_cli_recall_invalid_date_fails(tmp_path):
    r = _run(tmp_path, "recall", "login", "--after", "15-11-2026")
    assert r.returncode == 2
    assert "--after must be a YYYY-MM-DD date" in r.stderr


def test_cli_recall_days_keeps_filters_and_ranking(tmp_path):
    now = datetime.now(timezone.utc)
    rows = [
        ("old login token", 20, "work", ["auth"]),
        ("login token", 5, "work", ["auth"]),
        ("login first", 4, "work", ["auth"]),
        ("login token elsewhere", 3, "home", ["auth"]),
        ("login token unrelated tag", 2, "work", ["docs"]),
        ("login newest", 1, "work", ["auth"]),
    ]
    notes = [
        {
            "text": text,
            "timestamp": (now - timedelta(days=age)).isoformat(),
            "session": session,
            "tags": tags,
        }
        for text, age, session, tags in rows
    ]
    (tmp_path / "memory.jsonl").write_text(
        "".join(json.dumps(note) + "\n" for note in notes), encoding="utf-8"
    )

    result = _run(
        tmp_path, "recall", "login token", "--days", "7", "--session", "work", "--tag", "auth"
    )
    assert result.returncode == 0, result.stderr
    assert [r["text"] for r in json.loads(result.stdout)] == [
        "login token",
        "login newest",
        "login first",
    ]


def test_cli_export_csv(tmp_path):
    _run(tmp_path, "remember", "fixed login bug", "--tags", "bug,auth")
    out = tmp_path / "out.csv"
    r = _run(tmp_path, "export", "--out", str(out))
    assert r.returncode == 0
    rows = out.read_text().strip().splitlines()
    assert rows[0] == "id,timestamp,session,text,tags"
    assert "fixed login bug" in rows[1] and "auth;bug" in rows[1]


def test_cli_export_jsonl(tmp_path):
    expected = []
    for text in ("first\nsecond line", "another note"):
        result = _run(tmp_path, "remember", text, "--tags", "a,b", "--session", "work")
        expected.append(json.loads(result.stdout))
    _run(tmp_path, "remember", "personal note", "--session", "home")
    out = tmp_path / "work.jsonl"
    result = _run(tmp_path, "export", "--format", "jsonl", "--session", "work", "--out", str(out))
    assert result.returncode == 0, result.stderr
    assert [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()] == expected


def test_cli_export_json(tmp_path):
    expected = []
    for text in ("first\nsecond line", "another note"):
        result = _run(tmp_path, "remember", text, "--tags", "a,b", "--session", "work")
        expected.append(json.loads(result.stdout))
    _run(tmp_path, "remember", "personal note", "--session", "home")
    out = tmp_path / "work.json"
    result = _run(tmp_path, "export", "--format", "json", "--session", "work", "--out", str(out))
    assert result.returncode == 0, result.stderr
    assert json.loads(out.read_text(encoding="utf-8")) == expected


@pytest.mark.parametrize("fmt", ["csv", "jsonl", "json"])
@pytest.mark.parametrize(
    "filters, expected",
    [
        ([], ["recent work bug", "recent home bug", "recent work idea"]),
        (["--session", "work", "--tag", "bug"], ["recent work bug"]),
    ],
)
def test_cli_export_days(tmp_path, fmt, filters, expected):
    now = datetime.now(timezone.utc)
    for age, session, tag, note in [
        (31, "work", "bug", "old work bug"),
        (29, "work", "bug", "recent work bug"),
        (2, "home", "bug", "recent home bug"),
        (1, "work", "idea", "recent work idea"),
    ]:
        written = _run(
            tmp_path,
            "remember",
            note,
            "--session",
            session,
            "--tags",
            tag,
            "--date",
            (now - timedelta(days=age)).isoformat(),
        )
        assert written.returncode == 0, written.stderr

    result = _run(tmp_path, "export", "--days", "30", "--format", fmt, *filters)
    assert result.returncode == 0, result.stderr
    if fmt == "csv":
        records = list(csv.DictReader(result.stdout.splitlines()))
    elif fmt == "jsonl":
        records = [json.loads(line) for line in result.stdout.splitlines()]
    else:
        records = json.loads(result.stdout)
    assert [r["text"] for r in records] == expected
    if not filters:
        listed = _run(tmp_path, "list", "--days", "30", "--reverse")
        assert listed.returncode == 0, listed.stderr
        assert [r["text"] for r in json.loads(listed.stdout)] == expected


@pytest.mark.parametrize("days", ["0", "-1"])
def test_cli_export_days_rejects_nonpositive_values(tmp_path, days):
    out = tmp_path / "notes.json"
    out.write_text("keep this", encoding="utf-8")
    result = _run(tmp_path, "export", "--days", days, "--out", str(out))
    assert result.returncode == 2
    assert result.stderr.strip() == "error: --days must be a positive integer"
    assert out.read_text(encoding="utf-8") == "keep this"


def test_cli_export_unknown_format(tmp_path):
    result = _run(tmp_path, "export", "--format", "xml")
    assert result.returncode == 2
    assert "invalid choice" in result.stderr


def test_cli_export_tag_filter(tmp_path):
    _run(tmp_path, "remember", "fixed login bug", "--tags", "bug,auth")
    _run(tmp_path, "remember", "login page copy", "--tags", "copy,auth")
    out = tmp_path / "bugs.csv"
    r = _run(tmp_path, "export", "--tag", "bug", "--out", str(out))
    assert r.returncode == 0, r.stderr
    rows = out.read_text().strip().splitlines()
    assert len(rows) == 2
    assert "fixed login bug" in rows[1]
    out = tmp_path / "bugs.jsonl"
    r = _run(tmp_path, "export", "--format", "jsonl", "--tag", "Bug", "--out", str(out))
    assert r.returncode == 0, r.stderr
    assert [json.loads(line)["text"] for line in out.read_text().splitlines()] == [
        "fixed login bug",
    ]


def test_cli_summary_counts(tmp_path):
    _run(tmp_path, "remember", "a", "--tags", "bug")
    _run(tmp_path, "remember", "b", "--tags", "bug")
    r = _run(tmp_path, "summary", "--days", "7")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["total"] == 2
    assert out["by_tag"] == {"bug": 2}


def test_cli_summary_session_filter(tmp_path):
    _run(tmp_path, "remember", "a", "--tags", "bug", "--session", "work")
    _run(tmp_path, "remember", "b", "--tags", "bug", "--session", "work")
    _run(tmp_path, "remember", "c", "--tags", "copy", "--session", "home")
    r = _run(tmp_path, "summary", "--session", "work", "--days", "7")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["total"] == 2
    assert out["by_tag"] == {"bug": 2}
    assert out["by_session"] == {"work": 2}
    assert [note["text"] for note in out["latest"]] == ["b", "a"]
    r = _run(tmp_path, "summary", "--days", "7")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["total"] == 3
    assert out["by_session"] == {"work": 2, "home": 1}


def test_cli_summary_top_limits_tag_and_session_lists(tmp_path):
    _run(tmp_path, "remember", "a", "--tags", "bug,auth", "--session", "work")
    _run(tmp_path, "remember", "b", "--tags", "bug", "--session", "work")
    _run(tmp_path, "remember", "c", "--tags", "copy", "--session", "home")
    _run(tmp_path, "remember", "d", "--tags", "docs", "--session", "other")
    r = _run(tmp_path, "summary", "--top", "2")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert list(out["by_tag"].items()) == [("bug", 2), ("auth", 1)]
    assert list(out["by_session"].items()) == [("work", 2), ("home", 1)]


def test_cli_summary_top_zero_fails(tmp_path):
    r = _run(tmp_path, "summary", "--top", "0")
    assert r.returncode == 2
    assert "--top must be a positive integer" in r.stderr


def test_cli_list_reverse_with_filters_and_limit(tmp_path):
    now = datetime.now(timezone.utc)
    rows = [
        ("too old", 8, "work", ["bug"]),
        ("outside limit", 5, "work", ["bug"]),
        ("older match", 4, "work", ["bug"]),
        ("another session", 3, "home", ["bug"]),
        ("another tag", 2, "work", ["docs"]),
        ("newest match", 1, "work", ["bug"]),
    ]
    notes = [
        {
            "text": text,
            "timestamp": (now - timedelta(days=age)).isoformat(),
            "session": session,
            "tags": tags,
        }
        for text, age, session, tags in rows
    ]
    (tmp_path / "memory.jsonl").write_text(
        "".join(json.dumps(note) + "\n" for note in notes), encoding="utf-8"
    )
    filters = ["--session", "work", "--tag", "bug", "--days", "7"]
    for extra, expected in [
        (["--limit", "2"], ["newest match", "older match"]),
        (["--reverse", "--limit", "2"], ["older match", "newest match"]),
        (["--reverse"], ["outside limit", "older match", "newest match"]),
    ]:
        result = _run(tmp_path, "list", *filters, *extra)
        assert result.returncode == 0, result.stderr
        assert [note["text"] for note in json.loads(result.stdout)] == expected


def test_cli_list_days(tmp_path):
    now = datetime.now(timezone.utc)
    notes = [
        {"text": text, "timestamp": (now - timedelta(days=age)).isoformat()}
        for text, age in [("first", 2), ("second", 1), ("old", 20)]
    ]
    (tmp_path / "memory.jsonl").write_text(
        "".join(json.dumps(note) + "\n" for note in notes), encoding="utf-8"
    )
    for args, expected in [
        ([], ["old", "second", "first"]),
        (["--days", "7"], ["second", "first"]),
        (["--days", "7", "--limit", "1"], ["second"]),
    ]:
        result = _run(tmp_path, "list", *args)
        assert result.returncode == 0, result.stderr
        assert [note["text"] for note in json.loads(result.stdout)] == expected


@pytest.mark.parametrize(
    "args, expected",
    [
        ([], ["after", "upper", "lower", "before"]),
        (["--after", "2026-11-01", "--before", "2026-11-30"], ["upper", "lower"]),
        (["--after", "2026-11-01"], ["after", "upper", "lower"]),
        (["--before", "2026-11-30"], ["upper", "lower", "before"]),
        (["--after", "2026-12-01", "--before", "2026-11-01"], []),
    ],
)
def test_cli_list_date_filters_use_inclusive_utc_days(tmp_path, args, expected):
    notes = [
        {"id": record_id, "text": record_id, "timestamp": timestamp}
        for record_id, timestamp in [
            ("before", "2026-11-01T00:30:00+01:00"),
            ("lower", "2026-10-31T23:30:00-01:00"),
            ("upper", "2026-12-01T00:30:00+01:00"),
            ("after", "2026-11-30T23:30:00-01:00"),
        ]
    ]
    (tmp_path / "memory.jsonl").write_text(
        "".join(json.dumps(note) + "\n" for note in notes), encoding="utf-8"
    )

    result = _run(tmp_path, "list", *args)
    assert result.returncode == 0, result.stderr
    assert [note["id"] for note in json.loads(result.stdout)] == expected


@pytest.mark.parametrize("flag", ["--after", "--before"])
@pytest.mark.parametrize("value", ["banana", "2026-02-30"])
def test_cli_list_invalid_date_fails(tmp_path, flag, value):
    result = _run(tmp_path, "list", flag, value)
    assert result.returncode == 2
    assert f"{flag} must be a YYYY-MM-DD date" in result.stderr
    assert not (tmp_path / "memory.jsonl").exists()


def test_cli_list_date_filters_combine_before_limit_and_reverse(tmp_path):
    now = datetime.now(timezone.utc)
    rows = [
        ("before date range", 10, "work", ["bug", "auth"]),
        ("outside days", 8, "work", ["bug", "auth"]),
        ("outside limit", 6, "work", ["bug", "auth"]),
        ("older match", 5, "work", ["bug", "auth"]),
        ("another session", 4, "home", ["bug", "auth"]),
        ("missing auth", 4, "work", ["bug"]),
        ("missing bug", 3, "work", ["auth"]),
        ("newest match", 3, "work", ["bug", "auth"]),
        ("after date range", 1, "work", ["bug", "auth"]),
    ]
    notes = [
        {
            "text": text,
            "timestamp": (now - timedelta(days=age)).isoformat(),
            "session": session,
            "tags": tags,
        }
        for text, age, session, tags in rows
    ]
    (tmp_path / "memory.jsonl").write_text(
        "".join(json.dumps(note) + "\n" for note in notes), encoding="utf-8"
    )
    filters = [
        "--after",
        (now - timedelta(days=9)).date().isoformat(),
        "--before",
        (now - timedelta(days=2)).date().isoformat(),
        "--session",
        "work",
        "--tag",
        "bug",
        "--tags",
        "bug,auth",
        "--days",
        "7",
        "--limit",
        "2",
    ]
    for extra, expected in [
        ([], ["newest match", "older match"]),
        (["--reverse"], ["older match", "newest match"]),
    ]:
        result = _run(tmp_path, "list", *filters, *extra)
        assert result.returncode == 0, result.stderr
        assert [note["text"] for note in json.loads(result.stdout)] == expected


def test_cli_sessions_lists_most_populated_first(tmp_path):
    for note, session in [("one note", "billing"), ("first task", "auth"), ("second task", "auth")]:
        saved = _run(tmp_path, "remember", note, "--session", session)
        assert saved.returncode == 0, saved.stderr

    result = _run(tmp_path, "sessions")
    assert result.returncode == 0, result.stderr
    assert list(json.loads(result.stdout).items()) == [("auth", 2), ("billing", 1)]


def test_cli_sessions_empty_store(empty_store_dir):
    result = _run(empty_store_dir, "sessions")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {}


def test_cli_tags_lists_most_used_first(tmp_path):
    _run(tmp_path, "remember", "fixed login bug", "--tags", "bug,auth")
    _run(tmp_path, "remember", "login page copy", "--tags", "copy,auth")
    _run(tmp_path, "remember", "fixed logout bug", "--tags", "bug")
    result = _run(tmp_path, "tags")
    assert result.returncode == 0, result.stderr
    assert list(json.loads(result.stdout).items()) == [
        ("auth", 2),
        ("bug", 2),
        ("copy", 1),
    ]


def test_cli_tags_empty_store(empty_store_dir):
    result = _run(empty_store_dir, "tags")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {}


def test_cli_tags_session_filter(tmp_path):
    _run(tmp_path, "remember", "fixed login bug", "--tags", "bug,auth", "--session", "work")
    _run(tmp_path, "remember", "login page copy", "--tags", "copy", "--session", "home")
    result = _run(tmp_path, "tags", "--session", "work")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"auth": 1, "bug": 1}


def test_cli_tags_sort_options_and_default(tmp_path):
    _run(tmp_path, "remember", "note 1", "--tags", "zeta", "--session", "work")
    _run(tmp_path, "remember", "note 2", "--tags", "alpha", "--session", "work")
    _run(tmp_path, "remember", "note 3", "--tags", "mid", "--session", "work")
    _run(tmp_path, "remember", "note 4", "--tags", "mid", "--session", "work")
    _run(tmp_path, "remember", "other", "--tags", "other", "--session", "home")

    default_res = _run(tmp_path, "tags", "--session", "work")
    assert default_res.returncode == 0, default_res.stderr
    assert list(json.loads(default_res.stdout).items()) == [
        ("mid", 2),
        ("zeta", 1),
        ("alpha", 1),
    ]

    count_res = _run(tmp_path, "tags", "--session", "work", "--sort", "count")
    assert count_res.returncode == 0, count_res.stderr
    assert list(json.loads(count_res.stdout).items()) == [
        ("mid", 2),
        ("alpha", 1),
        ("zeta", 1),
    ]

    name_res = _run(tmp_path, "tags", "--session", "work", "--sort", "name")
    assert name_res.returncode == 0, name_res.stderr
    assert list(json.loads(name_res.stdout).items()) == [
        ("alpha", 1),
        ("mid", 2),
        ("zeta", 1),
    ]


def test_cli_tags_sort_invalid_choice_fails(tmp_path):
    result = _run(tmp_path, "tags", "--sort", "bogus")
    assert result.returncode == 2
    assert "invalid choice" in result.stderr


def test_cli_forget_before_preview_and_delete(tmp_path):
    notes = [
        {
            "id": "old00001",
            "timestamp": "2025-12-31T23:59:00+00:00",
            "session": "default",
            "text": "old note",
            "tags": [],
        },
        {
            "id": "cut00002",
            "timestamp": "2026-01-01T12:00:00+00:00",
            "session": "default",
            "text": "cutoff note",
            "tags": [],
        },
        {
            "id": "new00003",
            "timestamp": "2026-02-01T09:00:00+00:00",
            "session": "default",
            "text": "new note",
            "tags": [],
        },
    ]
    store_file = tmp_path / "memory.jsonl"
    store_file.write_text("".join(json.dumps(n) + "\n" for n in notes), encoding="utf-8")

    preview = _run(tmp_path, "forget", "--before", "2026-01-01")
    assert preview.returncode == 0, preview.stderr
    assert "Would delete 2 notes dated on or before 2026-01-01" in preview.stdout
    assert "--yes" in preview.stdout
    # Preview must not delete anything
    listed = json.loads(_run(tmp_path, "list").stdout)
    assert len(listed) == 3

    deleted = _run(tmp_path, "forget", "--before", "2026-01-01", "--yes")
    assert deleted.returncode == 0, deleted.stderr
    assert "Deleted 2 notes." in deleted.stdout
    remaining = json.loads(_run(tmp_path, "list").stdout)
    assert [n["id"] for n in remaining] == ["new00003"]


def test_cli_forget_before_validation_errors(tmp_path):
    bad_date = _run(tmp_path, "forget", "--before", "banana")
    assert bad_date.returncode == 2
    assert "--before must be a YYYY-MM-DD date" in bad_date.stderr

    both = _run(tmp_path, "forget", "abc12345", "--before", "2026-01-01")
    assert both.returncode == 2
    assert "not both" in both.stderr

    missing = _run(tmp_path, "forget")
    assert missing.returncode == 2


def test_cli_count_empty_store(empty_store_dir):
    result = _run(empty_store_dir, "count")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"count": 0}
    assert result.stdout.strip() == '{"count": 0}'


def test_cli_count_store_with_notes(tmp_path):
    _run(tmp_path, "remember", "fixed login bug", "--tags", "bug,auth", "--session", "work")
    _run(tmp_path, "remember", "login page copy", "--tags", "copy", "--session", "work")
    _run(tmp_path, "remember", "fixed logout bug", "--tags", "bug", "--session", "home")

    result = _run(tmp_path, "count")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"count": 3}


def test_cli_count_session_filter(tmp_path):
    _run(tmp_path, "remember", "fixed login bug", "--tags", "bug,auth", "--session", "work")
    _run(tmp_path, "remember", "login page copy", "--tags", "copy", "--session", "work")
    _run(tmp_path, "remember", "fixed logout bug", "--tags", "bug", "--session", "home")

    result = _run(tmp_path, "count", "--session", "work")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"count": 2}

    result = _run(tmp_path, "count", "--session", "missing")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"count": 0}


def test_cli_count_tag_filter(tmp_path):
    _run(tmp_path, "remember", "fixed login bug", "--tags", "bug,auth", "--session", "work")
    _run(tmp_path, "remember", "login page copy", "--tags", "copy", "--session", "work")
    _run(tmp_path, "remember", "fixed logout bug", "--tags", "bug", "--session", "home")

    result = _run(tmp_path, "count", "--tag", "bug")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"count": 2}

    result = _run(tmp_path, "count", "--tag", "Bug")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"count": 2}


def test_cli_count_session_and_tag_filters(tmp_path):
    _run(tmp_path, "remember", "fixed login bug", "--tags", "bug,auth", "--session", "work")
    _run(tmp_path, "remember", "login page copy", "--tags", "copy", "--session", "work")
    _run(tmp_path, "remember", "fixed logout bug", "--tags", "bug", "--session", "home")

    result = _run(tmp_path, "count", "--session", "work", "--tag", "bug")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"count": 1}

    result = _run(tmp_path, "count", "--session", "work", "--tag", "auth")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"count": 1}

    result = _run(tmp_path, "count", "--session", "home", "--tag", "auth")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"count": 0}


def _login_decision_store(tmp_path):
    """Store file for the login-limit scenarios: limit 5 for all apps, and a
    notice received Dec 10 that makes the mobile limit 3 from Dec 12."""
    original = {
        "id": "aaaa0001",
        "timestamp": "2026-12-01T00:00:00+00:00",
        "recorded_at": "2026-12-01T00:00:00+00:00",
        "session": "default",
        "text": "5",
        "tags": [],
        "policy_key": "login.rate_limit",
        "scope": "all",
        "effective_from": "2026-12-01T00:00:00+00:00",
    }
    notice = {
        "id": "aaaa0002",
        "timestamp": "2026-12-10T00:00:00+00:00",
        "recorded_at": "2026-12-10T00:00:00+00:00",
        "session": "default",
        "text": "3",
        "tags": [],
        "policy_key": "login.rate_limit",
        "scope": "mobile",
        "effective_from": "2026-12-12T00:00:00+00:00",
    }
    store = tmp_path / "memory.jsonl"
    store.write_text("\n".join(json.dumps(r) for r in (original, notice)) + "\n", encoding="utf-8")
    return store


def test_cli_remember_decision_fields(tmp_path):
    result = _run(
        tmp_path,
        "remember",
        "login limit 3 per minute",
        "--policy-key",
        "login.rate_limit",
        "--scope",
        "mobile",
        "--effective-from",
        "2026-12-12",
        "--valid-until",
        "2026-12-31",
    )
    assert result.returncode == 0, result.stderr
    record = json.loads(result.stdout)
    assert record["policy_key"] == "login.rate_limit"
    assert record["scope"] == "mobile"
    assert record["effective_from"] == "2026-12-12T00:00:00+00:00"
    assert record["valid_until"] == "2026-12-31T00:00:00+00:00"
    assert record["recorded_at"]
    assert record["timestamp"] == record["recorded_at"]


def test_cli_remember_date_does_not_change_recorded_at(tmp_path):
    result = _run(tmp_path, "remember", "old login note", "--date", "2026-01-01T00:00:00+00:00")
    assert result.returncode == 0, result.stderr
    record = json.loads(result.stdout)
    assert record["timestamp"] == "2026-01-01T00:00:00+00:00"
    recorded = datetime.fromisoformat(record["recorded_at"])
    assert abs((datetime.now(timezone.utc) - recorded).total_seconds()) < 60


def test_cli_remember_decision_flags_need_policy_key(tmp_path):
    result = _run(tmp_path, "remember", "login limit 3 per minute", "--scope", "mobile")
    assert result.returncode == 2
    assert "need --policy-key" in result.stderr


def test_cli_remember_bad_effective_from_fails(tmp_path):
    result = _run(
        tmp_path,
        "remember",
        "login limit 3 per minute",
        "--policy-key",
        "login.rate_limit",
        "--effective-from",
        "not-a-date",
    )
    assert result.returncode == 2
    assert "--effective-from" in result.stderr


def test_cli_remember_supersedes(tmp_path):
    first = _run(
        tmp_path, "remember", "login limit 5 per minute", "--policy-key", "login.rate_limit"
    )
    assert first.returncode == 0, first.stderr
    first_id = json.loads(first.stdout)["id"]

    unknown = _run(
        tmp_path,
        "remember",
        "login limit 3 per minute",
        "--policy-key",
        "login.rate_limit",
        "--scope",
        "mobile",
        "--supersedes",
        "deadbeef",
    )
    assert unknown.returncode == 2
    assert "no unique note with id" in unknown.stderr

    second = _run(
        tmp_path,
        "remember",
        "login limit 3 per minute",
        "--policy-key",
        "login.rate_limit",
        "--scope",
        "mobile",
        "--supersedes",
        first_id[:4],
    )
    assert second.returncode == 0, second.stderr
    assert json.loads(second.stdout)["supersedes"] == first_id


def test_cli_resolve_login_scenarios(tmp_path):
    _login_decision_store(tmp_path)

    # 1. Mobile at Dec 11: notice received, change not yet effective.
    result = _run(
        tmp_path,
        "resolve",
        "login.rate_limit",
        "--at",
        "2026-12-11",
        "--scope",
        "mobile",
        "--as-of",
        "2026-12-15",
    )
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["status"] == "resolved"
    assert out["value"] == "5"
    assert out["source_id"] == "aaaa0001"

    # 2. Mobile at Dec 12: new notice applies.
    result = _run(
        tmp_path,
        "resolve",
        "login.rate_limit",
        "--at",
        "2026-12-12",
        "--scope",
        "mobile",
        "--as-of",
        "2026-12-15",
    )
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["status"] == "resolved"
    assert out["value"] == "3"
    assert out["source_id"] == "aaaa0002"

    # 3. Web at Dec 12: original note still applies.
    result = _run(
        tmp_path,
        "resolve",
        "login.rate_limit",
        "--at",
        "2026-12-12",
        "--scope",
        "web",
        "--as-of",
        "2026-12-15",
    )
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["status"] == "resolved"
    assert out["value"] == "5"
    assert out["source_id"] == "aaaa0001"

    # 4. As of Dec 9, mobile at Dec 12: only the original note was known.
    result = _run(
        tmp_path,
        "resolve",
        "login.rate_limit",
        "--at",
        "2026-12-12",
        "--scope",
        "mobile",
        "--as-of",
        "2026-12-09",
    )
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["status"] == "resolved"
    assert out["value"] == "5"
    assert out["source_id"] == "aaaa0001"


def test_cli_resolve_insufficient_evidence_and_bad_date(tmp_path):
    _login_decision_store(tmp_path)

    result = _run(
        tmp_path, "resolve", "login.timeout", "--at", "2026-12-12", "--as-of", "2026-12-15"
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["status"] == "insufficient_evidence"

    result = _run(tmp_path, "resolve", "login.rate_limit", "--at", "not-a-date")
    assert result.returncode == 2
    assert "--at" in result.stderr


def test_cli_resolve_round_trip(tmp_path):
    _run(
        tmp_path,
        "remember",
        "5",
        "--policy-key",
        "login.rate_limit",
        "--effective-from",
        "2026-01-01",
    )
    _run(
        tmp_path,
        "remember",
        "3",
        "--policy-key",
        "login.rate_limit",
        "--scope",
        "mobile",
        "--effective-from",
        "2026-02-01",
    )

    result = _run(
        tmp_path, "resolve", "login.rate_limit", "--at", "2026-06-01", "--scope", "mobile"
    )
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["status"] == "resolved"
    assert out["value"] == "3"

    result = _run(tmp_path, "resolve", "login.rate_limit", "--at", "2026-06-01", "--scope", "web")
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["status"] == "resolved"
    assert out["value"] == "5"
