"""The vault: where secret values live, and the rule that they live nowhere else.

Keys are kept in one JSON file outside the repository, readable only by the owner. They reach
the program as environment variables for the code that needs them, and are removed from the
environment of anything an agent can influence. Everywhere text is saved or shown, `redact`
replaces stored values, and anything shaped like a well-known key, with a marker.

The vault itself is swapkit's (`swapkit.core.vault`). This module says where this app keeps
it and which keys it knows. Redaction is a safety net, not a guarantee: a key in an unfamiliar
format that was never stored here can slip through. Put keys in the vault.
"""

import os
from pathlib import Path

from swapkit.core import vault as kit

MARKER, MAX_VALUE_CHARS = kit.MARKER, kit.MAX_VALUE_CHARS
# names the program itself knows how to use; the page offers them first
KNOWN = {
    "TELEGRAM_BOT_TOKEN": "Telegram bot token from @BotFather",
    "LLM_API_KEY": "API key for the OpenAI-compatible backend",
}
_cache = kit._cache  # what the vault file held when last read; tests clear it


def path() -> Path:
    """Where the vault is. Chosen when asked, so tests and containers can point elsewhere."""
    configured = os.environ.get("ASSISTANT_VAULT")
    return (
        Path(configured)
        if configured
        else Path.home() / ".config/self-improving-assistant/vault.json"
    )


def _vault() -> kit.Vault:
    return kit.Vault(path(), KNOWN)


def names() -> list[str]:
    """The names of stored keys. Values are never listed."""
    return _vault().names()


def get(name: str) -> str | None:
    """A stored value, for code that must use it. Never pass this to a model or a log."""
    return _vault().get(name)


def set_secret(name: str, value: str) -> None:
    _vault().set(name, value)


def delete_secret(name: str) -> bool:
    return _vault().delete(name)


def redact(text: str) -> str:
    """Remove stored values, and anything shaped like a known key, from text."""
    return _vault().redact(text)


def names_in_environment() -> set[str]:
    return _vault().secret_names()


def clean_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """A copy of the environment without any key, for the processes an agent can influence."""
    return _vault().clean_env(env)


def load_into_environment() -> list[str]:
    """Make the stored keys available to this program, without overriding what is already set."""
    return _vault().load_into_environment()


class RedactingFilter(kit.RedactingFilter):
    """Keeps keys out of log lines and tracebacks, whichever vault file is in use."""

    def __init__(self):
        super().__init__(lambda text: redact(text))  # looked up each time, like the rest


def protect_logs() -> None:
    """Put the filter on every handler of the root logger. Call after logging is configured."""
    kit.protect_logs(lambda text: redact(text))
