from dataclasses import dataclass
from enum import StrEnum


class Source(StrEnum):
    USER = "user"
    SCHEDULER = "scheduler"


class Status(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"


@dataclass(frozen=True)
class Event:
    """One unit of input. `channel` and `chat_id` say where the reply goes."""

    source: Source
    text: str
    channel: str
    chat_id: str
    status: Status = Status.PENDING
    id: int | None = None  # set by the database
    external_id: str | None = None  # the channel's message id
    agent: str = "assistant"  # whose instructions and memory the run uses

    @property
    def priority(self) -> int:
        """Lower runs first, so user messages outrank scheduled events."""
        return 0 if self.source is Source.USER else 1
