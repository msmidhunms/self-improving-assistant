"""The assistant's tools as plain functions, shared by every backend.

Each takes a ToolContext first. The context names the chat and comes from the
harness, never from the model, so a run can only act for its own chat.
"""

import hashlib
import inspect
import json
from pathlib import Path

from pydantic import create_model

from core import db, timers, vault
from core.memory_setup import Memory
from llm.base import ToolContext
from orchestrator import approvals, broker


def _dedupe_key(ctx: ToolContext, *parts) -> str:
    # shortcut: a retried run is deduped only if it repeats a call with identical arguments
    return hashlib.sha256(json.dumps([ctx.event_id, *parts]).encode()).hexdigest()


MAX_MESSAGES_PER_RUN = 5


def send_message(ctx: ToolContext, text: str) -> str:
    """Send the user a message now, before your final reply. Use for progress on long work.
    At most five per request."""
    conn = db.connect(ctx.db_path)
    key = f"run{ctx.event_id}:send:{_dedupe_key(ctx, 'send', text)}"
    already = conn.execute("SELECT 1 FROM outbox WHERE dedupe_key = ?", (key,)).fetchone()
    sent = conn.execute(
        "SELECT COUNT(*) FROM outbox WHERE dedupe_key LIKE ?", (f"run{ctx.event_id}:send:%",)
    ).fetchone()[0]
    if not already and sent >= MAX_MESSAGES_PER_RUN:
        raise ValueError(f"you have already sent {MAX_MESSAGES_PER_RUN} messages for this request")
    db.queue_reply(conn, ctx.channel, ctx.chat_id, text, key)
    return "sent"


def set_followup(ctx: ToolContext, minutes: float, note: str) -> str:
    """Wake up once after `minutes`. `note` says what to do or remind the user of then."""
    conn = db.connect(ctx.db_path)
    key = _dedupe_key(ctx, "followup", minutes, note)
    timer = timers.add_followup(conn, ctx.channel, ctx.chat_id, minutes, note, key, ctx.agent)
    return f"timer {timer} set"


def create_schedule(ctx: ToolContext, cron: str, instruction: str) -> str:
    """Repeat on a five-field cron expression in the user's local time, e.g. '0 8 * * *'."""
    conn = db.connect(ctx.db_path)
    key = _dedupe_key(ctx, "schedule", cron, instruction)
    timer = timers.add_schedule(conn, ctx.channel, ctx.chat_id, cron, instruction, key, ctx.agent)
    return f"timer {timer} set"


def list_timers(ctx: ToolContext) -> str:
    """List this chat's active follow-ups and schedules. Times are UTC."""
    conn = db.connect(ctx.db_path)
    rows = [dict(row) for row in timers.list_timers(conn, ctx.channel, ctx.chat_id)]
    return json.dumps(rows) if rows else "no active timers"


def cancel_timer(ctx: ToolContext, timer_id: int) -> str:
    """Cancel a follow-up or schedule by id."""
    conn = db.connect(ctx.db_path)
    found = timers.cancel(conn, ctx.channel, ctx.chat_id, timer_id)
    return "cancelled" if found else "no such active timer"


def _memory(ctx: ToolContext) -> Memory:
    if not ctx.memory_dir:
        raise ValueError("this run has no memory")
    return Memory(ctx.memory_dir)


def read_note(ctx: ToolContext, name: str) -> str:
    """Read one of your notes by name, as listed in your index."""
    return _memory(ctx).read(name)


def search_notes(ctx: ToolContext, query: str) -> str:
    """Search all your notes for lines matching a question or a few words, best first.
    Use it when the index does not show which note holds what you need."""
    from core import search

    hits = _memory(ctx).search(query, k=8)
    return search.render(hits) if hits else "no matching lines in your notes"


def write_note(ctx: ToolContext, name: str, content: str, summary: str) -> str:
    """Create or replace a note. `name` is lowercase words joined by hyphens; `summary` is
    one line for your index. Replacing overwrites, so include everything you want to keep."""
    _memory(ctx).save(content, name, summary, replace=True)
    return "saved"


def delete_note(ctx: ToolContext, name: str) -> str:
    """Delete a note that is wrong or no longer needed."""
    _memory(ctx).delete(name)
    return "deleted"


def _root(ctx: ToolContext) -> Path:
    if not ctx.memory_dir:
        raise ValueError("this run has no memory")
    return Path(ctx.memory_dir).parent


def request_note_access(ctx: ToolContext, owner: str, note: str, reason: str) -> str:
    """Ask the user to let you read one note of another agent for a few days. `reason` is shown
    to the user. You cannot read it until they approve."""
    return approvals.request_grant(db.connect(ctx.db_path), ctx, _root(ctx), owner, note, reason)


def read_shared_note(ctx: ToolContext, owner: str, note: str) -> str:
    """Read another agent's note, if the user has allowed it and the access has not ended."""
    conn = db.connect(ctx.db_path)
    return broker.read_granted(conn, _root(ctx), owner, note, ctx.agent)


def pool_list(ctx: ToolContext) -> str:
    """List the notes in the shared pool, which every agent can read and write."""
    conn = db.connect(ctx.db_path)
    index = broker.pool(_root(ctx)).index().strip() or "(the pool is empty)"
    broker.log_access(conn, ctx.agent, "pool", "read")
    return broker.untrusted("the shared pool index", index)


def pool_read(ctx: ToolContext, name: str) -> str:
    """Read a note from the shared pool."""
    conn = db.connect(ctx.db_path)
    text = broker.pool(_root(ctx)).read(name)
    broker.log_access(conn, ctx.agent, "pool", "read", None, name)
    return broker.untrusted(f"the shared pool, note {name}", text)


def pool_write(ctx: ToolContext, name: str, content: str, summary: str) -> str:
    """Write a note to the shared pool for other agents. You can only change notes you wrote."""
    conn = db.connect(ctx.db_path)
    store = broker.pool(_root(ctx))
    if name in store.topics():
        first = store.read(name).splitlines()[0]
        if first != f"Written by {ctx.agent}":
            raise ValueError(f"the pool note {name} belongs to another agent")
    body = f"Written by {ctx.agent}\n{content}"
    if len(body) > broker.POOL_NOTE_CHARS:
        raise ValueError(f"a pool note is at most {broker.POOL_NOTE_CHARS} characters")
    store.save(body, name, f"({ctx.agent}) {summary}", replace=True)
    broker.log_access(conn, ctx.agent, "pool", "write", None, name)
    return "saved to the shared pool"


def add_profile_fact(ctx: ToolContext, fact: str) -> str:
    """Make a lasting fact about the user known to every agent, such as where they live. One
    line. Other agents than the assistant need the user's approval first."""
    conn = db.connect(ctx.db_path)
    return approvals.request_profile_fact(conn, ctx, _root(ctx), fact)


ACTIONS = [
    send_message,
    set_followup,
    create_schedule,
    list_timers,
    cancel_timer,
    read_note,
    search_notes,
    write_note,
    delete_note,
    request_note_access,
    read_shared_note,
    pool_list,
    pool_read,
    pool_write,
    add_profile_fact,
]


def _model(fn):
    """A pydantic model of the arguments the model supplies (everything but ctx)."""
    params = list(inspect.signature(fn).parameters.values())[1:]
    return create_model(fn.__name__, **{p.name: (p.annotation, ...) for p in params})


def audit(ctx: ToolContext, name: str, arguments, outcome: str) -> None:
    """Note in the database that this agent called this tool, and how it went."""
    if not Path(ctx.db_path).is_file():
        return  # the audit trail is written to the real database, and never makes one
    args = arguments if isinstance(arguments, dict) else {"raw": str(arguments)}
    db.log_tool(db.connect(ctx.db_path), ctx.agent, ctx.event_id, name, args, outcome)


def available(ctx: ToolContext | None = None) -> list:
    """The tools this run may use."""
    if ctx is None or ctx.allowed is None:
        return ACTIONS
    return [fn for fn in ACTIONS if fn.__name__ in ctx.allowed]


def openai_schemas(ctx: ToolContext | None = None) -> list[dict]:
    """The tools in OpenAI function-calling format."""
    return [
        {
            "type": "function",
            "function": {
                "name": fn.__name__,
                "description": fn.__doc__,
                "parameters": _model(fn).model_json_schema(),
            },
        }
        for fn in available(ctx)
    ]


def call(ctx: ToolContext, name: str, arguments: str) -> str:
    """Run a tool for a model. Mistakes by the model come back as text it can correct."""
    fn = next((fn for fn in available(ctx) if fn.__name__ == name), None)
    if fn is None:
        return f"error: {name} is not a tool you can use"
    try:
        args = _model(fn).model_validate_json(arguments or "{}")
        result = fn(ctx, **dict(args))
    except ValueError as error:  # includes pydantic's validation errors
        audit(ctx, name, arguments, f"error: {error}")
        return vault.redact(f"error: {error}")
    audit(ctx, name, arguments, "ok")
    return vault.redact(result)
