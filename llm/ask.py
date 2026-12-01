import json
from collections.abc import Callable

from llm.base import LLMBackend


def extract_json(text: str) -> dict:
    """The JSON object in a model reply, which may have text or a code fence around it."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object found")
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as error:
        raise ValueError(f"bad JSON: {error}") from None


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
