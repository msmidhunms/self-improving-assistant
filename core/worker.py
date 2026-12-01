import json
import logging
import sqlite3
from dataclasses import replace

from channels.base import Channel, Undeliverable
from core import db, registry
from core.events import Source
from core.sessions import Sessions
from llm.base import LLMBackend
from orchestrator import approvals
from orchestrator.router import Router

log = logging.getLogger(__name__)

FAILURE_REPLY = "Sorry, I could not answer that. Please try again."


def run_once(
    conn: sqlite3.Connection, backend: LLMBackend, sessions: Sessions, router: Router | None = None
) -> bool:
    """Process one pending event. Returns False when the inbox is empty."""
    event = db.claim_next(conn)
    if event is None:
        return False
    try:
        replies = _answer(conn, backend, sessions, router, event)
    except Exception:
        log.exception("event %s failed", event.id)
        db.fail(conn, event, [FAILURE_REPLY])
    else:
        db.complete(conn, event, replies)
    return True


def _answer(conn, backend, sessions, router, event) -> list[str]:
    """Run the event as the right agent or agents and return the replies."""
    names = [event.agent]
    decision = None
    # messages for the assistant go through the router, which may pass them to specialists
    if router and event.source is Source.USER and event.agent == registry.DEFAULT:
        decision = router.decide(event.text, db.last_agent(conn, event.channel, event.chat_id))
        if decision.decision in ("route", "multi"):
            names = list(decision.agents)
        db.log_route(
            conn,
            event.id,
            {
                "decision": decision.decision,
                "proposed": decision.proposed,
                "agents": json.dumps(names),
                "confidence": decision.confidence,
                "reason": decision.reason,
                "input_tokens": decision.input_tokens,
                "output_tokens": decision.output_tokens,
                "seconds": decision.seconds,
            },
        )
    replies: list = []
    for name in names:
        reply = sessions.run(conn, backend, replace(event, agent=name))
        replies.append(reply.text if name == event.agent else f"[{name}] {reply.text}")
    if decision and decision.decision == "spawn":
        # the assistant still answers; the new agent exists only if the user approves
        proposal = approvals.propose_spawn(conn, event, decision.spawn)
        if proposal:
            replies.append(proposal)
    return replies


def deliver(conn: sqlite3.Connection, channel: Channel) -> bool:
    """Send queued replies. Returns False if delivery should be retried later."""
    # shortcut: a crash between send and mark_sent resends that reply on restart.
    for row in db.pending_replies(conn, channel.name):
        try:
            if row["buttons"]:
                channel.send(row["chat_id"], row["text"], buttons=json.loads(row["buttons"]))
            else:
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
