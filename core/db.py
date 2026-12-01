import sqlite3
from pathlib import Path

from core.events import Event, Source, Status

SCHEMA = Path(__file__).with_name("schema.sql")
MAX_ATTEMPTS = 3


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA.read_text())
    return conn


def add_event(conn: sqlite3.Connection, event: Event) -> int | None:
    """Queue an event. Returns None if this channel message was already queued."""
    with conn:
        row = conn.execute(
            "INSERT INTO events (source, text, channel, chat_id, external_id, priority)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (channel, chat_id, external_id) DO NOTHING RETURNING id",
            (
                event.source,
                event.text,
                event.channel,
                event.chat_id,
                event.external_id,
                event.priority,
            ),
        ).fetchone()
    return row["id"] if row else None


def claim_next(conn: sqlite3.Connection) -> Event | None:
    """Atomically move the most urgent, oldest pending event to processing."""
    with conn:
        row = conn.execute(
            "UPDATE events SET status = 'processing', attempts = attempts + 1"
            " WHERE id = (SELECT id FROM events WHERE status = 'pending'"
            " ORDER BY priority, id LIMIT 1) RETURNING *"
        ).fetchone()
    if row is None:
        return None
    return Event(
        source=Source(row["source"]),
        text=row["text"],
        channel=row["channel"],
        chat_id=row["chat_id"],
        external_id=row["external_id"],
        status=Status(row["status"]),
        id=row["id"],
    )


def complete(conn: sqlite3.Connection, event: Event, replies: list[str]) -> bool:
    """Write replies and mark the event done in one transaction.

    Returns False, writing nothing, if the event is not being processed.
    """
    with conn:
        done = conn.execute(
            "UPDATE events SET status = 'done' WHERE id = ? AND status = 'processing'",
            (event.id,),
        ).rowcount
        if done:
            conn.executemany(
                "INSERT INTO outbox (event_id, channel, chat_id, text) VALUES (?, ?, ?, ?)",
                [(event.id, event.channel, event.chat_id, text) for text in replies],
            )
    return bool(done)


def fail(conn: sqlite3.Connection, event: Event, replies: list[str]) -> None:
    """Mark the event failed and tell the user, in one transaction."""
    with conn:
        failed = conn.execute(
            "UPDATE events SET status = 'failed' WHERE id = ? AND status = 'processing'",
            (event.id,),
        ).rowcount
        if failed:
            conn.executemany(
                "INSERT INTO outbox (event_id, channel, chat_id, text) VALUES (?, ?, ?, ?)",
                [(event.id, event.channel, event.chat_id, text) for text in replies],
            )


def recover(conn: sqlite3.Connection) -> None:
    """Call on worker start: retry interrupted events, give up after MAX_ATTEMPTS."""
    # shortcut: assumes a single worker; add leases before running more than one.
    with conn:
        conn.execute(
            "UPDATE events SET status = CASE WHEN attempts >= ? THEN 'failed' ELSE 'pending' END"
            " WHERE status = 'processing'",
            (MAX_ATTEMPTS,),
        )


def pending_replies(conn: sqlite3.Connection, channel: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, chat_id, text FROM outbox WHERE channel = ? AND status = 'pending' ORDER BY id",
        (channel,),
    ).fetchall()


def recent_turns(
    conn: sqlite3.Connection, channel: str, chat_id: str, limit: int
) -> list[tuple[str, str]]:
    """The last answered (message, reply) pairs of a chat, oldest first."""
    rows = conn.execute(
        "SELECT e.text AS message, o.text AS reply FROM events e"
        " JOIN outbox o ON o.event_id = e.id"
        " WHERE e.channel = ? AND e.chat_id = ? AND e.source = 'user' AND e.status = 'done'"
        " ORDER BY e.id DESC, o.id DESC LIMIT ?",
        (channel, chat_id, limit),
    ).fetchall()
    return [(row["message"], row["reply"]) for row in reversed(rows)]


def mark_failed(conn: sqlite3.Connection, reply_id: int) -> None:
    with conn:
        conn.execute("UPDATE outbox SET status = 'failed' WHERE id = ?", (reply_id,))


def mark_sent(conn: sqlite3.Connection, reply_id: int) -> None:
    with conn:
        conn.execute("UPDATE outbox SET status = 'done' WHERE id = ?", (reply_id,))
