from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ToolContext:
    """What the tool server needs to act for one run."""

    db_path: str
    channel: str
    chat_id: str
    event_id: int


@dataclass(frozen=True)
class Reply:
    text: str
    session_id: str
    input_tokens: int
    output_tokens: int


class LLMBackend(Protocol):
    def run(
        self, prompt: str, session_id: str | None = None, tools: ToolContext | None = None
    ) -> Reply:
        """Run one turn. A `session_id` of None starts a new session.

        Backends without tool support ignore `tools`.
        """
        ...
