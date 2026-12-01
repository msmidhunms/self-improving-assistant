"""Open-weights backend for any OpenAI-compatible server, Ollama by default."""

import json
import os
import urllib.request
import uuid

from llm.base import Reply

SYSTEM_PROMPT = "You are a concise, helpful personal assistant."


class OpenAICompat:
    def __init__(self, timeout: float = 300):
        self.base_url = os.environ.get("LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/")
        self.model = os.environ.get("LLM_MODEL", "llama3.2")
        self.api_key = os.environ.get("LLM_API_KEY")
        self.timeout = timeout
        # shortcut: histories stay in memory until restart; evict them if this runs for weeks.
        self._histories: dict[str, list[dict]] = {}

    def run(self, prompt: str, session_id: str | None = None, tools=None) -> Reply:
        # shortcut: `tools` is ignored, so no timers here; add a tool-call loop when needed.
        session_id = session_id or uuid.uuid4().hex
        history = self._histories.get(session_id, [{"role": "system", "content": SYSTEM_PROMPT}])
        messages = [*history, {"role": "user", "content": prompt}]
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps({"model": self.model, "messages": messages}).encode(),
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            data = json.load(response)
        text = data["choices"][0]["message"]["content"]
        self._histories[session_id] = [*messages, {"role": "assistant", "content": text}]
        usage = data.get("usage", {})
        return Reply(
            text, session_id, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
        )
