"""Save and recall two notes without touching your existing store."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_memory import Memory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?", default="staging", help="Try staging or Friday")
    query = parser.parse_args().query.strip()
    if not query:
        parser.error("query must not be blank")

    with TemporaryDirectory() as directory:
        store = Path(directory) / "notes.jsonl"
        memory = Memory(store=store)
        memory.remember("Run the staging checks before deploying.", tags=["release"])
        memory.remember("The team meets on Friday.", tags=["calendar"])

        # Open the file again to read the notes from disk.
        reader = Memory(store=store)
        print(f"Saved {reader.count()} notes. Results for {query!r}:")
        matches = reader.recall(query)
        for note in matches:
            print(note["text"])
        if not matches:
            print("No matches. Try staging or Friday.")


if __name__ == "__main__":
    main()
