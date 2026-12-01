"""Open-weights backend for any OpenAI-compatible server, Ollama by default.

Tool calling needs a model that supports it (for Ollama, see the "tools" tag).
"""

import json
import os
import urllib.request
import uuid

from llm.base import Reply, ToolContext, stamp_time
from tools import actions

SYSTEM_PROMPT = "You are a concise, helpful personal assistant."
MAX_TOOL_ROUNDS = 5


class OpenAICompat:
    def __init__(self, timeout: float = 300):
        self.base_url = os.environ.get("LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/")
        self.model = os.environ.get("LLM_MODEL", "llama3.2")
        self.api_key = os.environ.get("LLM_API_KEY")
        self.timeout = timeout
        # shortcut: histories stay in memory until restart; evict them if this runs for weeks.
        self._histories: dict[str, list[dict]] = {}

    def run(
        self,
        prompt: str,
        session_id: str | None = None,
        tools: ToolContext | None = None,
        system: str | None = None,
    ) -> Reply:
        session_id = session_id or uuid.uuid4().hex
        history = self._histories.get(
            session_id, [{"role": "system", "content": system or SYSTEM_PROMPT}]
        )
        messages = [*history, {"role": "user", "content": stamp_time(prompt) if tools else prompt}]
        input_tokens = output_tokens = 0
        for _ in range(MAX_TOOL_ROUNDS + 1):
            body = {"model": self.model, "messages": messages}
            if tools:
                body["tools"] = actions.openai_schemas(tools)
            data = self._post(body)
            message = data["choices"][0]["message"]
            usage = data.get("usage", {})
            input_tokens += usage.get("prompt_tokens", 0)
            output_tokens += usage.get("completion_tokens", 0)
            messages.append(message)
            if not message.get("tool_calls"):
                break
            for call in message["tool_calls"]:
                function = call["function"]
                result = actions.call(tools, function["name"], function["arguments"])
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})
        else:
            raise RuntimeError(f"model kept calling tools after {MAX_TOOL_ROUNDS} rounds")
        self._histories[session_id] = messages
        return Reply(message.get("content") or "", session_id, input_tokens, output_tokens)

    def _post(self, body: dict) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions", data=json.dumps(body).encode(), headers=headers
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.load(response)
