"""Run the assistant: `uv run python -m core [--channel telegram] [--backend claude]`."""

import argparse
import fcntl
import logging
import os
import sys

from channels.console import Console
from channels.telegram import Telegram
from core import db, worker
from core.sessions import Sessions
from llm.claude_cli import ClaudeCLI
from llm.echo import Echo
from llm.openai_compat import OpenAICompat

BACKENDS = {"echo": Echo, "claude": ClaudeCLI, "openai": OpenAICompat}


def telegram_from_env() -> Telegram:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("Set TELEGRAM_BOT_TOKEN (see README).")
    allowed = os.environ.get("TELEGRAM_ALLOWED_CHAT_IDS", "").split(",")
    channel = Telegram(token, {chat_id.strip() for chat_id in allowed if chat_id.strip()})
    try:
        channel.call("getMe")  # fail now on a bad token rather than retrying forever
    except OSError as error:
        sys.exit(f"Could not reach Telegram: {error}")
    if not channel.allowed:
        logging.warning("TELEGRAM_ALLOWED_CHAT_IDS is empty: all messages will be ignored")
    return channel


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", choices=["console", "telegram"], default="console")
    parser.add_argument("--backend", choices=BACKENDS, default="echo")
    args = parser.parse_args()
    logging.basicConfig(format="%(levelname)s %(message)s")

    # recover() assumes a single worker, so refuse to start a second one
    lock = open("assistant.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("The assistant is already running in this folder.")

    channel = telegram_from_env() if args.channel == "telegram" else Console()
    backend, sessions = BACKENDS[args.backend](), Sessions()
    conn = db.connect("assistant.db")
    db.recover(conn)
    try:
        while True:
            # work first, so events left over from a previous run are answered
            while worker.run_once(conn, backend, sessions):
                worker.deliver(conn, channel)
            worker.deliver(conn, channel)
            for event in channel.receive():
                db.add_event(conn, event)
    except (EOFError, KeyboardInterrupt):
        print()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
