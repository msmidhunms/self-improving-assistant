"""Console chat loop: `uv run python -m core [--backend claude]`."""

import argparse

from channels.console import Console
from core import db, worker
from llm.claude_cli import ClaudeCLI
from llm.echo import Echo

BACKENDS = {"echo": Echo, "claude": ClaudeCLI}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=BACKENDS, default="echo")
    args = parser.parse_args()
    conn = db.connect("assistant.db")
    channel, backend = Console(), BACKENDS[args.backend]()
    db.recover(conn)
    try:
        while True:
            # work first, so events left over from a previous run are answered
            while worker.run_once(conn, backend):
                pass
            worker.deliver(conn, channel)
            for event in channel.receive():
                db.add_event(conn, event)
    except (EOFError, KeyboardInterrupt):
        print()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
