import logging
import sqlite3

from channels.base import Channel, Undeliverable
from core import db
from core.sessions import Sessions
from llm.base import LLMBackend

log = logging.getLogger(__name__)

FAILURE_REPLY = "Sorry, I could not answer that. Please try again."


def run_once(conn: sqlite3.Connection, backend: LLMBackend, sessions: Sessions) -> bool:
    """Process one pending event. Returns False when the inbox is empty."""
    event = db.claim_next(conn)
    if event is None:
        return False
    try:
        reply = sessions.run(conn, backend, event)
    except Exception:
        log.exception("event %s failed", event.id)
        db.fail(conn, event, [FAILURE_REPLY])
    else:
        db.complete(conn, event, [reply.text])
    return True


def deliver(conn: sqlite3.Connection, channel: Channel) -> bool:
    """Send queued replies. Returns False if delivery should be retried later."""
    # shortcut: a crash between send and mark_sent resends that reply on restart.
    for row in db.pending_replies(conn, channel.name):
        try:
            channel.send(row["chat_id"], row["text"])
        except Undeliverable as error:
            log.error("reply %s dropped: %s", row["id"], error)
            db.mark_failed(conn, row["id"])
        except OSError as error:
            log.warning("delivery failed, will retry: %s", error)
            return False  # stop here so replies stay in order
        else:
            db.mark_sent(conn, row["id"])
    return True
