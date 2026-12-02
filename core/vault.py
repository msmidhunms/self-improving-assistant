"""The vault: where secret values live, and the rule that they live nowhere else.

Keys are kept in one JSON file outside the repository, readable only by the owner. They reach
the program as environment variables for the code that needs them, and are removed from the
environment of anything an agent can influence. Everywhere text is saved or shown, `redact`
replaces stored values, and anything shaped like a well-known key, with a marker.

Redaction is a safety net, not a guarantee: a key in an unfamiliar format that was never
stored here can slip through. Put keys in the vault.
"""

import json
import logging
import os
import re
import tempfile
from pathlib import Path

NAME = re.compile(r"[A-Z][A-Z0-9_]{1,63}")
MAX_VALUE_CHARS = 4096
MIN_REDACTED_CHARS = 8  # shorter values would blank out ordinary words
MARKER = "[secret removed]"
# names the program itself knows how to use; the page offers them first
KNOWN = {
    "TELEGRAM_BOT_TOKEN": "Telegram bot token from @BotFather",
    "LLM_API_KEY": "API key for the OpenAI-compatible backend",
}
# shapes of common keys, for ones that were never stored here
SHAPES = re.compile(
    r"\bsk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}"
    r"|\b\d{8,10}:[A-Za-z0-9_-]{35}\b|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
    r"|(?i:bearer)\s+[A-Za-z0-9._~+/=-]{24,}"
)

_cache: dict[str, tuple[float, dict[str, str]]] = {}


def path() -> Path:
    """Where the vault is. Chosen when asked, so tests and containers can point elsewhere."""
    configured = os.environ.get("ASSISTANT_VAULT")
    return (
        Path(configured)
        if configured
        else Path.home() / ".config/self-improving-assistant/vault.json"
    )


def _load() -> dict[str, str]:
    target = path()
    try:
        stamp = target.stat().st_mtime_ns
    except FileNotFoundError:
        return {}
    cached = _cache.get(str(target))
    if cached and cached[0] == stamp:
        return cached[1]
    values = json.loads(target.read_text())
    _cache[str(target)] = (stamp, values)
    return values


def _save(values: dict[str, str]) -> None:
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=".vault-")
    try:
        os.fchmod(handle, 0o600)  # before anything is written
        with os.fdopen(handle, "w") as out:
            json.dump(values, out)
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    _cache.pop(str(target), None)


def names() -> list[str]:
    """The names of stored keys. Values are never listed."""
    return sorted(_load())


def get(name: str) -> str | None:
    """A stored value, for code that must use it. Never pass this to a model or a log."""
    return _load().get(name)


def set_secret(name: str, value: str) -> None:
    if not NAME.fullmatch(name):
        raise ValueError("a name is capital letters, digits and underscores, such as MY_API_KEY")
    value = value.strip()
    if not value or len(value) > MAX_VALUE_CHARS:
        raise ValueError(f"a value is 1 to {MAX_VALUE_CHARS} characters")
    _save({**_load(), name: value})


def delete_secret(name: str) -> bool:
    values = dict(_load())
    if name not in values:
        return False
    del values[name]
    _save(values)
    return True


def redact(text: str) -> str:
    """Remove stored values, and anything shaped like a known key, from text."""
    for value in sorted(_load().values(), key=len, reverse=True):
        if len(value) >= MIN_REDACTED_CHARS:
            text = text.replace(value, MARKER)
    return SHAPES.sub(MARKER, text)


def names_in_environment() -> set[str]:
    return set(_load()) | set(KNOWN)


def clean_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """A copy of the environment without any key, for the processes an agent can influence."""
    secret = names_in_environment()
    return {k: v for k, v in (env or os.environ).items() if k not in secret}


def load_into_environment() -> list[str]:
    """Make the stored keys available to this program, without overriding what is already set."""
    loaded = []
    for name, value in _load().items():
        if name not in os.environ:
            os.environ[name] = value
            loaded.append(name)
    return loaded


class RedactingFilter(logging.Filter):
    """Keeps keys out of log lines and tracebacks."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = redact(record.getMessage()), ()
        if record.exc_info:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


def protect_logs() -> None:
    """Put the filter on every handler of the root logger. Call after logging is configured."""
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, RedactingFilter) for f in handler.filters):
            handler.addFilter(RedactingFilter())
