"""MCP server for one run: `python -m tools.server`, configured by environment.

Serves the functions in tools/actions.py to a backend that speaks MCP.
"""

import functools
import inspect
import os

from mcp.server import MCPServer

from core import vault
from llm.base import ToolContext
from tools.actions import ACTIONS, audit

server = MCPServer("assistant")


def _context() -> ToolContext:
    env = os.environ
    return ToolContext(
        env["ASSISTANT_DB"],
        env["ASSISTANT_CHANNEL"],
        env["ASSISTANT_CHAT_ID"],
        int(env["ASSISTANT_EVENT_ID"]),
        env.get("ASSISTANT_MEMORY_DIR"),
        env.get("ASSISTANT_AGENT", "assistant"),
    )


def _register(fn) -> None:
    allowed = os.environ.get("ASSISTANT_TOOLS")
    if allowed is not None and fn.__name__ not in allowed.split(","):
        return

    @functools.wraps(fn)
    def tool(*args, **kwargs):
        ctx = _context()
        try:
            result = fn(ctx, *args, **kwargs)
        except Exception as error:
            audit(ctx, fn.__name__, kwargs, f"error: {error}")
            raise
        audit(ctx, fn.__name__, kwargs, "ok")
        return vault.redact(result) if isinstance(result, str) else result

    # hide ctx so the model is never offered it as an argument
    signature = inspect.signature(fn)
    tool.__signature__ = signature.replace(parameters=list(signature.parameters.values())[1:])
    server.add_tool(tool, name=fn.__name__, description=fn.__doc__)


for action in ACTIONS:
    _register(action)

if __name__ == "__main__":
    server.run()
