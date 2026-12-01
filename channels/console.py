from core.events import Event, Source


class Console:
    name = "console"

    def receive(self) -> list[Event]:
        """Block until a line is typed. Raises EOFError on Ctrl-D."""
        text = input("> ").strip()
        return [Event(Source.USER, text, self.name, "local")] if text else []

    def send(self, chat_id: str, text: str) -> None:
        print(text)
