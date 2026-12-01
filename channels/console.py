from core.events import Event, Source


class Console:
    name = "console"
    home_chats = ["local"]

    def receive(self) -> list[Event]:
        """Block until a line is typed. Raises EOFError on Ctrl-D."""
        text = input("> ").strip()
        return [Event(Source.USER, text, self.name, "local")] if text else []

    def send(self, chat_id: str, text: str, buttons: list[list[str]] | None = None) -> None:
        # replies arrive while input() waits, so redraw the prompt after them
        print(f"\r{text}\n> ", end="", flush=True)
