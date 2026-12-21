"""TUI tests: the state machine and formatting, plus a fake screen.

A live terminal cannot run under pytest, so every test here drives the
pure logic in agent_memory.tui (TuiState, handle_key, formatting) or a
FakeScreen that records what the draw functions would print.
"""

import copy
import json
import subprocess
import sys

import pytest

from agent_memory import tui as tui_mod
from agent_memory.tui import (
    ACTION_DELETE,
    ACTION_EDIT,
    ACTION_QUIT,
    ACTION_SAVE,
    TuiState,
    available_tags,
    delete_selected,
    draw_add,
    draw_confirm,
    draw_detail,
    draw_edit,
    draw_list,
    filter_by_tag,
    format_detail_lines,
    format_list_line,
    handle_key,
    move_cursor,
    normalize_tag,
    parse_add_text,
    record_has_tag,
    reload,
    save_add,
    save_edit,
    selected_record,
    translate_key,
    truncate,
    visible_records,
)


def _note(note_id, text, session="default", tags=None):
    return {
        "id": note_id,
        "timestamp": "2026-01-01T00:00:00+00:00",
        "session": session,
        "text": text,
        "tags": tags or [],
    }


@pytest.fixture
def records():
    return [
        _note("aaa11111", "fixed login bug", tags=["bug", "auth"]),
        _note("bbb22222", "login rate limit is 5 per minute", tags=["decision"]),
        _note("ccc33333", "use sqlite for the prototype", session="work", tags=["decision", "db"]),
    ]


@pytest.fixture
def state(records):
    return TuiState(records=list(records))


@pytest.fixture
def store_path(tmp_path):
    return tmp_path / "memory.jsonl"


def _write_store(store_path, records):
    store_path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
    )


# --- visible records and cursor ---


def test_visible_records_empty_query_is_newest_first(state):
    assert [r["id"] for r in visible_records(state)] == ["ccc33333", "bbb22222", "aaa11111"]


def test_visible_records_keyword_filters_by_text_and_tags(state):
    state.query = "login"
    # Both match once at the same age, so BM25 length normalisation
    # ranks the shorter note first.
    assert [r["id"] for r in visible_records(state)] == ["aaa11111", "bbb22222"]
    state.query = "db"
    assert [r["id"] for r in visible_records(state)] == ["ccc33333"]


def test_visible_records_no_match_is_empty(state):
    state.query = "zzz-no-such-note"
    assert visible_records(state) == []
    assert selected_record(state) is None


def test_visible_records_query_is_case_insensitive(state):
    state.query = "LOGIN"
    assert len(visible_records(state)) == 2


def test_move_cursor_stops_at_both_ends(state):
    move_cursor(state, 1)
    move_cursor(state, 1)
    assert state.cursor == 2
    move_cursor(state, 1)
    assert state.cursor == 2
    move_cursor(state, -1)
    move_cursor(state, -5)
    assert state.cursor == 0


def test_move_cursor_on_empty_list_is_safe():
    state = TuiState(records=[])
    move_cursor(state, 1)
    assert state.cursor == 0
    assert selected_record(state) is None


def test_selected_record_follows_cursor(state):
    state.cursor = 1
    assert selected_record(state)["id"] == "bbb22222"


# --- formatting ---


def test_truncate_keeps_short_text_and_marks_cuts():
    assert truncate("abc", 10) == "abc"
    assert truncate("abcdef", 5) == "ab..."
    assert truncate("abcdef", 3) == "abc"
    assert truncate("abcdef", 0) == ""


def test_format_list_line_has_id_session_text_and_tags():
    line = format_list_line(_note("aaa11111", "fixed login bug", tags=["bug"]), 80)
    assert line == "aaa11111 [default] fixed login bug #bug"


def test_format_list_line_collapses_newlines_and_truncates():
    line = format_list_line(_note("aaa11111", "one\ntwo three"), 20)
    assert "\n" not in line
    assert len(line) <= 20


def test_format_detail_lines_include_fields_and_wrapped_text():
    lines = format_detail_lines(_note("aaa11111", "fixed login bug", tags=["bug", "auth"]), 20)
    assert lines[0] == "id: aaa11111"
    assert lines[2] == "session: default"
    assert lines[3] == "tags: bug, auth"
    assert "fixed login bug" in lines


def test_format_detail_lines_wrap_long_text():
    lines = format_detail_lines(_note("aaa11111", "word " * 10), 10)
    text_lines = lines[lines.index("") + 1 :]
    assert text_lines
    assert all(len(line) <= 10 for line in text_lines)


def test_format_detail_lines_show_decision_fields():
    record = _note("aaa11111", "rate limit 5", tags=["decision"])
    record["policy_key"] = "login.rate_limit"
    record["scope"] = "mobile"
    lines = format_detail_lines(record, 80)
    assert "policy_key: login.rate_limit" in lines
    assert "scope: mobile" in lines


# --- add text parsing ---


def test_parse_add_text_extracts_hash_tags():
    text, tags = parse_add_text("fixed login bug #bug #Auth")
    assert text == "fixed login bug"
    assert tags == ["auth", "bug"]


def test_parse_add_text_keeps_lone_hash_and_dedupes_tags():
    text, tags = parse_add_text("hash # is #bug #bug")
    assert text == "hash # is"
    assert tags == ["bug"]


def test_parse_add_text_empty_gives_empty():
    assert parse_add_text("") == ("", [])
    assert parse_add_text("   ") == ("", [])


# --- list-mode keys ---


def test_list_keys_move_with_arrows_and_jk(state):
    handle_key(state, "down")
    assert state.cursor == 1
    handle_key(state, "j")
    assert state.cursor == 2
    handle_key(state, "up")
    handle_key(state, "k")
    assert state.cursor == 0


def test_list_key_q_quits(state):
    assert handle_key(state, "q") == ACTION_QUIT


def test_list_key_enter_opens_detail_and_esc_goes_back(state):
    assert handle_key(state, "enter") is None
    assert state.mode == "detail"
    assert handle_key(state, "q") is None
    assert state.mode == "list"


def test_list_key_enter_on_empty_list_stays(state):
    state.records = []
    assert handle_key(state, "enter") is None
    assert state.mode == "list"


def test_list_key_a_opens_add_and_d_opens_confirm(state):
    handle_key(state, "a")
    assert state.mode == "add"
    handle_key(state, "esc")
    assert state.mode == "list"
    handle_key(state, "d")
    assert state.mode == "confirm"


def test_list_key_d_on_empty_list_stays(state):
    state.records = []
    handle_key(state, "d")
    assert state.mode == "list"


def test_unknown_key_is_ignored(state):
    assert handle_key(state, None) is None
    assert handle_key(state, "F1") is None
    assert state.mode == "list"
    assert state.cursor == 0


# --- search mode ---


def test_search_slash_then_typing_filters_and_resets_cursor(state):
    state.cursor = 2
    handle_key(state, "/")
    assert state.searching is True
    for char in "login":
        handle_key(state, char)
    assert state.query == "login"
    assert state.cursor == 0
    assert [r["id"] for r in visible_records(state)] == ["aaa11111", "bbb22222"]


def test_search_shortcut_letters_are_search_text_not_actions(state):
    handle_key(state, "/")
    assert handle_key(state, "a") is None
    assert handle_key(state, "q") is None
    assert state.mode == "list"
    assert state.query == "aq"


def test_search_backspace_edits_query(state):
    handle_key(state, "/")
    handle_key(state, "x")
    handle_key(state, "y")
    handle_key(state, "backspace")
    assert state.query == "x"


def test_search_esc_keeps_filter_then_esc_clears_it(state):
    handle_key(state, "/")
    handle_key(state, "l")
    handle_key(state, "esc")
    assert state.searching is False
    assert state.query == "l"
    handle_key(state, "esc")
    assert state.query == ""
    assert state.cursor == 0


def test_search_enter_keeps_filter(state):
    handle_key(state, "/")
    for char in "sqlite":
        handle_key(state, char)
    handle_key(state, "enter")
    assert state.searching is False
    assert state.query == "sqlite"
    assert [r["id"] for r in visible_records(state)] == ["ccc33333"]


# --- tag filter ---


def test_normalize_tag_strips_hash_case_and_space():
    assert normalize_tag("  #Decision ") == "decision"
    assert normalize_tag("bug") == "bug"
    assert normalize_tag("#") == ""
    assert normalize_tag("   ") == ""
    assert normalize_tag("") == ""


def test_filter_by_tag_is_exact_and_case_insensitive(state):
    assert [r["id"] for r in filter_by_tag(state.records, "DECISION")] == [
        "bbb22222",
        "ccc33333",
    ]
    assert filter_by_tag(state.records, "dec") == []
    assert len(filter_by_tag(state.records, "")) == 3
    assert record_has_tag(state.records[0], "#auth") is True
    assert record_has_tag(state.records[0], "decision") is False
    assert available_tags(state) == ["auth", "bug", "db", "decision"]


def test_visible_records_tag_filter_newest_first_and_with_search(state):
    state.tag_filter = "decision"
    assert [r["id"] for r in visible_records(state)] == ["ccc33333", "bbb22222"]
    state.query = "login"
    assert [r["id"] for r in visible_records(state)] == ["bbb22222"]


def test_tag_key_type_and_enter_filters_list(state):
    state.cursor = 2
    handle_key(state, "t")
    assert state.filtering_tag is True
    for char in "#Decision":
        handle_key(state, char)
    # Shortcut letters are tag text while typing, not actions.
    assert state.mode == "list"
    handle_key(state, "enter")
    assert state.filtering_tag is False
    assert state.tag_filter == "decision"
    assert state.cursor == 0
    assert [r["id"] for r in visible_records(state)] == ["ccc33333", "bbb22222"]
    assert "decision" in state.message


def test_tag_filter_backspace_and_esc_cancels_edit(state):
    state.tag_filter = "bug"
    handle_key(state, "t")
    assert state.tag_input == "bug"
    handle_key(state, "backspace")
    handle_key(state, "x")
    handle_key(state, "esc")
    assert state.filtering_tag is False
    assert state.tag_filter == "bug"
    assert state.tag_input == "bug"


def test_tag_filter_empty_enter_and_esc_clear_it(state):
    state.tag_filter = "decision"
    handle_key(state, "t")
    for _ in range(len("decision")):
        handle_key(state, "backspace")
    handle_key(state, "enter")
    assert state.tag_filter == ""
    assert len(visible_records(state)) == 3
    state.tag_filter = "decision"
    state.query = "login"
    handle_key(state, "esc")
    assert state.tag_filter == ""
    assert state.query == ""
    assert len(visible_records(state)) == 3


def test_tag_filter_unknown_tag_shows_empty_with_message(state):
    handle_key(state, "t")
    for char in "no-such-tag":
        handle_key(state, char)
    handle_key(state, "enter")
    assert state.tag_filter == "no-such-tag"
    assert visible_records(state) == []
    assert selected_record(state) is None
    assert state.message == "No notes with tag #no-such-tag."
    # Enter and d are safe no-ops on the empty filtered list.
    handle_key(state, "enter")
    handle_key(state, "d")
    assert state.mode == "list"


def test_delete_confirm_on_filtered_list_only_lowercase_y(state):
    state.tag_filter = "decision"
    assert selected_record(state)["id"] == "ccc33333"
    handle_key(state, "d")
    assert state.mode == "confirm"
    assert handle_key(state, "Y") is None
    assert state.mode == "list"
    assert state.tag_filter == "decision"
    handle_key(state, "d")
    assert handle_key(state, "y") == ACTION_DELETE


def test_delete_selected_on_filtered_list_removes_that_note(store_path, records):
    _write_store(store_path, records)
    state = TuiState(records=list(records), tag_filter="decision", cursor=1)
    assert selected_record(state)["id"] == "bbb22222"
    assert delete_selected(state, store_path) is True
    assert [r["id"] for r in state.records] == ["aaa11111", "ccc33333"]
    assert [r["id"] for r in visible_records(state)] == ["ccc33333"]
    assert state.cursor == 0


def test_save_add_clears_tag_filter(store_path, records):
    _write_store(store_path, records)
    state = TuiState(
        records=list(records), mode="add", add_text="fresh note", tag_filter="decision"
    )
    assert save_add(state, store_path) is not None
    assert state.tag_filter == ""
    assert len(visible_records(state)) == 4


def test_draw_list_shows_active_tag_filter_and_empty_match(state):
    screen = FakeScreen(height=10, width=100)
    state.tag_filter = "decision"
    draw_list(screen, state)
    text = _screen_text(screen)
    assert "tag: #decision (2 shown, Esc clears)" in text
    assert "t tag" in text
    state.tag_filter = "no-such-tag"
    draw_list(screen, state)
    assert "No notes match the current filter. Esc clears it." in _screen_text(screen)


def test_draw_list_tag_prompt_lists_available_tags(state):
    screen = FakeScreen(height=10, width=120)
    handle_key(state, "t")
    for char in "dec":
        handle_key(state, char)
    draw_list(screen, state)
    text = _screen_text(screen)
    assert "tag: dec_" in text
    assert "tags: auth, bug, db, decision" in text


def test_run_tag_filter_then_delete_flow(store_path, records):
    _write_store(store_path, records)
    keys = [ord("t")]
    keys += [ord(c) for c in "decision"]
    keys += [10, ord("d"), ord("y"), ord("q")]
    tui_mod.run(FakeScreen(keys=keys), store_path)
    remaining = store_path.read_text(encoding="utf-8")
    assert "ccc33333" not in remaining
    assert "bbb22222" in remaining
    assert "aaa11111" in remaining


# --- detail mode ---


def test_detail_scroll_stops_at_zero_and_back_keys_return(state):
    handle_key(state, "enter")
    handle_key(state, "down")
    assert state.detail_scroll == 1
    handle_key(state, "up")
    handle_key(state, "up")
    assert state.detail_scroll == 0
    assert handle_key(state, "esc") is None
    assert state.mode == "list"
    assert state.detail_scroll == 0


# --- add mode ---


def test_add_typing_backspace_and_cancel(state):
    handle_key(state, "a")
    for char in "hello":
        handle_key(state, char)
    handle_key(state, "backspace")
    assert state.add_text == "hell"
    assert handle_key(state, "esc") is None
    assert state.mode == "list"
    assert state.add_text == ""


def test_add_enter_empty_stays_with_message(state):
    handle_key(state, "a")
    assert handle_key(state, "enter") == ACTION_SAVE
    assert state.mode == "add"


def test_save_add_writes_note_with_tags_and_reloads(store_path, records):
    _write_store(store_path, records)
    state = TuiState(records=list(records), mode="add", add_text="new note here #bug")
    saved = save_add(state, store_path)
    assert saved is not None
    assert saved["text"] == "new note here"
    assert saved["tags"] == ["bug"]
    assert state.mode == "list"
    assert state.query == ""
    assert len(state.records) == 4
    assert state.message.startswith("Saved note")


def test_save_add_empty_text_keeps_add_mode(store_path):
    state = TuiState(records=[], mode="add", add_text="  #bug  ")
    assert save_add(state, store_path) is None
    assert state.mode == "add"
    assert state.message == "Note text must not be empty."
    assert not store_path.exists()


# --- confirm / delete ---


def test_confirm_y_requests_delete_without_mutating_records(state):
    original = copy.deepcopy(state.records)
    assert handle_key(state, "d") is None
    assert state.mode == "confirm"
    assert state.records == original
    assert handle_key(state, "y") == ACTION_DELETE
    assert state.records == original


@pytest.mark.parametrize(
    "key",
    [chr(code) for code in range(32, 127) if chr(code) != "y"]
    + ["esc", "enter", "up", "down", "backspace", None],
)
def test_confirm_any_other_key_cancels_without_changing_selection(state, key):
    state.query = "login"
    state.cursor = 1
    original = copy.deepcopy(state)
    assert handle_key(state, "d") is None
    assert state.mode == "confirm"
    assert handle_key(state, key) is None
    assert state.mode == "list"
    assert state == original
    assert handle_key(state, "y") is None
    assert state == original


def test_delete_selected_removes_note_and_clamps_cursor(store_path, records):
    _write_store(store_path, records)
    state = TuiState(records=list(records), cursor=0)  # newest: ccc33333
    assert delete_selected(state, store_path) is True
    assert state.mode == "list"
    assert [r["id"] for r in state.records] == ["aaa11111", "bbb22222"]
    assert state.cursor == 0
    assert state.message.startswith("Deleted note")


def test_delete_selected_on_empty_store_returns_false(store_path):
    state = TuiState(records=[])
    assert delete_selected(state, store_path) is False
    assert state.mode == "list"


def test_reload_reads_store_and_clamps_cursor(store_path, records):
    _write_store(store_path, records)
    state = TuiState(records=[], cursor=5)
    reload(state, store_path)
    assert len(state.records) == 3
    assert state.cursor == 2


# --- key translation ---


def test_translate_key_maps_ascii_codes():
    assert translate_key(10) == "enter"
    assert translate_key(13) == "enter"
    assert translate_key(27) == "esc"
    assert translate_key(127) == "backspace"
    assert translate_key(ord("a")) == "a"
    assert translate_key(ord("/")) == "/"
    assert translate_key(999) is None


def test_translate_key_maps_curses_codes():
    curses = pytest.importorskip("curses")  # stdlib curses is Unix-only
    assert translate_key(curses.KEY_UP) == "up"
    assert translate_key(curses.KEY_DOWN) == "down"
    assert translate_key(curses.KEY_BACKSPACE) == "backspace"
    assert translate_key(curses.KEY_F1) is None


# --- drawing with a fake screen ---


class FakeScreen:
    """Stand-in for a curses window: records addstr calls, feeds keys."""

    def __init__(self, keys=None, height=24, width=80):
        self.keys = list(keys or [])
        self.height = height
        self.width = width
        self.lines = {}
        self.keypad_called = False

    def getmaxyx(self):
        return (self.height, self.width)

    def clear(self):
        self.lines = {}

    def refresh(self):
        pass

    def keypad(self, flag):
        self.keypad_called = True

    def addstr(self, y, x, text, attr=0):
        self.lines.setdefault(y, []).append((x, text, attr))

    def getch(self):
        if self.keys:
            return self.keys.pop(0)
        return ord("q")

    def text_at(self, y):
        return "".join(text for _, text, _ in self.lines.get(y, []))


def _screen_text(screen):
    return "\n".join(screen.text_at(y) for y in sorted(screen.lines))


def test_draw_list_shows_header_notes_and_selected_highlight(state):
    screen = FakeScreen(height=10, width=80)
    state.cursor = 1
    draw_list(screen, state)
    text = _screen_text(screen)
    assert "agent-memory - 3 notes" in text
    assert "use sqlite for the prototype" in text
    selected = [item for item in screen.lines[3] if item[2] == tui_mod._reverse_attr()]
    assert selected, "selected line should be highlighted"
    assert "q quit" in text


def test_draw_list_empty_store_shows_hint():
    screen = FakeScreen(height=10, width=40)
    draw_list(screen, TuiState(records=[]))
    assert "No notes yet" in _screen_text(screen)


def test_draw_list_search_header_shows_query(state):
    screen = FakeScreen(height=10, width=80)
    state.query = "login"
    state.searching = True
    draw_list(screen, state)
    assert "search: login" in _screen_text(screen)


def test_draw_detail_shows_full_note(state):
    screen = FakeScreen(height=10, width=80)
    state.mode = "detail"
    draw_detail(screen, state)
    text = _screen_text(screen)
    assert "id: ccc33333" in text
    assert "use sqlite for the prototype" in text
    assert "q/Esc back" in text


def test_draw_detail_long_note_scrolls(state):
    record = _note("ddd44444", "word " * 100)
    state = TuiState(records=[record], mode="detail", detail_scroll=100)
    screen = FakeScreen(height=10, width=40)
    draw_detail(screen, state)  # must not crash; scroll clamps to the end
    assert "word" in _screen_text(screen)


def test_draw_add_shows_buffer(state):
    screen = FakeScreen(height=10, width=80)
    state.mode = "add"
    state.add_text = "draft note"
    draw_add(screen, state)
    text = _screen_text(screen)
    assert "Add a note:" in text
    assert "draft note" in text


def test_draw_confirm_shows_note_and_prompt(state):
    screen = FakeScreen(height=10, width=80)
    state.mode = "confirm"
    draw_confirm(screen, state)
    text = _screen_text(screen)
    assert "Delete this note? (y/n)" in text
    assert "any other key cancels" in text
    assert "ccc33333" in text
    assert "use sqlite for the prototype" in text


# --- run loop on a fake screen ---


def test_run_quits_cleanly_on_q(store_path, records):
    _write_store(store_path, records)
    screen = FakeScreen(keys=[ord("q")])
    tui_mod.run(screen, store_path)
    assert screen.keypad_called


def test_run_add_flow_saves_note(store_path, records):
    _write_store(store_path, records)
    keys = [ord("a")]
    keys += [ord(c) for c in "hello tui #bug"]
    keys += [10, ord("q")]
    tui_mod.run(FakeScreen(keys=keys), store_path)
    saved = json.loads(store_path.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert saved["text"] == "hello tui"
    assert saved["tags"] == ["bug"]


def test_run_delete_flow_removes_selected_note(store_path, records):
    _write_store(store_path, records)
    keys = [ord("d"), ord("y"), ord("q")]
    tui_mod.run(FakeScreen(keys=keys), store_path)
    remaining = store_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(remaining) == 2
    assert "ccc33333" not in store_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("code", [ord(c) for c in "nYxdqa/ "] + [27, 10, 127, 9, 999])
def test_run_cancel_delete_leaves_store_unchanged(store_path, records, code):
    _write_store(store_path, records)
    original = store_path.read_bytes()
    # A later y must not delete after the preceding key cancelled the prompt.
    keys = [ord("d"), code, ord("y"), ord("q")]
    tui_mod.run(FakeScreen(keys=keys), store_path)
    assert store_path.read_bytes() == original


def test_run_search_flow_filters_then_quits(store_path, records):
    _write_store(store_path, records)
    keys = [ord("/")]
    keys += [ord(c) for c in "sqlite"]
    keys += [27, ord("q")]
    screen = FakeScreen(keys=keys)
    tui_mod.run(screen, store_path)
    assert "sqlite" in _screen_text(screen)


# --- run_tui entry guards ---


def test_run_tui_without_tty_returns_2(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    assert tui_mod.run_tui(tmp_path / "memory.jsonl") == 2


def test_run_tui_without_curses_returns_2(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(tui_mod, "curses", None)
    assert tui_mod.run_tui(tmp_path / "memory.jsonl") == 2


def test_run_tui_calls_wrapper_and_returns_0(tmp_path, monkeypatch):
    curses = pytest.importorskip("curses")  # stdlib curses is Unix-only
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    called = {}

    def fake_wrapper(func, *args):
        called["func"] = func
        called["args"] = args
        return None

    monkeypatch.setattr(curses, "wrapper", fake_wrapper)
    assert tui_mod.run_tui(tmp_path / "memory.jsonl") == 0
    assert called["func"] is tui_mod.run


def test_run_tui_keyboard_interrupt_still_returns_0(tmp_path, monkeypatch):
    curses = pytest.importorskip("curses")  # stdlib curses is Unix-only
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

    def fake_wrapper(func, *args):
        raise KeyboardInterrupt

    monkeypatch.setattr(curses, "wrapper", fake_wrapper)
    assert tui_mod.run_tui(tmp_path / "memory.jsonl") == 0


# --- CLI entry: no tty means a clean error, not a hang ---


def test_cli_tui_without_terminal_errors(tmp_path):
    store = tmp_path / "memory.jsonl"
    result = subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(store), "tui"],
        capture_output=True,
        text=True,
        input="",
        cwd=".",
        check=False,
    )
    assert result.returncode == 2
    # Without curses (Windows) the clean error names curses instead.
    assert "interactive terminal" in result.stderr or "curses" in result.stderr


def test_cli_tui_help_lists_command(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "agent_memory", "tui", "--help"],
        capture_output=True,
        text=True,
        cwd=".",
        check=False,
    )
    assert result.returncode == 0
    assert "interactive" in result.stdout.lower()


# --- edit mode ---


def test_list_key_e_opens_edit_prefilled(state):
    state.cursor = 1
    handle_key(state, "e")
    assert state.mode == "edit"
    assert state.edit_id == "bbb22222"
    assert state.edit_text == "login rate limit is 5 per minute"


def test_edit_on_empty_list_is_safe_noop():
    state = TuiState(records=[])
    handle_key(state, "e")
    assert state.mode == "list"


def test_edit_typing_backspace_and_cancel_keeps_note(state):
    original = copy.deepcopy(state.records)
    handle_key(state, "e")
    handle_key(state, "backspace")
    for char in "xyz":
        handle_key(state, char)
    assert state.edit_text.endswith("xyz")
    assert handle_key(state, "esc") is None
    assert state.mode == "list"
    assert state.edit_text == ""
    assert state.edit_id == ""
    assert state.records == original


def test_edit_enter_requests_save(state):
    handle_key(state, "e")
    assert handle_key(state, "enter") == ACTION_EDIT
    assert state.mode == "edit"


def test_save_edit_keeps_id_timestamp_tags_and_session(store_path, records):
    _write_store(store_path, records)
    state = TuiState(records=list(records), cursor=2)
    handle_key(state, "e")
    assert state.edit_id == "aaa11111"
    state.edit_text = "fixed login bug properly"
    saved = save_edit(state, store_path)
    assert saved is not None
    assert saved["id"] == "aaa11111"
    assert saved["timestamp"] == records[0]["timestamp"]
    assert sorted(saved["tags"]) == ["auth", "bug"]
    assert saved["session"] == "default"
    assert saved["text"] == "fixed login bug properly"
    assert state.mode == "list"
    assert state.message.startswith("Saved note")
    on_disk = [json.loads(line) for line in store_path.read_text(encoding="utf-8").splitlines()]
    assert [r["text"] for r in on_disk if r["id"] == "aaa11111"] == ["fixed login bug properly"]


def test_save_edit_empty_text_refused_with_message(store_path, records):
    _write_store(store_path, records)
    state = TuiState(records=list(records))
    handle_key(state, "e")
    state.edit_text = "   "
    assert save_edit(state, store_path) is None
    assert state.mode == "edit"
    assert state.message == "Note text must not be empty."
    assert "use sqlite for the prototype" in store_path.read_text(encoding="utf-8")


def test_save_edit_on_filtered_list_keeps_filter_and_selection(store_path, records):
    _write_store(store_path, records)
    state = TuiState(records=list(records), tag_filter="decision", cursor=1)
    handle_key(state, "e")
    assert state.edit_id == "bbb22222"
    state.edit_text = "login rate limit is 10 per minute"
    assert save_edit(state, store_path) is not None
    assert state.tag_filter == "decision"
    assert selected_record(state)["id"] == "bbb22222"
    assert selected_record(state)["text"] == "login rate limit is 10 per minute"


def test_save_edit_missing_note_returns_to_list(store_path, records):
    _write_store(store_path, records)
    state = TuiState(records=list(records), mode="edit", edit_id="gone0000", edit_text="new")
    assert save_edit(state, store_path) is None
    assert state.mode == "list"
    assert state.message == "Note is already gone."


def test_draw_edit_shows_prefilled_text_and_hints(state):
    screen = FakeScreen(height=10, width=100)
    handle_key(state, "e")
    draw_edit(screen, state)
    text = _screen_text(screen)
    assert "Edit note:" in text
    assert "use sqlite for the prototype" in text
    assert "Enter save - Esc cancel" in text


def test_run_edit_flow_saves_and_cancel_leaves_store(store_path, records):
    _write_store(store_path, records)
    # e edits the newest note, backspace + "!" then Enter saves, q quits.
    keys = [ord("e"), 127, ord("!"), 10, ord("q")]
    tui_mod.run(FakeScreen(keys=keys), store_path)
    assert "use sqlite for the prototyp!" in store_path.read_text(encoding="utf-8")
    # Esc cancels: typing then Esc leaves the store unchanged.
    before = store_path.read_text(encoding="utf-8")
    keys = [ord("e"), ord("x"), 27, ord("q")]
    tui_mod.run(FakeScreen(keys=keys), store_path)
    assert store_path.read_text(encoding="utf-8") == before
