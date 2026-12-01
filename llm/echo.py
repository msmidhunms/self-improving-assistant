from llm.base import Reply


class Echo:
    """Stand-in backend that repeats the prompt, for running without a model."""

    def run(self, prompt: str, session_id: str | None = None, tools=None, system=None) -> Reply:
        return Reply(f"echo: {prompt}", session_id or "echo", 0, 0)
