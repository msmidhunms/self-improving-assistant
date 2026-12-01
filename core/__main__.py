"""Run the assistant: `uv run python -m core [--channel telegram] [--backend claude]`."""

import argparse
import fcntl
import logging
import os
import sys
import threading

from channels.console import Console
from channels.telegram import Telegram
from core import db, timers, worker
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


def receive_loop(db_path: str, channel, stop: threading.Event) -> None:
    conn = db.connect(db_path)
    while not stop.is_set():
        for event in channel.receive():
            db.add_event(conn, event)


def outbound_loop(db_path: str, channel, stop: threading.Event) -> None:
    """Fire due timers and send replies, also while a model run is in progress."""
    conn = db.connect(db_path)
    while not stop.is_set():
        timers.fire_due(conn, channel.name)
        delivered = worker.deliver(conn, channel)
        stop.wait(0.5 if delivered else 5)


def start(loop, channel, stop: threading.Event) -> threading.Thread:
    def guarded() -> None:
        try:
            loop("assistant.db", channel, stop)
        except EOFError:
            pass
        except Exception:
            logging.exception("%s stopped", loop.__name__)
        finally:
            stop.set()  # never keep running with a dead loop

    thread = threading.Thread(target=guarded, daemon=True)
    thread.start()
    return thread


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", choices=["console", "telegram"], default="console")
    parser.add_argument("--backend", choices=BACKENDS, default="echo")
    parser.add_argument("--agent", default="assistant", help="folder name under agents/")
    args = parser.parse_args()
    logging.basicConfig(format="%(levelname)s %(message)s")

    # recover() assumes a single worker, so refuse to start a second one
    lock = open("assistant.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("The assistant is already running in this folder.")

    channel = telegram_from_env() if args.channel == "telegram" else Console()
    backend, sessions = BACKENDS[args.backend](), Sessions(agent=args.agent)
    conn = db.connect("assistant.db")
    db.recover(conn)
    stop = threading.Event()
    start(receive_loop, channel, stop)
    outbound = start(outbound_loop, channel, stop)
    try:
        while True:
            stopping = stop.is_set()
            # includes events left over from a previous run
            while worker.run_once(conn, backend, sessions):
                pass
            if stopping:
                break
            stop.wait(0.2)
        outbound.join()
        worker.deliver(conn, channel)
        print()
    except KeyboardInterrupt:
        print()
    finally:
        stop.set()
        conn.close()


if __name__ == "__main__":
    main()
