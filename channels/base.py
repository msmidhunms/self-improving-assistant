from typing import Protocol

from core.events import Event


class Undeliverable(Exception):
    """The channel rejected a reply for good, so retrying will not help."""


class Channel(Protocol):
    name: str
    home_chats: list[str]  # where unprompted messages, like the digest, go

    def receive(self) -> list[Event]:
        """Return the messages that arrived since the last call."""
        ...

    def send(self, chat_id: str, text: str, buttons: list[list[str]] | None = None) -> None:
        """Send a reply, with [label, data] buttons if the channel can show them.

        Raise OSError for a temporary failure and Undeliverable for a permanent one."""
        ...
