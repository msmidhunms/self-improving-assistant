"""Settings from `assistant.yaml`, with command-line flags on top.

Every setting has a default, so the file is optional and may hold only what you change.
Unknown keys are an error rather than silently ignored, so a typo does not go unnoticed.
Keys never go in this file: tokens are read from the environment or the vault.
"""

from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

import yaml

from core import clock, memory_setup

FILE = "assistant.yaml"
CHANNELS = ("console", "telegram", "slack", "email")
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
class Slack:
    bot_token_env: str = "SLACK_BOT_TOKEN"  # xoxb-…, the names of variables, never tokens
    app_token_env: str = "SLACK_APP_TOKEN"  # xapp-…, for Socket Mode
    allowed_users: list[str] = field(default_factory=list)  # Slack member ids, e.g. U0123ABCD


@dataclass
class Email:
    address: str = ""  # the assistant's own mailbox
    username: str = ""  # empty means the address
    password_env: str = "EMAIL_PASSWORD"  # an app password, kept in the vault
    imap_host: str = ""
    imap_port: int = 993
    smtp_host: str = ""
    smtp_port: int = 465  # 465 for TLS, 587 for STARTTLS
    folder: str = "INBOX"
    allowed_senders: list[str] = field(default_factory=list)
    require_authenticated: bool = True  # only mail your provider verified (DMARC or DKIM)
    poll_seconds: int = 60


@dataclass
class Web:
    enabled: bool = True  # the dashboard, started with the assistant
    host: str = "127.0.0.1"
    port: int = 8765


@dataclass
class Config:
    channel: str = "console"
    channels: list[str] = field(default_factory=list)  # several at once; overrides `channel`
    backend: str = "echo"
    model: str = ""  # the backend's model; empty means its default
    timezone: str = ""  # an IANA name such as Asia/Kolkata; empty means this computer's
    routing: Routing = field(default_factory=Routing)
    memory: dict = field(default_factory=dict)  # see core/memory_setup.py
    dreaming: Dreaming = field(default_factory=Dreaming)
    review: Review = field(default_factory=Review)
    digest: Digest = field(default_factory=Digest)
    telegram: Telegram = field(default_factory=Telegram)
    slack: Slack = field(default_factory=Slack)
    email: Email = field(default_factory=Email)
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
        elif isinstance(default, dict):  # checked by the part that uses it
            if not isinstance(value or {}, dict):
                raise ConfigError(f"{where}{name} should be a mapping of settings")
            values[name] = value or {}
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


def active_channels(cfg: Config) -> list[str]:
    """The channels to run, in order, without repeats."""
    return list(dict.fromkeys(cfg.channels or [cfg.channel]))


def validate(cfg: Config) -> Config:
    for name in active_channels(cfg):
        if name not in CHANNELS:
            raise ConfigError(f"channel {name!r} should be one of {', '.join(CHANNELS)}")
    if cfg.email.poll_seconds < 10:
        raise ConfigError("email.poll_seconds should be 10 or more")
    if cfg.backend not in BACKENDS:
        raise ConfigError(f"backend should be one of {', '.join(BACKENDS)}")
    try:
        memory_setup.resolve(cfg.memory)
    except ValueError as error:
        raise ConfigError(str(error)) from error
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

channel: {channel}          # console, telegram, slack or email
channels: {channels}                # or several at once, e.g. [telegram, slack, email]
backend: {backend}          # echo (no model, for trying it out), claude, openai or codex
model: ""                   # the backend's model; empty means its default
timezone: {timezone}        # reminders and daily jobs use this zone

routing:
  enabled: true             # false sends every message to the assistant
  model: haiku              # Claude model that picks the agent

memory:
  backend: files            # files (Markdown notes) or sqlite (one database per agent)
  files:
    directory: "{{root}}/{{agent}}"         # {{root}} is this project's memory/ folder
  sqlite:
    path: "{{root}}/{{agent}}/memory.db"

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

slack:                      # see docs/usage.md#slack
  bot_token_env: SLACK_BOT_TOKEN
  app_token_env: SLACK_APP_TOKEN
  allowed_users: []         # your Slack member id, e.g. ["U0123ABCD"]

email:                      # see docs/usage.md#email
  address: ""               # the assistant's own mailbox, e.g. my.assistant@gmail.com
  password_env: EMAIL_PASSWORD
  imap_host: ""             # e.g. imap.gmail.com
  smtp_host: ""             # e.g. smtp.gmail.com
  allowed_senders: []       # your own address, e.g. ["you@example.com"]
  require_authenticated: true

web:
  enabled: true             # the dashboard: chat, approvals, memory and jobs
  host: 127.0.0.1           # keep it on this computer
  port: 8765
"""


def template(channel="console", backend="echo", timezone="") -> str:
    """The commented file `init` writes. `channel` may be several, comma-separated."""
    names = [name.strip() for name in channel.split(",") if name.strip()] or ["console"]
    return TEMPLATE.format(
        channel=names[0],
        channels="[" + ", ".join(names) + "]" if len(names) > 1 else "[]",
        backend=backend,
        timezone=f'"{timezone}"' if timezone else '""',
    )
