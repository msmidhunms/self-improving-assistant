from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class ToolContext:
    """What the tool server needs to act for one run."""

    db_path: str
    channel: str
    chat_id: str
    event_id: int
    memory_dir: str | None = None
    agent: str = "assistant"
    allowed: tuple[str, ...] | None = None  # tool names this agent may use; None means all


def stamp_time(prompt: str) -> str:
    """Prefix the local time, which the model needs to set reminders. Not in the system
    prompt, because a resumed session keeps its first one."""
    now = datetime.now().astimezone().strftime("%A %Y-%m-%d %H:%M %Z")
    return f"[Current local time: {now}]\n{prompt}"


@dataclass(frozen=True)
class Reply:
    text: str
    session_id: str
    input_tokens: int
    output_tokens: int


class LLMBackend(Protocol):
    def run(
        self,
        prompt: str,
        session_id: str | None = None,
        tools: ToolContext | None = None,
        system: str | None = None,
    ) -> Reply:
        """Run one turn. A `session_id` of None starts a new session.

        `system` is the agent's instructions; it takes effect when a session starts.
        Backends without tool support ignore `tools`.
        """
        ...
