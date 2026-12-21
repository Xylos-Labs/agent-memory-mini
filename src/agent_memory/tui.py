"""Interactive terminal UI (``agent-memory tui``).

Browse, search, add, edit and delete notes in a plain terminal. Stdlib curses
only, no new runtime dependency.

The state handling lives in pure functions on TuiState, so it can be tested
without a terminal; the curses code only renders state and translates key
presses into calls to those functions. ``curses.wrapper`` restores the
terminal on exit, including on Ctrl-C.
"""

import contextlib
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

from . import search as search_mod
from . import store as store_mod

try:
    import curses
except ImportError:  # pragma: no cover - curses is missing on some platforms
    curses = None  # type: ignore[assignment]

# Logical keys returned by translate_key, and accepted by handle_key.
UP = "up"
DOWN = "down"
ENTER = "enter"
ESC = "esc"
BACKSPACE = "backspace"

# Actions returned by handle_key.
ACTION_QUIT = "quit"
ACTION_SAVE = "save"
ACTION_DELETE = "delete"
ACTION_EDIT = "edit"

MODES = ("list", "detail", "add", "edit", "confirm")


def _reverse_attr() -> int:
    return curses.A_REVERSE if curses is not None else 0


@dataclass
class TuiState:
    """All mutable TUI state, kept separate from rendering."""

    records: list = field(default_factory=list)
    query: str = ""
    cursor: int = 0
    mode: str = "list"
    message: str = ""
    add_text: str = ""
    edit_text: str = ""
    edit_id: str = ""
    detail_scroll: int = 0
    searching: bool = False
    tag_filter: str = ""
    tag_input: str = ""
    filtering_tag: bool = False


def normalize_tag(raw: str) -> str:
    """Normalize a typed tag filter: strip, drop a leading #, lowercase.

    An empty result (blank input or a lone #) means no tag filter.
    """
    return (raw or "").strip().lstrip("#").strip().lower()


def record_has_tag(record: dict, tag: str) -> bool:
    """True when the record carries tag, compared case-insensitively."""
    wanted = normalize_tag(tag)
    if not wanted:
        return True
    return wanted in {normalize_tag(str(t)) for t in record.get("tags", []) or []}


def filter_by_tag(records: list, tag: str) -> list:
    """Records carrying tag (all of them when tag is empty), order kept."""
    if not normalize_tag(tag):
        return list(records)
    return [record for record in records if record_has_tag(record, tag)]


def available_tags(state: TuiState) -> list:
    """Sorted unique tags across all notes, for the tag-filter prompt."""
    tags = set()
    for record in state.records:
        for tag in record.get("tags", []) or []:
            normalized = normalize_tag(str(tag))
            if normalized:
                tags.add(normalized)
    return sorted(tags)


def visible_records(state: TuiState) -> list:
    """Notes matching the tag filter and search query, newest first.

    The tag filter applies first; an empty query then lists the matching
    notes newest first, and a query reuses the keyword recall BM25
    ranking (text plus tags, best score first) within that set.
    """
    records = filter_by_tag(state.records, state.tag_filter)
    if not state.query.strip():
        return list(reversed(records))
    return search_mod.recall(records, state.query, limit=len(records))


def selected_record(state: TuiState) -> dict | None:
    """The note under the cursor, or None when the list is empty."""
    visible = visible_records(state)
    if not visible or state.cursor < 0 or state.cursor >= len(visible):
        return None
    return visible[state.cursor]


def clamp_cursor(state: TuiState) -> None:
    """Keep the cursor on a visible note after the list changes."""
    count = len(visible_records(state))
    if count == 0:
        state.cursor = 0
    else:
        state.cursor = max(0, min(state.cursor, count - 1))


def move_cursor(state: TuiState, delta: int) -> None:
    """Move the cursor by delta, stopping at the ends of the list."""
    count = len(visible_records(state))
    if count == 0:
        state.cursor = 0
        return
    state.cursor = max(0, min(state.cursor + delta, count - 1))


def truncate(text: str, width: int) -> str:
    """Shorten text to fit width, adding ... when it was cut."""
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    if width <= 3:
        return text[:width]
    return text[: width - 3] + "..."


def format_list_line(record: dict, width: int) -> str:
    """One-line summary for the list view: short id, session, text, tags."""
    text = " ".join(str(record.get("text", "")).split())
    tags = " ".join(f"#{tag}" for tag in record.get("tags", []))
    line = f"{str(record.get('id', ''))[:8]} [{record.get('session', 'default')}] {text}"
    if tags:
        line += f" {tags}"
    return truncate(line, width)


def format_detail_lines(record: dict, width: int) -> list:
    """Full-note lines for the detail view, wrapped to width."""
    lines = [
        f"id: {record.get('id', '')}",
        f"timestamp: {record.get('timestamp', '')}",
        f"session: {record.get('session', 'default')}",
    ]
    tags = record.get("tags", [])
    lines.append(f"tags: {', '.join(tags) if tags else '-'}")
    if record.get("policy_key"):
        lines.append(f"policy_key: {record.get('policy_key')}")
        lines.append(f"scope: {record.get('scope', 'all')}")
    lines.append("")
    wrap_width = max(1, width)
    lines.extend(textwrap.wrap(str(record.get("text", "")), width=wrap_width) or [""])
    return lines


def parse_add_text(raw: str) -> tuple:
    """Split add-mode input into (text, tags).

    Words starting with # become tags (lowercased, without the #); the
    rest is the note text. A lone # is kept as text.
    """
    text_parts = []
    tags = []
    for word in (raw or "").split():
        if word.startswith("#") and len(word) > 1:
            tags.append(word[1:].lower())
        else:
            text_parts.append(word)
    return " ".join(text_parts), sorted(set(tags))


def reload(state: TuiState, store_path: Path) -> None:
    """Re-read the store into state and keep the cursor valid."""
    state.records = store_mod.load_all(store_path)
    clamp_cursor(state)


def save_add(state: TuiState, store_path: Path) -> dict | None:
    """Save the add-mode buffer as a note. Returns the record, or None.

    Returns None (and keeps add mode open with a message) when the buffer
    has no note text. On success the list is reloaded, the search and
    tag filter are cleared so the new note is visible, and the mode
    returns to list.
    """
    text, tags = parse_add_text(state.add_text)
    if not text:
        state.message = "Note text must not be empty."
        return None
    record = store_mod.append(store_path, text, tags=tags)
    state.add_text = ""
    state.query = ""
    state.tag_filter = ""
    state.tag_input = ""
    state.mode = "list"
    state.message = f"Saved note {record['id'][:8]}."
    reload(state, store_path)
    return record


def save_edit(state: TuiState, store_path: Path) -> dict | None:
    """Save the edit-mode buffer over the selected note. Returns the record.

    Goes through store.update, the same write path as CLI ``edit``, so the
    id, timestamp, tags and session are kept. Returns None (and keeps edit
    mode open with a message) when the buffer is empty; when the note is
    already gone the mode returns to list. On success the search and tag
    filter are kept and the cursor follows the edited note when it is
    still visible.
    """
    if not state.edit_text.strip():
        state.message = "Note text must not be empty."
        return None
    record = store_mod.update(store_path, state.edit_id, text=state.edit_text)
    state.edit_text = ""
    state.edit_id = ""
    state.mode = "list"
    if record is None:
        state.message = "Note is already gone."
        reload(state, store_path)
        return None
    state.message = f"Saved note {record['id'][:8]}."
    reload(state, store_path)
    for index, visible in enumerate(visible_records(state)):
        if visible.get("id") == record["id"]:
            state.cursor = index
            break
    return record


def delete_selected(state: TuiState, store_path: Path) -> bool:
    """Delete the note under the cursor. Returns True when one was removed."""
    record = selected_record(state)
    if record is None:
        state.mode = "list"
        return False
    removed = store_mod.delete(store_path, str(record.get("id", "")))
    state.mode = "list"
    state.message = (
        f"Deleted note {str(record.get('id', ''))[:8]}." if removed else "Note is already gone."
    )
    reload(state, store_path)
    return removed


def handle_key(state: TuiState, key: str | None) -> str | None:
    """Apply one logical key to the state.

    Returns ACTION_QUIT, ACTION_SAVE, ACTION_EDIT or ACTION_DELETE when
    the caller should act on the key (quit, save the add buffer, save the
    edit buffer, delete the selected note); otherwise returns None.
    Unknown keys cancel confirmation and are ignored in other modes.
    """
    if state.mode == "confirm":
        return _handle_confirm_key(state, key)
    if key is None:
        return None
    if state.mode == "detail":
        return _handle_detail_key(state, key)
    if state.mode == "add":
        return _handle_add_key(state, key)
    if state.mode == "edit":
        return _handle_edit_key(state, key)
    return _handle_list_key(state, key)


def _apply_tag_input(state: TuiState) -> None:
    """Apply the typed tag filter; empty input clears the filter."""
    state.filtering_tag = False
    state.tag_filter = normalize_tag(state.tag_input)
    state.tag_input = state.tag_filter
    state.cursor = 0
    if not state.tag_filter:
        state.message = "Tag filter cleared."
    elif not filter_by_tag(state.records, state.tag_filter):
        state.message = f"No notes with tag #{state.tag_filter}."
    else:
        state.message = f"Showing notes tagged #{state.tag_filter}."


def _handle_list_key(state: TuiState, key: str) -> str | None:
    if state.filtering_tag:
        if key == ESC:
            state.filtering_tag = False
            state.tag_input = state.tag_filter
        elif key == ENTER:
            _apply_tag_input(state)
        elif key == BACKSPACE:
            state.tag_input = state.tag_input[:-1]
        elif len(key) == 1 and key.isprintable():
            state.tag_input += key
        return None
    if state.searching:
        if key in (ESC, ENTER):
            state.searching = False
        elif key == BACKSPACE:
            state.query = state.query[:-1]
            state.cursor = 0
        elif len(key) == 1 and key.isprintable():
            state.query += key
            state.cursor = 0
        return None
    if key in (UP, "k"):
        move_cursor(state, -1)
    elif key in (DOWN, "j"):
        move_cursor(state, 1)
    elif key == ENTER:
        if selected_record(state) is not None:
            state.mode = "detail"
            state.detail_scroll = 0
    elif key == "/":
        state.searching = True
        state.message = ""
    elif key == "t":
        state.filtering_tag = True
        state.tag_input = state.tag_filter
        state.message = ""
    elif key == "a":
        state.mode = "add"
        state.add_text = ""
        state.message = ""
    elif key == "e":
        record = selected_record(state)
        if record is not None:
            state.mode = "edit"
            state.edit_id = str(record.get("id", ""))
            state.edit_text = str(record.get("text", ""))
            state.message = ""
    elif key == "d":
        if selected_record(state) is not None:
            state.mode = "confirm"
    elif key == "q":
        return ACTION_QUIT
    elif key == ESC and (state.query or state.tag_filter):
        state.query = ""
        state.tag_filter = ""
        state.tag_input = ""
        state.cursor = 0
        state.message = ""
    return None


def _handle_detail_key(state: TuiState, key: str) -> str | None:
    if key in ("q", ESC, ENTER):
        state.mode = "list"
        state.detail_scroll = 0
    elif key == UP:
        state.detail_scroll = max(0, state.detail_scroll - 1)
    elif key == DOWN:
        state.detail_scroll += 1
    return None


def _handle_add_key(state: TuiState, key: str) -> str | None:
    if key == ESC:
        state.mode = "list"
        state.add_text = ""
        state.message = ""
    elif key == ENTER:
        return ACTION_SAVE
    elif key == BACKSPACE:
        state.add_text = state.add_text[:-1]
    elif len(key) == 1 and key.isprintable():
        state.add_text += key
    return None


def _handle_edit_key(state: TuiState, key: str) -> str | None:
    if key == ESC:
        state.mode = "list"
        state.edit_text = ""
        state.edit_id = ""
        state.message = ""
    elif key == ENTER:
        return ACTION_EDIT
    elif key == BACKSPACE:
        state.edit_text = state.edit_text[:-1]
    elif len(key) == 1 and key.isprintable():
        state.edit_text += key
    return None


def _handle_confirm_key(state: TuiState, key: str | None) -> str | None:
    if key == "y":
        return ACTION_DELETE
    state.mode = "list"
    return None


def translate_key(code: int) -> str | None:
    """Translate a curses getch() code into a logical key, or None."""
    if curses is not None:
        if code == curses.KEY_UP:
            return UP
        if code == curses.KEY_DOWN:
            return DOWN
        if code == curses.KEY_BACKSPACE:
            return BACKSPACE
    if code in (10, 13):
        return ENTER
    if code == 27:
        return ESC
    if code in (8, 127):
        return BACKSPACE
    if 32 <= code <= 126:
        return chr(code)
    return None


def _safe_addstr(screen, y: int, x: int, text: str, attr: int = 0) -> None:
    """Write text, ignoring errors from writing at the screen edge."""
    try:
        if attr:
            screen.addstr(y, x, text, attr)
        else:
            screen.addstr(y, x, text)
    except Exception:  # noqa: BLE001 - curses raises on edge writes; skip them
        pass


def _header(screen, state: TuiState, width: int) -> None:
    count = len(state.records)
    noun = "note" if count == 1 else "notes"
    if state.filtering_tag:
        tag = f"  tag: {state.tag_input}_"
    elif state.tag_filter:
        shown = len(filter_by_tag(state.records, state.tag_filter))
        tag = f"  tag: #{state.tag_filter} ({shown} shown, Esc clears)"
    else:
        tag = "  t to filter by tag"
    if state.searching:
        query = f"  search: {state.query}_"
    elif state.query:
        query = f"  search: {state.query} (Esc clears)"
    else:
        query = "  / to search"
    _safe_addstr(screen, 0, 0, truncate(f"agent-memory - {count} {noun}{tag}{query}", width))


def _footer(screen, state: TuiState, height: int, width: int) -> None:
    hints = {
        "list": "j/k move - Enter view - / search - t tag - a add - e edit - d delete - q quit",
        "detail": "Up/Down scroll - q/Esc back to list",
        "add": "Enter save - Esc cancel - #tag adds a tag",
        "edit": "Enter save - Esc cancel",
        "confirm": "y delete - any other key cancels",
    }
    if state.searching:
        hints["list"] = "type to filter - Backspace deletes - Esc/Enter done"
    if state.filtering_tag:
        tags = ", ".join(available_tags(state)) or "none yet"
        hints["list"] = f"type a tag, Enter applies (empty clears), Esc cancels - tags: {tags}"
    if state.message:
        _safe_addstr(screen, height - 2, 0, truncate(state.message, width))
    _safe_addstr(screen, height - 1, 0, truncate(hints[state.mode], width))


def draw_list(screen, state: TuiState) -> None:
    """Render the note list. The selected line is highlighted."""
    height, width = screen.getmaxyx()
    screen.clear()
    _header(screen, state, width)
    visible = visible_records(state)
    rows = max(0, height - 3)
    start = 0
    if state.cursor >= start + rows:
        start = state.cursor - rows + 1
    if not visible:
        if state.tag_filter or state.query:
            _safe_addstr(screen, 2, 0, "No notes match the current filter. Esc clears it.")
        else:
            _safe_addstr(screen, 2, 0, "No notes yet. Press a to add one.")
    for i, record in enumerate(visible[start : start + rows]):
        line = format_list_line(record, max(0, width - 1))
        attr = _reverse_attr() if start + i == state.cursor else 0
        _safe_addstr(screen, 2 + i, 0, line, attr)
    _footer(screen, state, height, width)
    screen.refresh()


def draw_detail(screen, state: TuiState) -> None:
    """Render the selected note in full."""
    height, width = screen.getmaxyx()
    screen.clear()
    _header(screen, state, width)
    record = selected_record(state)
    if record is None:
        _safe_addstr(screen, 2, 0, "No note selected.")
    else:
        lines = format_detail_lines(record, max(1, width - 1))
        rows = max(0, height - 3)
        max_scroll = max(0, len(lines) - rows)
        scroll = max(0, min(state.detail_scroll, max_scroll))
        for i, line in enumerate(lines[scroll : scroll + rows]):
            _safe_addstr(screen, 2 + i, 0, line)
    _footer(screen, state, height, width)
    screen.refresh()


def draw_add(screen, state: TuiState) -> None:
    """Render the add-note input line."""
    height, width = screen.getmaxyx()
    screen.clear()
    _header(screen, state, width)
    _safe_addstr(screen, 2, 0, "Add a note:")
    _safe_addstr(screen, 3, 0, truncate(state.add_text, max(0, width - 1)))
    _footer(screen, state, height, width)
    screen.refresh()


def draw_edit(screen, state: TuiState) -> None:
    """Render the edit-note input line, prefilled with the note text."""
    height, width = screen.getmaxyx()
    screen.clear()
    _header(screen, state, width)
    _safe_addstr(screen, 2, 0, "Edit note:")
    text = " ".join(state.edit_text.split())
    _safe_addstr(screen, 3, 0, truncate(text, max(0, width - 1)))
    _footer(screen, state, height, width)
    screen.refresh()


def draw_confirm(screen, state: TuiState) -> None:
    """Render the delete confirmation prompt."""
    height, width = screen.getmaxyx()
    screen.clear()
    _header(screen, state, width)
    record = selected_record(state)
    if record is None:
        _safe_addstr(screen, 2, 0, "No note selected.")
    else:
        _safe_addstr(screen, 2, 0, "Delete this note? (y/n)")
        _safe_addstr(screen, 3, 0, truncate(format_list_line(record, width), width))
    _footer(screen, state, height, width)
    screen.refresh()


_DRAW = {
    "list": draw_list,
    "detail": draw_detail,
    "add": draw_add,
    "edit": draw_edit,
    "confirm": draw_confirm,
}


def run(screen, store_path: Path) -> None:
    """Drive the TUI on an already-initialised curses screen."""
    state = TuiState(records=store_mod.load_all(store_path))
    screen.keypad(True)
    while True:
        _DRAW[state.mode](screen, state)
        action = handle_key(state, translate_key(screen.getch()))
        if action == ACTION_QUIT:
            return
        if action == ACTION_SAVE:
            if save_add(state, store_path) is None:
                continue
        elif action == ACTION_EDIT:
            if save_edit(state, store_path) is None and state.mode == "edit":
                continue
        elif action == ACTION_DELETE:
            delete_selected(state, store_path)


def run_tui(store_path: Path) -> int:
    """Start the TUI. Returns 0 on a clean quit, 2 when it cannot run."""
    if curses is None:
        print("error: tui needs curses, which is not available on this platform", file=sys.stderr)
        return 2
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("error: tui needs an interactive terminal", file=sys.stderr)
        return 2
    with contextlib.suppress(KeyboardInterrupt):
        curses.wrapper(run, store_path)
    return 0
