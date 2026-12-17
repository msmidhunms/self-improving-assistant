from collections.abc import Callable

from swapkit.core.llm import extract_json

from llm.base import LLMBackend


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
    tokens_in = tokens_out = 0
    asked = prompt
    for _ in range(attempts):
        reply = backend.run(asked, system=system)
        tokens_in += reply.input_tokens
        tokens_out += reply.output_tokens
        try:
            return check(extract_json(reply.text)), tokens_in, tokens_out
        except ValueError as error:
            problem = str(error)
            asked = f"{prompt}\nYour previous reply was rejected: {problem}. Reply with valid JSON."
    raise ValueError(f"model reply invalid: {problem}")
