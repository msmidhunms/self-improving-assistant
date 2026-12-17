"""Copy Markdown notes into the memory backend chosen in the settings.

    uv run python -m scripts.migrate_memory --dry-run
    uv run python -m scripts.migrate_memory

Needed once, after changing `memory.backend` from `files` to another one. Reads every
`memory/<agent>/notes/` and the shared pool, keeps each note's summary and date, and never
changes the Markdown notes. A note the new backend already has is left as it is there, so
running it again adds nothing twice. Stop the assistant first.
"""

import argparse
import json
import sys
from pathlib import Path

from swapkit.memory import memories

from core import config, memory_setup, vault
from core.memory_setup import LOCATION, ROOT, Memory

DONE_FILE = ".migrated"  # the notes copied so far, by backend


def _open_if_it_exists(folder: Path) -> Memory | None:
    """The agent's store; None if it has none yet, as opening one would create it."""
    chosen = memory_setup.settings()
    backend = chosen["backend"]
    if backend in LOCATION:
        where = chosen[backend][LOCATION[backend]]
        if not Path(where.format(root=folder.parent, agent=folder.name)).exists():
            return None
    return Memory(folder)


def migrate(folder: Path, dry_run: bool = False) -> dict[str, list[str]]:
    """Copy one agent's notes. Returns the note names by what happened to them."""
    backend = memory_setup.settings()["backend"]
    result = {"copied": [], "already there": [], "different there, kept": [], "failed": []}
    store = _open_if_it_exists(folder)
    there = set(store.topics()) if store else set()
    done_path = folder / DONE_FILE
    done = json.loads(done_path.read_text()) if done_path.exists() else {}
    # an empty store means a fresh start, so an earlier run no longer counts
    copied_before = set(done.get(backend, [])) if there else set()

    for note in memories.create("files", directory=str(folder)).notes():
        if note.topic in there:
            same = store.read(note.topic).strip() == vault.redact(note.content).strip()
            result["already there" if same else "different there, kept"].append(note.topic)
        elif note.topic in copied_before:
            # deleted or merged away since the last run; copying it would bring it back
            result["already there"].append(note.topic)
        else:
            if not dry_run:
                store = store or Memory(folder)
                try:
                    store.save(note.content, note.topic, note.summary, modified=note.modified)
                except ValueError as error:
                    result["failed"].append(f"{note.topic} ({error})")
                    continue
                copied_before.add(note.topic)
                done_path.write_text(json.dumps(done | {backend: sorted(copied_before)}))
            result["copied"].append(note.topic)
    return result


def main(argv: list[str] | None = None, root: Path = ROOT / "memory") -> int:
    parser = argparse.ArgumentParser(description="Copy notes into the chosen memory backend.")
    parser.add_argument("--dry-run", action="store_true", help="show what would be copied")
    parser.add_argument("--config", help="the settings file, if not assistant.yaml")
    args = parser.parse_args(argv)
    try:
        memory_setup.configure(config.load(args.config).memory)
    except config.ConfigError as error:
        sys.exit(f"Config: {error}")
    print(f"backend: {memory_setup.settings()['backend']}{' (dry run)' if args.dry_run else ''}")

    folders = sorted(path.parent for path in [*root.glob("*/notes"), *root.glob("_shared/*/notes")])
    if not folders:
        print(f"no Markdown notes in {root}; nothing to copy")
    failed = False
    for folder in folders:
        result = migrate(folder, args.dry_run)
        failed = failed or bool(result["failed"])
        print(f"{folder.relative_to(root)}:")
        for outcome, names in result.items():
            if names:
                label = "would copy" if args.dry_run and outcome == "copied" else outcome
                print(f"  {label}: {len(names)} ({', '.join(names)})")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
