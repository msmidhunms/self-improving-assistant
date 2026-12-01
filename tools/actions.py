"""The assistant's tools as plain functions, shared by every backend.

Each takes a ToolContext first. The context names the chat and comes from the
harness, never from the model, so a run can only act for its own chat.
"""

import hashlib
import inspect
import json

from pydantic import create_model

from core import db, timers
from core.memory import Memory
from llm.base import ToolContext


def _dedupe_key(ctx: ToolContext, *parts) -> str:
    # shortcut: a retried run is deduped only if it repeats a call with identical arguments
    return hashlib.sha256(json.dumps([ctx.event_id, *parts]).encode()).hexdigest()


def send_message(ctx: ToolContext, text: str) -> str:
    """Send the user a message now, before your final reply. Use for progress on long work."""
    conn = db.connect(ctx.db_path)
    db.queue_reply(conn, ctx.channel, ctx.chat_id, text, _dedupe_key(ctx, "send", text))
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


def write_note(ctx: ToolContext, name: str, content: str, summary: str) -> str:
    """Create or replace a note. `name` is lowercase words joined by hyphens; `summary` is
    one line for your index. Replacing overwrites, so include everything you want to keep."""
    _memory(ctx).write(name, content, summary)
    return "saved"


def delete_note(ctx: ToolContext, name: str) -> str:
    """Delete a note that is wrong or no longer needed."""
    _memory(ctx).delete(name)
    return "deleted"


ACTIONS = [
    send_message,
    set_followup,
    create_schedule,
    list_timers,
    cancel_timer,
    read_note,
    write_note,
    delete_note,
]


def _model(fn):
    """A pydantic model of the arguments the model supplies (everything but ctx)."""
    params = list(inspect.signature(fn).parameters.values())[1:]
    return create_model(fn.__name__, **{p.name: (p.annotation, ...) for p in params})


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
        return fn(ctx, **dict(args))
    except ValueError as error:  # includes pydantic's validation errors
        return f"error: {error}"
