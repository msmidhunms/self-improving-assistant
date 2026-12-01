"""Ask the user before something outward-facing happens. Silence means no.

An approval is a row in the database with an expiry. The user answers with a button or with
`/approve N` and `/deny N`. Only the chat that was asked can answer, and only once.
"""

import json
import re
import sqlite3
from datetime import UTC, date, datetime, timedelta

from core import db
from core.events import Event, Source
from core.timers import FORMAT
from orchestrator import spawner

TIMEOUT_MINUTES = 30
COOLDOWN_DAYS = 30  # a denied or ignored name is not proposed again for this long
COMMAND = re.compile(r"/(approve|deny)(?:\s+(\d+))?\s*", re.IGNORECASE)


def _now() -> datetime:
    return datetime.now(UTC)


def _stamp(moment: datetime) -> str:
    return moment.strftime(FORMAT)


def propose_spawn(
    conn: sqlite3.Connection,
    event: Event,
    spawn: dict,
    now: datetime | None = None,
    seed: str | None = None,
    why: str | None = None,
) -> tuple[str, list[list[str]]] | None:
    """Record a request to create an agent and return the message to show, or None.

    No request is made if one is already waiting in this chat, if the same name was recently
    turned down, or if the name cannot be used. Asking again for the same message returns the
    same request. `seed` is what the new agent is told about why it exists (the message by
    default) and `why` opens the message to the user.
    """
    now = now or _now()
    row = conn.execute(
        "SELECT * FROM approvals WHERE kind = 'spawn' AND event_id = ?", (event.id,)
    ).fetchone()
    if row is None:
        waiting = conn.execute(
            "SELECT 1 FROM approvals WHERE kind = 'spawn' AND status = 'pending'"
            " AND channel = ? AND chat_id = ? AND expires_at > ?",
            (event.channel, event.chat_id, _stamp(now)),
        ).fetchone()
        recent = conn.execute(
            "SELECT 1 FROM approvals WHERE kind = 'spawn' AND status IN ('denied', 'expired')"
            " AND json_extract(payload, '$.name') = ? AND created_at > ?",
            (spawn["name"], _stamp(now - timedelta(days=COOLDOWN_DAYS))),
        ).fetchone()
        try:
            spawner.check_name(spawn["name"])
            full = spawner.count() >= spawner.MAX_SPAWNED
        except ValueError:
            return None
        if waiting or recent or full:
            return None
        payload = {"name": spawn["name"], "role": spawn["role"], "seed": seed or event.text}
        if why:
            payload["why"] = why
        with conn:
            row = conn.execute(
                "INSERT INTO approvals (kind, payload, channel, chat_id, event_id, expires_at)"
                " VALUES ('spawn', ?, ?, ?, ?, ?) RETURNING *",
                (
                    json.dumps(payload),
                    event.channel,
                    event.chat_id,
                    event.id,
                    _stamp(now + timedelta(minutes=TIMEOUT_MINUTES)),
                ),
            ).fetchone()
    if row["status"] != "pending":
        return None
    payload = json.loads(row["payload"])
    opening = payload.get("why") or "I could create a new agent for this."
    text = (
        f"{opening}\nIt would be called {payload['name']}: {payload['role']}\n"
        f"Create it? If you do not answer within {TIMEOUT_MINUTES} minutes I will not.\n"
        f"(Or reply /approve {row['id']} or /deny {row['id']}.)"
    )
    return text, [["Create it", f"approve:{row['id']}"], ["No thanks", f"deny:{row['id']}"]]


def decide(
    conn: sqlite3.Connection,
    approval_id: int,
    approve: bool,
    channel: str,
    chat_id: str,
    now: datetime | None = None,
) -> sqlite3.Row | None:
    """Record the answer. None if the request is unknown, answered, expired or not yours."""
    now = now or _now()
    with conn:
        return conn.execute(
            "UPDATE approvals SET status = ?, decided_at = ? WHERE id = ? AND status = 'pending'"
            " AND channel = ? AND chat_id = ? AND expires_at > ? RETURNING *",
            (
                "approved" if approve else "denied",
                _stamp(now),
                approval_id,
                channel,
                chat_id,
                _stamp(now),
            ),
        ).fetchone()


def _carry_out(conn: sqlite3.Connection, row: sqlite3.Row, today: date) -> str:
    payload = json.loads(row["payload"])
    try:
        spawner.create(payload["name"], payload["role"], payload["seed"], today)
    except ValueError as error:
        with conn:
            conn.execute("UPDATE approvals SET status = 'failed' WHERE id = ?", (row["id"],))
        return f"I could not create {payload['name']}: {error}"
    name = payload["name"]
    return f"Done. {name} now exists. Start a message with /{name} to talk to it, or just ask."


def handle_command(conn: sqlite3.Connection, event: Event, today: date | None = None) -> bool:
    """Answer `/approve N` or `/deny N`. True if the message was one, so it goes no further."""
    match = COMMAND.fullmatch(event.text.strip())
    if event.source is not Source.USER or not match:
        return False
    approve = match[1].lower() == "approve"
    approval_id = int(match[2]) if match[2] else None
    if approval_id is None:  # a bare /approve answers the one request waiting here
        waiting = conn.execute(
            "SELECT id FROM approvals WHERE status = 'pending' AND channel = ? AND chat_id = ?",
            (event.channel, event.chat_id),
        ).fetchall()
        approval_id = waiting[0]["id"] if len(waiting) == 1 else None
    row = decide(conn, approval_id, approve, event.channel, event.chat_id) if approval_id else None
    if row is None:
        reply = "I have no open request with that number. It may have timed out or been answered."
    elif not approve:
        reply = "Okay, I will not create it."
    else:
        reply = _carry_out(conn, row, today or date.today())
    db.queue_reply(conn, event.channel, event.chat_id, reply)
    return True


def expire_due(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    """Turn unanswered requests into refusals and tell the user. Returns how many."""
    now = now or _now()
    with conn:
        rows = conn.execute(
            "UPDATE approvals SET status = 'expired' WHERE status = 'pending' AND expires_at <= ?"
            " RETURNING *",
            (_stamp(now),),
        ).fetchall()
    for row in rows:
        name = json.loads(row["payload"]).get("name", "it")
        text = f"No answer, so I did not create {name}."
        db.queue_reply(conn, row["channel"], row["chat_id"], text, f"expired-{row['id']}")
    return len(rows)
