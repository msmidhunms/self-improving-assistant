from typing import Protocol

from core.events import Event


class Channel(Protocol):
    name: str

    def receive(self) -> list[Event]:
        """Return the messages that arrived since the last call."""
        ...

    def send(self, chat_id: str, text: str) -> None: ...
