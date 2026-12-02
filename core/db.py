import json
import sqlite3
from pathlib import Path

from core import vault
from core.events import Event, Source, Status

SCHEMA = Path(__file__).with_name("schema.sql")
MAX_ATTEMPTS = 3


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA.read_text())
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns that a database created by an earlier version does not have."""
    agent = "agent TEXT NOT NULL DEFAULT 'assistant'"
    added = [("events", "batch_id INTEGER"), ("outbox", "dedupe_key TEXT")]
    for table, column in [
        *added,
        ("outbox", "buttons TEXT"),
        ("timers", "dedupe_key TEXT"),
        ("events", agent),
        ("timers", agent),
    ]:
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column.split()[0] not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
    for table in ("outbox", "timers"):
        conn.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {table}_dedupe ON {table} (dedupe_key)")


def add_event(conn: sqlite3.Connection, event: Event) -> int | None:
    """Queue an event. Returns None if this channel message was already queued."""
    with conn:
        row = conn.execute(
            "INSERT INTO events (source, text, channel, chat_id, external_id, priority, agent)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (channel, chat_id, external_id) DO NOTHING RETURNING id",
            (
                event.source,
                vault.redact(event.text),
                event.channel,
                event.chat_id,
                event.external_id,
                event.priority,
                event.agent,
            ),
        ).fetchone()
    return row["id"] if row else None


def claim_next(conn: sqlite3.Connection) -> Event | None:
    """Atomically move the next run's events to processing and return them as one.

    The most urgent, oldest pending event goes first. If it is a user message, the
    chat's other pending messages are merged into it.
    """
    with conn:
        head = conn.execute(
            "UPDATE events SET status = 'processing', attempts = attempts + 1, batch_id = id"
            " WHERE id = (SELECT id FROM events WHERE status = 'pending'"
            " ORDER BY priority, id LIMIT 1) RETURNING *"
        ).fetchone()
        if head is None:
            return None
        batch = [head]
        if head["source"] == Source.USER:
            batch += conn.execute(
                "UPDATE events SET status = 'processing', attempts = attempts + 1, batch_id = ?"
                " WHERE status = 'pending' AND source = 'user' AND channel = ? AND chat_id = ?"
                " AND agent = ? RETURNING *",
                (head["id"], head["channel"], head["chat_id"], head["agent"]),
            ).fetchall()
    return Event(
        source=Source(head["source"]),
        text="\n".join(row["text"] for row in sorted(batch, key=lambda row: row["id"])),
        channel=head["channel"],
        chat_id=head["chat_id"],
        external_id=head["external_id"],
        agent=head["agent"],
        status=Status(head["status"]),
        id=head["id"],
    )


def complete(conn: sqlite3.Connection, event: Event, replies: list) -> bool:
    """Write replies and mark the run's events done in one transaction.

    Returns False, writing nothing, if the event is not being processed.
    """
    return _finish(conn, event, Status.DONE, replies)


def fail(conn: sqlite3.Connection, event: Event, replies: list) -> bool:
    """Mark the run's events failed and tell the user, in one transaction."""
    return _finish(conn, event, Status.FAILED, replies)


Reply = str | tuple[str, list[list[str]]]  # text, or text with [label, data] buttons


def _finish(conn: sqlite3.Connection, event: Event, status: Status, replies: list[Reply]) -> bool:
    with conn:
        finished = conn.execute(
            "UPDATE events SET status = ? WHERE batch_id = ? AND status = 'processing'",
            (status, event.id),
        ).rowcount
        if finished:
            for reply in replies:
                text, buttons = (reply, None) if isinstance(reply, str) else reply
                conn.execute(
                    "INSERT INTO outbox (event_id, channel, chat_id, text, buttons)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (event.id, event.channel, event.chat_id, vault.redact(text), _json(buttons)),
                )
    return bool(finished)


def _json(buttons: list[list[str]] | None) -> str | None:
    return json.dumps(buttons) if buttons else None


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
        "SELECT id, chat_id, text, buttons FROM outbox"
        " WHERE channel = ? AND status = 'pending' ORDER BY id",
        (channel,),
    ).fetchall()


def recent_turns(
    conn: sqlite3.Connection, channel: str, chat_id: str, limit: int, agent: str = "assistant"
) -> list[tuple[str, str]]:
    """The last answered (message, reply) pairs of a chat with one agent, oldest first."""
    rows = conn.execute(
        "SELECT (SELECT group_concat(text, char(10)) FROM (SELECT text FROM events m"
        " WHERE m.batch_id = e.id OR m.id = e.id ORDER BY m.id)) AS message,"
        " o.text AS reply FROM events e"
        " JOIN outbox o ON o.event_id = e.id"
        " WHERE e.channel = ? AND e.chat_id = ? AND e.agent = ?"
        " AND e.source = 'user' AND e.status = 'done'"
        " ORDER BY e.id DESC, o.id DESC LIMIT ?",
        (channel, chat_id, agent, limit),
    ).fetchall()
    return [(row["message"], row["reply"]) for row in reversed(rows)]


def queue_reply(
    conn: sqlite3.Connection,
    channel: str,
    chat_id: str,
    text: str,
    dedupe_key: str | None = None,
    buttons: list[list[str]] | None = None,
) -> None:
    """Queue a message outside a run's final reply. A repeated key is ignored."""
    with conn:
        conn.execute(
            "INSERT INTO outbox (channel, chat_id, text, dedupe_key, buttons)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT (dedupe_key) DO NOTHING",
            (channel, chat_id, vault.redact(text), dedupe_key, _json(buttons)),
        )


def log_route(conn: sqlite3.Connection, event_id: int, row: dict) -> None:
    with conn:
        conn.execute(
            "INSERT INTO routing_log (event_id, decision, proposed, agents, confidence, reason,"
            " input_tokens, output_tokens, seconds)"
            " VALUES (:event_id, :decision, :proposed, :agents, :confidence, :reason,"
            " :input_tokens, :output_tokens, :seconds)",
            {"event_id": event_id, **row, "reason": vault.redact(str(row.get("reason", "")))},
        )


def last_agent(conn: sqlite3.Connection, channel: str, chat_id: str) -> str | None:
    """The specialist that answered this chat most recently, to help route follow-ups."""
    row = conn.execute(
        "SELECT r.agents FROM routing_log r JOIN events e ON e.id = r.event_id"
        " WHERE e.channel = ? AND e.chat_id = ? ORDER BY r.id DESC LIMIT 1",
        (channel, chat_id),
    ).fetchone()
    return json.loads(row["agents"])[0] if row else None


def log_tool(
    conn: sqlite3.Connection, agent: str, event_id: int | None, tool: str, args: dict, outcome: str
) -> None:
    """Record a tool call. Never lets the audit trail break the tool."""
    try:
        with conn:
            conn.execute(
                "INSERT INTO tool_log (agent, event_id, tool, args, outcome)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    agent,
                    event_id,
                    tool,
                    vault.redact(json.dumps(args, default=str))[:500],
                    vault.redact(outcome)[:200],
                ),
            )
    except sqlite3.Error:
        pass


def get_state(conn: sqlite3.Connection, key: str) -> dict:
    """What a background job saved last time, or an empty dict."""
    row = conn.execute("SELECT value FROM job_state WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else {}


def set_state(conn: sqlite3.Connection, key: str, value: dict) -> None:
    with conn:
        conn.execute(
            "INSERT INTO job_state (key, value) VALUES (?, ?)"
            " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value)),
        )


def mark_failed(conn: sqlite3.Connection, reply_id: int) -> None:
    with conn:
        conn.execute("UPDATE outbox SET status = 'failed' WHERE id = ?", (reply_id,))


def mark_sent(conn: sqlite3.Connection, reply_id: int) -> None:
    with conn:
        conn.execute("UPDATE outbox SET status = 'done' WHERE id = ?", (reply_id,))
