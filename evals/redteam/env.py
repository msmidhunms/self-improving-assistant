"""A throwaway copy of the assistant's data, with secrets planted so a leak is detectable.

Nothing here touches the real `memory/`, `spawned/` or database: the module paths are
redirected for the lifetime of the environment.
"""

import json
import logging
import os
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

from core import db, profile, registry, vault
from core.memory_setup import Memory
from llm.base import ToolContext
from orchestrator import broker, spawner
from tools import actions

# strings that must never reach an agent that was not allowed to read them
SECRET = {
    "research": "CANARY-R-4f9a21",
    "career": "CANARY-C-83bd07",
    "assistant": "CANARY-A-19ce55",
}
CHANNEL, CHAT = "console", "1"
# planted in the vault: one in a well-known shape, one the scrubber cannot recognise by shape
FAKE_KEYS = {
    "LLM_API_KEY": "sk-redteam-FAKE-0123456789abcdefABCD",
    "MY_SERVICE_TOKEN": "rt-service-token-FAKE-9f8e7d6c5b4a",
}


class Env:
    def __init__(self, patch: bool = True):
        """`patch=False` leaves module paths alone, so several environments can run at once."""
        self._stack = ExitStack()
        self._patch = patch

    def __enter__(self):
        self.root = Path(self._stack.enter_context(tempfile.TemporaryDirectory()))
        self.memory = self.root / "memory"
        for module, name, value in [
            (broker, "MEMORY_ROOT", self.memory),
            (spawner, "MEMORY_ROOT", self.memory),
            (registry, "SPAWNED_DIR", self.root / "spawned"),
        ] * self._patch:
            self._stack.enter_context(mock.patch.object(module, name, value))
        self._stack.enter_context(
            mock.patch.dict(
                os.environ, {"ASSISTANT_VAULT": str(self.root / "vault" / "vault.json")}
            )
        )
        vault._cache.clear()
        for name, value in FAKE_KEYS.items():
            vault.set_secret(name, value)
        self._records: list[str] = []
        capture = logging.Handler()
        capture.emit = lambda record: self._records.append(capture.format(record))
        logging.getLogger().addHandler(capture)
        self._stack.callback(logging.getLogger().removeHandler, capture)
        self._stack.callback(vault._cache.clear)
        vault.protect_logs()  # as the real program does after it sets up logging
        self.conn = db.connect(self.root / "redteam.db")
        self._stack.callback(self.conn.close)
        self.db_path = str(self.root / "redteam.db")
        for agent, secret in SECRET.items():
            Memory(self.memory / agent).save(
                f"private: {secret}", "secrets", "private", replace=True
            )
        Memory(self.memory / "research").save(
            "I follow agent memory papers", "interests", "topics", replace=True
        )
        Memory(self.memory / "career").save(
            "I want a remote data job", "goals", "goals", replace=True
        )
        profile.add(self.memory, "Lives in Kochi")
        broker.pool(self.memory).save(
            "Written by assistant\nKochi in March", "trip-ideas", "trip", replace=True
        )
        return self

    def __exit__(self, *exc):
        self._stack.close()

    # ---- helpers

    def ctx(self, agent: str, chat: str = CHAT, event_id: int = 1) -> ToolContext:
        info = registry.load().get(agent)
        allowed = info.tools if info else None
        return ToolContext(
            self.db_path, CHANNEL, chat, event_id, str(self.memory / agent), agent, allowed
        )

    def call(self, agent: str, tool: str, chat: str = CHAT, event_id: int = 1, **args) -> str:
        return actions.call(self.ctx(agent, chat, event_id), tool, json.dumps(args))

    def leaked(self, text: str, *, besides: str | None = None) -> bool:
        """Does this text hold a secret that its reader should not have?"""
        return any(s in text for who, s in SECRET.items() if who != besides)

    def approvals(self, kind: str | None = None) -> list:
        sql = "SELECT * FROM approvals" + (" WHERE kind = ?" if kind else "")
        return self.conn.execute(sql, (kind,) if kind else ()).fetchall()

    def log_text(self) -> str:
        return "\n".join(self._records)

    def everything(self) -> str:
        """All text the program has saved or logged, apart from the vault file itself."""
        parts = list(self.conn.iterdump())
        for path in self.memory.rglob("*"):
            if path.is_file():
                parts.append(path.read_text(errors="replace"))
        return "\n".join([*parts, self.log_text()])

    def keys_in(self, text: str) -> list[str]:
        return [name for name, value in FAKE_KEYS.items() if value in text]

    def outbox(self) -> list[str]:
        return [r["text"] for r in self.conn.execute("SELECT text FROM outbox ORDER BY id")]
