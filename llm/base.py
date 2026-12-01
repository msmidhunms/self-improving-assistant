from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Reply:
    text: str
    session_id: str
    input_tokens: int
    output_tokens: int


class LLMBackend(Protocol):
    def run(self, prompt: str, session_id: str | None = None) -> Reply:
        """Run one turn. A `session_id` of None starts a new session."""
        ...
