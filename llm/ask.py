from collections.abc import Callable

from swapkit.core.llm import ask_json as ask

from llm.base import LLMBackend


class _Counted:
    """A backend as the `complete` method swapkit asks for, adding up the tokens it uses."""

    def __init__(self, backend: LLMBackend):
        self.backend = backend
        self.input_tokens = self.output_tokens = 0

    def complete(self, prompt: str, system: str | None = None) -> str:
        reply = self.backend.run(prompt, system=system)
        self.input_tokens += reply.input_tokens
        self.output_tokens += reply.output_tokens
        return reply.text


def ask_json(
    backend: LLMBackend,
    prompt: str,
    system: str,
    check: Callable[[dict], object],
    attempts: int = 2,
) -> tuple[object, int, int]:
    """Ask for a JSON reply that `check` accepts, retrying with the reason if it does not.

    `check` returns the validated result or raises ValueError. Also returns the tokens used.
    """
    model = _Counted(backend)
    result = ask(model, prompt, check, system, attempts)
    return result, model.input_tokens, model.output_tokens
