"""`python -m core doctor`: check the setup before starting, and say what to fix."""

import json
import os
import shutil
import subprocess
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from core import agents, clock, config, db, vault

CLI_TIMEOUT = 20


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    warning: bool = False  # worth knowing, but nothing stops working


def _cli(program: str) -> Check:
    path = shutil.which(program)
    if not path:
        return Check(program, False, f"`{program}` is not on PATH; install it and sign in")
    try:
        result = subprocess.run(
            [program, "--version"], capture_output=True, text=True, timeout=CLI_TIMEOUT
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return Check(program, False, f"`{program} --version` failed: {error}")
    version = (result.stdout or result.stderr).strip().splitlines()[:1]
    if result.returncode:
        return Check(program, False, f"`{program} --version` exited {result.returncode}")
    return Check(program, True, f"{version[0] if version else 'found'} at {path}")


def _openai(cfg: config.Config) -> Check:
    base = os.environ.get("LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/")
    request = urllib.request.Request(f"{base}/models")
    key = os.environ.get("LLM_API_KEY")
    if key:
        request.add_header("Authorization", f"Bearer {key}")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            models = [m.get("id") for m in json.load(response).get("data", [])]
    except Exception as error:  # any failure here is the answer
        return Check("openai", False, f"cannot reach {base}: {vault.redact(str(error))}")
    model = cfg.model or os.environ.get("LLM_MODEL", "llama3.2")
    if models and not any(m == model or m.split(":")[0] == model for m in models):
        return Check("openai", False, f"{base} is up but has no model {model!r}")
    return Check("openai", True, f"{base} is up, model {model}")


def _backend(cfg: config.Config) -> Check:
    if cfg.backend == "echo":
        return Check(
            "backend", True, "echo: repeats your message, no model (for trying it out)", True
        )
    if cfg.backend == "claude":
        return _cli("claude")
    if cfg.backend == "codex":
        return _cli("codex")
    return _openai(cfg)


def _telegram(cfg: config.Config, call: Callable[[str], dict] | None) -> list[Check]:
    token = os.environ.get(cfg.telegram.token_env, "").strip()
    if not token:
        return [
            Check(
                "telegram",
                False,
                f"no token: uv run python -m web.keys --set {cfg.telegram.token_env}",
            )
        ]
    checks = []
    chats = allowed_chats(cfg)
    if chats:
        checks.append(Check("telegram chats", True, f"answers {len(chats)} chat(s)"))
    else:
        checks.append(
            Check("telegram chats", False, "telegram.allowed_chats is empty: nobody is answered")
        )
    if call:
        try:
            me = call(token)
            checks.insert(0, Check("telegram", True, f"bot @{me.get('username', '?')}"))
        except Exception as error:
            message = vault.redact(str(error)).replace(token, "<token>")
            checks.insert(0, Check("telegram", False, f"token rejected or unreachable: {message}"))
    return checks


def allowed_chats(cfg: config.Config) -> set[str]:
    """The config's chats plus TELEGRAM_ALLOWED_CHAT_IDS, which older setups use."""
    from_env = os.environ.get("TELEGRAM_ALLOWED_CHAT_IDS", "").split(",")
    return {c.strip() for c in [*cfg.telegram.allowed_chats, *from_env] if c.strip()}


def _get_me(token: str) -> dict:
    url = f"https://api.telegram.org/bot{token}/getMe"
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.load(response)["result"]


def run(
    path: str | None = None,
    db_path: str = "assistant.db",
    telegram_call: Callable[[str], dict] | None = _get_me,
) -> list[Check]:
    try:
        cfg = config.load(path)
    except config.ConfigError as error:
        return [Check("config", False, str(error))]
    target = Path(path or config.FILE)
    where = str(target) if target.exists() else "no file, using defaults (python -m core init)"
    checks = [Check("config", True, where, warning=not target.exists())]
    vault.load_into_environment()

    if cfg.timezone:
        checks.append(Check("time zone", True, cfg.timezone))
    else:
        local = clock.zone()
        checks.append(Check("time zone", True, f"{local} (this computer's; set timezone)", True))
    checks.append(_backend(cfg))
    if cfg.channel == "telegram":
        checks += _telegram(cfg, telegram_call)
    names = sorted(agents.available())
    checks.append(Check("agents", bool(names), ", ".join(names) or "no agents/*/agent.json"))
    try:
        db.connect(db_path).close()
        checks.append(Check("database", True, db_path))
    except Exception as error:
        checks.append(Check("database", False, f"{db_path}: {error}"))
    return checks


def report(checks: list[Check]) -> tuple[str, bool]:
    lines = []
    for check in checks:
        mark = "ok  " if check.ok and not check.warning else ("note" if check.ok else "FAIL")
        lines.append(f"{mark}  {check.name:<15} {check.detail}")
    failed = sum(not c.ok for c in checks)
    lines.append("")
    lines.append(f"{failed} problem(s) to fix." if failed else "Ready: uv run python -m core")
    return "\n".join(lines), not failed
