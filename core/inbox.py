"""Where every incoming message enters, whichever channel it came through."""

from dataclasses import replace

from core import agents, db, vault
from core.events import Event
from orchestrator import approvals, broker

KEY_NOTICE = (
    "That message had something that looks like a secret key in it, so I removed the key before "
    "saving anything. Put keys in the vault instead: uv run python -m web.keys"
)


def accept(conn, event: Event) -> None:
    """Strip keys, answer /approve and similar commands, and queue the rest for the worker."""
    clean = vault.redact(event.text)
    if clean != event.text:  # a key pasted into the chat is never saved
        event = replace(event, text=clean)
        db.queue_reply(conn, event.channel, event.chat_id, KEY_NOTICE)
    if not (approvals.handle_command(conn, event) or broker.handle_command(conn, event)):
        db.add_event(conn, agents.route(event, agents.available()))
