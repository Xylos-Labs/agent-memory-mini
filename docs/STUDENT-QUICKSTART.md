# Student quickstart

A short first session with agent-memory-mini. It runs offline on your own
computer: no server, no API key and no account. Everything is stored in one
plain file (`.agent-memory/memory.jsonl`) inside the folder where you run
the commands, so make a new folder for practice first.

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.

## 1. Install

You need Python 3.10 or newer. Check it with `python --version`.

```bash
python -m pip install agent-memory-mini
```

Check that the command works:

```bash
agent-memory --version
```

If `agent-memory` is not found, use `python -m agent_memory` in place of
`agent-memory` in the rest of this guide.

## 2. Make a practice folder

```bash
mkdir agent-memory-practice
cd agent-memory-practice
```

The store is created on first use inside this folder.

## 3. Save notes

```bash
agent-memory save "The history essay is due on Friday"
agent-memory save "Chapter 4 covers the causes of the war" --tags history,reading
agent-memory save "Lab group meets at 3pm in room 12" --tags lab --session biology
```

`save` is the easy name for `remember`. Notes get a timestamp, an ID, a
session (the default is `default`) and any tags you give them.

## 4. Find notes again

```bash
agent-memory ask "when is the essay due"
agent-memory ask "war causes" --tag history
agent-memory list --limit 5
```

`ask` is the easy name for `recall`. It searches note text and tags and
returns the best matches first.

## 5. See what is stored

```bash
agent-memory sessions
agent-memory tags --sort count
agent-memory summary --days 7
```

Sessions group notes by project or subject. Tags are labels you choose.
`summary` shows counts by tag and session.

## 6. Keep a store small

Preview a deletion first; nothing is removed without a confirmation:

```bash
agent-memory forget <note-id> --dry-run
agent-memory forget <note-id>
```

List the newest notes and their IDs with `agent-memory list`.

## 7. Clean up

Delete the practice folder (and its `.agent-memory` store) when you are
done. Your normal work folders are not touched.

## Next steps

- Run `agent-memory --help` or `agent-memory <command> --help` for all options.
- Try the Python API example: `python examples/quickstart.py`.
- Read `README.md` for search modes, imports and exports, encryption,
  backups, git-backed sync and the MCP server.
