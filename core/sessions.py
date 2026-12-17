import sqlite3
import time

from core import db, registry, search
from core.events import Event, Source
from core.memory_setup import Memory, system_prompt
from llm.base import LLMBackend, Reply, ToolContext

WINDOW_SECONDS = 30 * 60
CARRY_TURNS = 5
SCHEDULED_PROMPT = (
    "A timer you set earlier has fired. Carry it out now; your reply is sent to the user.\nTimer: "
)


class Sessions:
    """Which model session each chat is in.

    Held in memory on purpose: after a restart every chat starts a new session
    that is given the last few turns from the database.
    """

    def __init__(
        self,
        window: float = WINDOW_SECONDS,
        clock=time.monotonic,
        memory_root=None,
    ):
        self.memory_root = memory_root  # None runs agents without memory or instructions
        self._memories: dict[str, Memory] = {}
        self.window = window
        self.clock = clock
        self._chats: dict[tuple[str, str, str], tuple[str, float]] = {}

    def _memory(self, agent: str) -> Memory | None:
        if self.memory_root is None:
            return None
        if agent not in self._memories:
            self._memories[agent] = Memory(self.memory_root / agent)
        return self._memories[agent]

    def run(self, conn: sqlite3.Connection, backend: LLMBackend, event: Event) -> Reply:
        db_path = conn.execute("PRAGMA database_list").fetchone()["file"]
        memory = self._memory(event.agent)
        memory_dir = str(memory.directory) if memory else None
        info = registry.load().get(event.agent)
        allowed = info.tools if info else None
        system = None
        if memory:
            folder = info.folder.parent if info else registry.AGENTS_DIR
            system = system_prompt(event.agent, memory, folder)
        tools = ToolContext(
            db_path, event.channel, event.chat_id, event.id, memory_dir, event.agent, allowed
        )
        # scheduled runs never share the user's conversation
        if event.source is not Source.USER:
            return backend.run(SCHEDULED_PROMPT + event.text, tools=tools, system=system)
        key = (event.agent, event.channel, event.chat_id)
        session_id, last_used = self._chats.get(key, (None, 0.0))
        prompt = search.recall_block(memory, event.text) + event.text
        if key not in self._chats:
            prompt = _with_history(
                db.recent_turns(conn, *key[1:], CARRY_TURNS, event.agent), prompt
            )
        elif self.clock() - last_used > self.window:
            session_id = None
        try:
            reply = backend.run(prompt, session_id, tools, system)
        except Exception:
            # the session may be the broken part, so rebuild it from history next time
            self._chats.pop(key, None)
            raise
        self._chats[key] = (reply.session_id, self.clock())
        return reply


def _with_history(turns: list[tuple[str, str]], message: str) -> str:
    if not turns:
        return message
    history = "\n".join(f"User: {said}\nAssistant: {answered}" for said, answered in turns)
    return f"Earlier conversation, for context:\n{history}\n\nNew message:\n{message}"
