import logging
import sqlite3

from channels.base import Channel
from core import db
from llm.base import LLMBackend

log = logging.getLogger(__name__)


def run_once(conn: sqlite3.Connection, backend: LLMBackend) -> bool:
    """Process one pending event. Returns False when the inbox is empty."""
    event = db.claim_next(conn)
    if event is None:
        return False
    try:
        reply = backend.run(event.text)
    except Exception:
        log.exception("event %s failed", event.id)
        db.fail(conn, event)
    else:
        db.complete(conn, event, [reply.text])
    return True


def deliver(conn: sqlite3.Connection, channel: Channel) -> None:
    # shortcut: a crash between send and mark_sent resends that reply on restart.
    for row in db.pending_replies(conn, channel.name):
        channel.send(row["chat_id"], row["text"])
        db.mark_sent(conn, row["id"])
