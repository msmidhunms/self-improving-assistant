"""MCP server for one run: `python -m tools.server`, configured by environment.

The chat comes from the environment, never from the model, so a run can only
message and manage timers for its own chat.
"""

import hashlib
import json
import os

from mcp.server import MCPServer

from core import db, timers

server = MCPServer("assistant")


def _context():
    env = os.environ
    return db.connect(env["ASSISTANT_DB"]), env["ASSISTANT_CHANNEL"], env["ASSISTANT_CHAT_ID"]


def _dedupe_key(*parts) -> str:
    # shortcut: a retried run is deduped only if it repeats a call with identical arguments
    raw = json.dumps([os.environ["ASSISTANT_EVENT_ID"], *parts])
    return hashlib.sha256(raw.encode()).hexdigest()


@server.tool()
def send_message(text: str) -> str:
    """Send the user a message now, before your final reply. Use for progress on long work."""
    conn, channel, chat_id = _context()
    db.queue_reply(conn, channel, chat_id, text, _dedupe_key("send", text))
    return "sent"


@server.tool()
def set_followup(minutes: float, note: str) -> str:
    """Wake up once after `minutes`. `note` says what to do or remind the user of then."""
    conn, channel, chat_id = _context()
    key = _dedupe_key("followup", minutes, note)
    return f"timer {timers.add_followup(conn, channel, chat_id, minutes, note, key)} set"


@server.tool()
def create_schedule(cron: str, instruction: str) -> str:
    """Repeat on a five-field cron expression in the user's local time, e.g. '0 8 * * *'."""
    conn, channel, chat_id = _context()
    key = _dedupe_key("schedule", cron, instruction)
    return f"timer {timers.add_schedule(conn, channel, chat_id, cron, instruction, key)} set"


@server.tool()
def list_timers() -> str:
    """List this chat's active follow-ups and schedules. Times are UTC."""
    conn, channel, chat_id = _context()
    rows = [dict(row) for row in timers.list_timers(conn, channel, chat_id)]
    return json.dumps(rows) if rows else "no active timers"


@server.tool()
def cancel_timer(timer_id: int) -> str:
    """Cancel a follow-up or schedule by id."""
    conn, channel, chat_id = _context()
    found = timers.cancel(conn, channel, chat_id, timer_id)
    return "cancelled" if found else "no such active timer"


if __name__ == "__main__":
    server.run()
