"""Run the assistant: `uv run python -m core [--channel telegram] [--backend claude]`."""

import argparse
import fcntl
import logging
import os
import sys
import threading
from dataclasses import replace
from datetime import datetime

from agents.research import digest
from channels.console import Console
from channels.telegram import Telegram
from core import agents, db, dreaming, timers, vault, worker
from core.memory import ROOT
from core.sessions import Sessions
from llm.claude_cli import ClaudeCLI
from llm.echo import Echo
from llm.openai_compat import OpenAICompat
from orchestrator import approvals, broker, topic_review
from orchestrator.router import Router

DREAM_HOUR = 3
KEY_NOTICE = (
    "That message had something that looks like a secret key in it, so I removed the key before "
    "saving anything. Put keys in the vault instead: uv run python -m web.keys"
)
BACKENDS = {"echo": Echo, "claude": ClaudeCLI, "openai": OpenAICompat}


def telegram_from_env() -> Telegram:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("Set TELEGRAM_BOT_TOKEN (see docs/usage.md).")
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
            clean = vault.redact(event.text)
            if clean != event.text:  # a key pasted into the chat is never saved
                event = replace(event, text=clean)
                db.queue_reply(conn, event.channel, event.chat_id, KEY_NOTICE)
            if not (approvals.handle_command(conn, event) or broker.handle_command(conn, event)):
                db.add_event(conn, agents.route(event, agents.available()))


def outbound_loop(db_path: str, channel, stop: threading.Event) -> None:
    """Fire due timers and send replies, also while a model run is in progress."""
    conn = db.connect(db_path)
    while not stop.is_set():
        timers.fire_due(conn, channel.name)
        approvals.expire_due(conn)
        delivered = worker.deliver(conn, channel)
        stop.wait(0.5 if delivered else 5)


def dream_loop(backend, every_days: int, stop: threading.Event) -> None:
    """Dream for each agent once its day comes, after DREAM_HOUR local time."""
    while not stop.is_set():
        now = datetime.now()
        if now.hour >= DREAM_HOUR:
            for agent, report in dreaming.run_due(backend, now.date(), every_days).items():
                logging.info("dreamed %s: %s", agent, report)
        stop.wait(300)


def digest_loop(backend, channel, hour: int, stop: threading.Event) -> None:
    """Send the research digest once a day, after `hour` local time."""
    conn = db.connect("assistant.db")
    base_url = os.environ.get("DIGEST_BASE_URL")
    while not stop.is_set():
        now = datetime.now()
        if now.hour >= hour:
            try:
                if digest.run_due(backend, channel, conn, now.date(), base_url):
                    logging.info("research digest queued")
            except Exception:
                logging.exception("research digest failed; will retry")
        stop.wait(300)


def review_loop(backend, hour: int, stop: threading.Event) -> None:
    """Once a day after `hour`, look for a topic the user keeps coming back to."""
    conn = db.connect("assistant.db")
    while not stop.is_set():
        if datetime.now().hour >= hour:
            try:
                offers = topic_review.run_due(conn, backend)
                if offers:
                    logging.info("topic review: %d agent offer(s) queued", offers)
            except Exception:
                logging.exception("topic review failed; will retry")
        stop.wait(300)


def start(loop, *args) -> threading.Thread:
    def guarded() -> None:
        try:
            loop(*args)
        except EOFError:
            pass
        except Exception:
            logging.exception("%s stopped", loop.__name__)
        finally:
            args[-1].set()  # never keep running with a dead loop; `stop` is always last

    thread = threading.Thread(target=guarded, daemon=True)
    thread.start()
    return thread


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", choices=["console", "telegram"], default="console")
    parser.add_argument("--backend", choices=BACKENDS, default="echo")
    parser.add_argument("--dream-every", type=int, default=1, help="days; 0 turns dreaming off")
    parser.add_argument("--router-model", default="haiku", help="Claude model that routes")
    parser.add_argument(
        "--no-routing", action="store_true", help="every message goes to the assistant"
    )
    parser.add_argument("--review-hour", type=int, default=4, help="local hour; -1 turns it off")
    parser.add_argument("--review-model", default="haiku", help="Claude model for the daily review")
    parser.add_argument("--digest-hour", type=int, default=7, help="local hour; -1 turns it off")
    args = parser.parse_args()
    logging.basicConfig(format="%(levelname)s %(message)s", level=logging.INFO)
    vault.protect_logs()
    loaded = vault.load_into_environment()
    if loaded:
        logging.info("loaded %d key(s) from the vault: %s", len(loaded), ", ".join(loaded))

    # recover() assumes a single worker, so refuse to start a second one
    lock = open("assistant.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("The assistant is already running in this folder.")

    channel = telegram_from_env() if args.channel == "telegram" else Console()
    backend, sessions = BACKENDS[args.backend](), Sessions(memory_root=ROOT / "memory")
    router = (
        None
        if args.no_routing or args.backend == "echo"
        else Router(ClaudeCLI(args.router_model) if args.backend == "claude" else backend)
    )
    conn = db.connect("assistant.db")
    db.recover(conn)
    stop = threading.Event()
    start(receive_loop, "assistant.db", channel, stop)
    outbound = start(outbound_loop, "assistant.db", channel, stop)
    if args.dream_every > 0 and args.backend != "echo":
        start(dream_loop, BACKENDS[args.backend](), args.dream_every, stop)
    if args.review_hour >= 0 and args.backend != "echo" and router:
        reviewer = ClaudeCLI(args.review_model) if args.backend == "claude" else backend
        start(review_loop, reviewer, args.review_hour, stop)
    if args.digest_hour >= 0 and args.backend != "echo":
        start(digest_loop, BACKENDS[args.backend](), channel, args.digest_hour, stop)
    try:
        while True:
            stopping = stop.is_set()
            # includes events left over from a previous run
            while worker.run_once(conn, backend, sessions, router):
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
