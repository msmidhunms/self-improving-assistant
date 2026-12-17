"""Settings from `assistant.yaml`, with command-line flags on top.

Every setting has a default, so the file is optional and may hold only what you change.
Unknown keys are an error rather than silently ignored, so a typo does not go unnoticed.
Keys never go in this file: tokens are read from the environment or the vault.
"""

from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

import yaml

from core import clock

FILE = "assistant.yaml"
CHANNELS = ("console", "telegram")
BACKENDS = ("echo", "claude", "openai", "codex")


@dataclass
class Routing:
    enabled: bool = True
    model: str = "haiku"  # Claude model that routes, with the claude backend


@dataclass
class Dreaming:
    every_days: int = 1  # 0 turns nightly memory tidying off
    hour: int = 3


@dataclass
class Review:
    hour: int = 4  # -1 turns the daily topic review off
    model: str = "haiku"


@dataclass
class Digest:
    hour: int = 7  # -1 turns the research digest off
    base_url: str = ""


@dataclass
class Telegram:
    token_env: str = "TELEGRAM_BOT_TOKEN"  # the name of the variable, never the token
    allowed_chats: list[str] = field(default_factory=list)


@dataclass
class Web:
    enabled: bool = True  # the dashboard, started with the assistant
    host: str = "127.0.0.1"
    port: int = 8765


@dataclass
class Config:
    channel: str = "console"
    backend: str = "echo"
    model: str = ""  # the backend's model; empty means its default
    timezone: str = ""  # an IANA name such as Asia/Kolkata; empty means this computer's
    routing: Routing = field(default_factory=Routing)
    dreaming: Dreaming = field(default_factory=Dreaming)
    review: Review = field(default_factory=Review)
    digest: Digest = field(default_factory=Digest)
    telegram: Telegram = field(default_factory=Telegram)
    web: Web = field(default_factory=Web)


class ConfigError(ValueError):
    pass


def _build(cls, data: Any, where: str):
    if data is None:
        return cls()
    if not isinstance(data, dict):
        raise ConfigError(f"{where or 'the file'} should be a mapping of settings")
    known = {f.name: f for f in fields(cls)}
    unknown = sorted(set(data) - set(known))
    if unknown:
        names = ", ".join(f"{where}{key}" for key in unknown)
        raise ConfigError(f"unknown setting {names}; known: {', '.join(known)}")
    values = {}
    for name, value in data.items():
        default = getattr(cls(), name)
        if is_dataclass(default):
            values[name] = _build(type(default), value, f"{where}{name}.")
        elif isinstance(default, bool):
            if not isinstance(value, bool):
                raise ConfigError(f"{where}{name} should be true or false")
            values[name] = value
        elif isinstance(default, int):
            if isinstance(value, bool) or not isinstance(value, int):
                raise ConfigError(f"{where}{name} should be a whole number")
            values[name] = value
        elif isinstance(default, list):
            if not isinstance(value, list):
                raise ConfigError(f"{where}{name} should be a list")
            values[name] = [str(item) for item in value]
        else:
            values[name] = "" if value is None else str(value)
    return cls(**values)


def validate(cfg: Config) -> Config:
    if cfg.channel not in CHANNELS:
        raise ConfigError(f"channel should be one of {', '.join(CHANNELS)}")
    if cfg.backend not in BACKENDS:
        raise ConfigError(f"backend should be one of {', '.join(BACKENDS)}")
    if cfg.timezone:
        try:
            clock.check(cfg.timezone)
        except ValueError as error:
            raise ConfigError(f"timezone: {error}") from error
    for name, hour in (
        ("dreaming.hour", cfg.dreaming.hour),
        ("review.hour", cfg.review.hour),
        ("digest.hour", cfg.digest.hour),
    ):
        if not -1 <= hour <= 23:
            raise ConfigError(f"{name} should be 0 to 23, or -1 to turn it off")
    if cfg.dreaming.every_days < 0:
        raise ConfigError("dreaming.every_days should be 0 or more")
    if not 0 < cfg.web.port < 65536:
        raise ConfigError("web.port should be between 1 and 65535")
    return cfg


def load(path: str | Path | None = None) -> Config:
    """The config at `path`, or `assistant.yaml` here if it exists, else the defaults."""
    target = Path(path or FILE)
    if not target.exists():
        if path:
            raise ConfigError(f"{target} does not exist; create one with: python -m core init")
        return Config()
    try:
        data = yaml.safe_load(target.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ConfigError(f"{target} is not valid YAML: {error}") from error
    return validate(_build(Config, data, ""))


TEMPLATE = """\
# Settings for the self-improving assistant. Every line is optional; delete what you
# do not change. Keys and tokens never go here: put them in the vault
# (uv run python -m web.keys --set TELEGRAM_BOT_TOKEN) or the environment.

channel: {channel}          # console or telegram
backend: {backend}          # echo (no model, for trying it out), claude, openai or codex
model: ""                   # the backend's model; empty means its default
timezone: {timezone}        # reminders and daily jobs use this zone

routing:
  enabled: true             # false sends every message to the assistant
  model: haiku              # Claude model that picks the agent

dreaming:
  every_days: 1             # tidy each agent's memory this often; 0 turns it off
  hour: 3

review:
  hour: 4                   # daily check for topics you keep coming back to; -1 is off
  model: haiku

digest:
  hour: 7                   # daily research digest; -1 is off
  base_url: ""              # where the digest pages are reachable, if not this computer

telegram:
  token_env: TELEGRAM_BOT_TOKEN
  allowed_chats: []         # your own chat id, e.g. ["123456789"]

web:
  enabled: true             # the dashboard: chat, approvals, memory and jobs
  host: 127.0.0.1           # keep it on this computer
  port: 8765
"""


def template(channel="console", backend="echo", timezone="") -> str:
    return TEMPLATE.format(
        channel=channel, backend=backend, timezone=f'"{timezone}"' if timezone else '""'
    )
