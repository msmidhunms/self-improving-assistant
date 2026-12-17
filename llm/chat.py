"""The model backends: swapkit-chat, set up for this app.

swapkit runs the model, keeps the conversation and counts tokens. This file adds what is
particular to the assistant: its tools, the user's local time, and keys from the vault kept
away from the model.
"""

import json
import os
import sys
from functools import partial
from pathlib import Path

from swapkit.chat import Chat, Tools, ToolServer, open_chat

from core import memory_setup, vault
from llm.base import LLMBackend, Reply, ToolContext, stamp_time
from tools import actions

ROOT = str(Path(__file__).parents[1])
SYSTEM_PROMPT = "You are a concise, helpful personal assistant."
BACKENDS = {  # the name in assistant.yaml -> swapkit's
    "echo": "echo",
    "claude": "claude_cli",
    "codex": "codex_cli",
    "openai": "openai_compat",
}


def open_backend(name: str, model: str = "") -> LLMBackend:
    """The backend `name`. An empty `model` means its default."""
    if name == "echo":
        return open_chat("echo")  # no model, so nothing to add
    options = {"environment": vault.clean_env}  # no key in what an agent can steer
    if name == "openai":
        model = model or os.environ.get("LLM_MODEL", "llama3.2")
        options["base_url"] = os.environ.get("LLM_BASE_URL", "http://localhost:11434/v1")
        options["api_key_env"] = "LLM_API_KEY"
    if model:
        options["model"] = model
    return AssistantChat(open_chat(BACKENDS[name], **options))


class AssistantChat:
    """A swapkit chat that offers the assistant's tools."""

    def __init__(self, chat: Chat):
        self.chat = chat

    def run(
        self,
        prompt: str,
        session_id: str | None = None,
        tools: ToolContext | None = None,
        system: str | None = None,
    ) -> Reply:
        offered = None
        if tools:
            prompt = stamp_time(prompt)
            offered = _tools(tools)
        try:
            return self.chat.run(prompt, session_id, offered, system or SYSTEM_PROMPT)
        except RuntimeError as error:  # may quote what the command printed
            raise RuntimeError(vault.redact(str(error))) from None


def _tools(context: ToolContext) -> Tools | None:
    functions = actions.openai_schemas(context)
    if not functions:  # an agent may be allowed none
        return None
    return Tools(_server(context), functions, partial(actions.call, context))


def _server(context: ToolContext) -> ToolServer:
    """How to start tools/server.py for one run: it reads its context from the environment."""
    env = {
        "PYTHONPATH": ROOT,
        "ASSISTANT_DB": context.db_path,
        "ASSISTANT_CHANNEL": context.channel,
        "ASSISTANT_CHAT_ID": context.chat_id,
        "ASSISTANT_EVENT_ID": str(context.event_id),
        "ASSISTANT_AGENT": context.agent,
    }
    if context.allowed is not None:
        env["ASSISTANT_TOOLS"] = ",".join(context.allowed)
    if context.memory_dir:
        env["ASSISTANT_MEMORY_DIR"] = context.memory_dir
        env[memory_setup.ENV] = json.dumps(memory_setup.settings())
    return ToolServer("assistant", sys.executable, ["-m", "tools.server"], env)
